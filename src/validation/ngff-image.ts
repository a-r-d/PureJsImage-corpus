import { createHash } from 'node:crypto';
import { open } from 'node:fs/promises';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { Ajv2020 } from 'ajv/dist/2020.js';

const revision = 'c38936e37020815c56e1f8dd520958f305f24be3';
const schemaSha256 = '89fe8ef5fe1537e142a8034473597e2b7d372e2f6954677bf49b7197e87adb9e';

async function metadata(path: string) {
  const file = await open(path, 'r');
  try {
    const stat = await file.stat();
    if (!stat.isFile() || stat.size < 1 || stat.size > 1048576)
      throw new Error('Expected metadata up to 1 MiB');
    const data = new Uint8Array(stat.size);
    const chunk = await file.read(data, 0, data.length, 0);
    if (chunk.bytesRead !== data.length) throw new Error('Short metadata read');
    return data;
  } finally {
    await file.close();
  }
}

/** Only compile the upstream schema pinned by this recipe. Never resolve remote references. */
export async function validateNgff04(schemaPath: string, root: string) {
  const schema = await metadata(schemaPath);
  if (createHash('sha256').update(schema).digest('hex') !== schemaSha256)
    throw new Error('Expected the pinned NGFF 0.4 image.schema');
  const decoder = new TextDecoder('utf-8', { fatal: true });
  const specification: unknown = JSON.parse(decoder.decode(schema));
  if (!specification || typeof specification !== 'object' || Array.isArray(specification))
    throw new Error('Invalid image schema');
  const ajv = new Ajv2020({ strict: true, allErrors: false });
  const validate = ajv.compile(specification);
  const attributes: unknown = JSON.parse(decoder.decode(await metadata(join(root, '.zattrs'))));
  if (!validate(attributes)) throw new Error(ajv.errorsText(validate.errors));
  return { revision, schemaSha256, validated: 'NGFF 0.4 image attributes' };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const [schema, ...roots] = process.argv.slice(2);
  if (!schema || !roots.length)
    throw new Error('Expected image.schema and at least one .zarr directory');
  for (const root of roots) console.log(JSON.stringify(await validateNgff04(schema, root)));
}

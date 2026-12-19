import { mkdir, mkdtemp, rm, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { expect, it } from 'vitest';
import { fromRoot } from '../src/catalog/paths.js';
import { identifyPureJsImageLibrary } from '../src/purejsimage/runner.js';

it('identifies an unpacked build independently of the surrounding checkout', async () => {
  const cache = fromRoot('.cache');
  await mkdir(cache, { recursive: true });
  const root = await mkdtemp(join(cache, 'unpacked-'));
  try {
    await writeFile(join(root, 'package.json'), JSON.stringify({ name: 'test', version: '1.0.0' }));
    await mkdir(join(root, 'dist'));
    const entry = join(root, 'dist', 'index.js');
    await writeFile(entry, 'export const value = 42');
    const before = await identifyPureJsImageLibrary(root);
    expect(before.gitRevision).toBeUndefined();
    expect(before.gitDirty).toBeUndefined();
    expect(before.distSha256).toMatch(/^[0-9a-f]{64}$/);
    expect(await identifyPureJsImageLibrary(root)).toEqual(before);
    await writeFile(entry, 'export const value = 43');
    expect((await identifyPureJsImageLibrary(root)).distSha256).not.toBe(before.distSha256);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

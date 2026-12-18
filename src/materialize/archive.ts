import { mkdir, open } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { Unzip, UnzipInflate } from 'fflate';
import { isSafeRelativePath } from '../validation/semantic.js';

export function validateArchiveMember(path: string): void {
  if (!isSafeRelativePath(path) || path.endsWith('/')) {
    throw new Error(`Unsafe archive member: ${path}`);
  }
}

export async function extractAllowedZip(
  archive: Uint8Array | AsyncIterable<Uint8Array>,
  destination: string,
  allowedMembers: readonly string[],
  maximumExtractedBytes: number,
): Promise<void> {
  const allowed = new Set(allowedMembers);
  const started = new Set<string>();
  for (const member of allowed) validateArchiveMember(member);
  const complete = new Set<string>();
  const pending: Array<{ name: string; bytes: Uint8Array }> = [];
  let total = 0;
  let failure: Error | undefined;
  const unzip = new Unzip((file) => {
    const normalized = file.name.endsWith('/') ? file.name.slice(0, -1) : file.name;
    if (!isSafeRelativePath(normalized)) {
      failure = new Error(`Unsafe archive member: ${file.name}`);
      file.terminate();
      return;
    }
    if (!allowed.has(file.name)) return;
    if (started.has(file.name)) {
      failure = new Error('Duplicate archive member');
      file.terminate();
      return;
    }
    started.add(file.name);
    if (file.originalSize !== undefined && total + file.originalSize > maximumExtractedBytes) {
      failure = new Error('Archive extraction exceeds configured limit');
      file.terminate();
      return;
    }
    file.ondata = (error, chunk, final) => {
      if (failure) return;
      if (error) {
        failure = error;
        return;
      }
      total += chunk.byteLength;
      if (total > maximumExtractedBytes) {
        failure = new Error('Archive extraction exceeds configured limit');
        file.terminate();
        return;
      }
      pending.push({ name: file.name, bytes: chunk.slice() });
      if (final) complete.add(file.name);
    };
    file.start();
  });
  unzip.register(UnzipInflate);
  // Drain the selected member after every compressed chunk. The caller
  // verifies its hash before moving the staged file into the cache.
  const outputs = new Map<string, Awaited<ReturnType<typeof open>>>();
  const push = async (input: Uint8Array, final: boolean) => {
    unzip.push(input, final);
    if (failure) throw failure;
    for (const { name, bytes } of pending) {
      let output = outputs.get(name);
      if (!output) {
        const path = join(destination, ...name.split('/'));
        await mkdir(dirname(path), { recursive: true });
        output = await open(path, 'wx');
        outputs.set(name, output);
      }
      await output.writeFile(bytes);
    }
    pending.length = 0;
  };
  try {
    for await (const chunk of archive instanceof Uint8Array ? [archive] : archive)
      await push(chunk, false);
    await push(new Uint8Array(), true);
    for (const member of allowed)
      if (!complete.has(member)) throw new Error(`Allowed archive member not found: ${member}`);
  } finally {
    await Promise.all([...outputs.values()].map((out) => out.close()));
  }
}

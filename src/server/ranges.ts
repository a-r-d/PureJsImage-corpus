import { createHash } from 'node:crypto';
import { open } from 'node:fs/promises';

interface Probe {
  url: string;
  total: number;
  start: number;
  end: number;
  sha256: string;
}

export function rangeStarts(bytes: number): number[] {
  const boundary = 2 ** 32;
  const starts = [0, Math.floor(bytes / 2), Math.max(0, bytes - 4096)];
  if (bytes > boundary) starts.push(boundary - 2048);
  return [...new Set(starts)];
}

// The browser receives only short probe windows and hashes from direct local file reads.
export async function rangeProbes(
  assets: Map<string, { path: string; bytes: number }>,
): Promise<Probe[]> {
  const probes: Probe[] = [];
  for (const [url, asset] of assets) {
    if (asset.bytes === 0) continue;
    const file = await open(asset.path, 'r');
    try {
      for (const start of rangeStarts(asset.bytes)) {
        const length = Math.min(4096, asset.bytes - start);
        const data = Buffer.alloc(length);
        const { bytesRead } = await file.read(data, 0, length, start);
        if (bytesRead !== length) throw new Error('Short local range read');
        probes.push({
          url: url.split('/').map(encodeURIComponent).join('/'),
          start,
          end: start + length - 1,
          total: asset.bytes,
          sha256: createHash('sha256').update(data).digest('hex'),
        });
      }
    } finally {
      await file.close();
    }
  }
  return probes;
}

// This function runs in a browser at the server's loopback origin. Keep it self-contained.
async function checkRanges(probes: Probe[]) {
  let total = 0;
  const output = document.querySelector('pre');
  if (!output) return;
  try {
    for (const probe of probes) {
      const { url, start, end } = probe;
      const span = `${start}-${end}`;
      const response = await fetch(url, { headers: { Range: `bytes=${span}` }, cache: 'no-store' });
      if (
        response.status !== 206 ||
        response.headers.get('Content-Range') !== `bytes ${span}/${probe.total}` ||
        response.headers.get('Content-Length') !== String(end - start + 1)
      ) {
        await response.body?.cancel();
        throw new Error(`Unexpected response ${response.status} for ${url} ${span}`);
      }
      const data = await response.arrayBuffer();
      const bytes = new Uint8Array(await crypto.subtle.digest('SHA-256', data));
      let hash = '';
      for (const value of bytes) hash += value.toString(16).padStart(2, '0');
      if (hash !== probe.sha256) throw new Error(`Byte mismatch for ${url} ${span}`);
      total += data.byteLength;
    }
    output.textContent = `PASS ${probes.length} ranges, ${total} bytes`;
  } catch (error) {
    output.textContent = `FAIL ${String(error)}`;
  }
}

export function rangePage(probes: Probe[]): string {
  const data = JSON.stringify(probes).replaceAll('<', '\\u003c');
  return (
    '<!doctype html><meta charset="utf-8"><title>Corpus byte ranges</title><h1>Corpus byte ranges</h1><pre>Checking…</pre><script>(' +
    checkRanges.toString() +
    ')(' +
    data +
    ')</script>'
  );
}

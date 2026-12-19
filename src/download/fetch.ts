import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { createReadStream, createWriteStream, type Dirent } from 'node:fs';
import { mkdir, mkdtemp, open, readFile, rename, rm, stat, writeFile } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { Readable, Transform } from 'node:stream';
import { pipeline } from 'node:stream/promises';
import { gunzipSync } from 'node:zlib';
import { blobPath } from '../cache/paths.js';
import type { CaseAsset, ZipMemberRange } from '../catalog/types.js';
import { extractAllowedZip } from '../materialize/archive.js';
import { validZipRange } from '../validation/semantic.js';

export interface DownloadOptions {
  cacheRoot: string;
  offline?: boolean;
  retries?: number;
  maximumBytes?: number;
  timeoutMs?: number;
  fetchImplementation?: typeof fetch;
}

async function validBlob(
  path: string,
  expectedHash: string,
  expectedBytes: number,
): Promise<boolean> {
  try {
    const info = await stat(path);
    if (info.size !== expectedBytes) return false;
    const hash = createHash('sha256');
    for await (const chunk of createReadStream(path)) hash.update(chunk as Buffer);
    return hash.digest('hex') === expectedHash;
  } catch {
    return false;
  }
}

async function acquireLock(path: string): Promise<() => Promise<void>> {
  await mkdir(dirname(path), { recursive: true });
  for (let attempt = 0; attempt < 100; attempt += 1) {
    try {
      const handle = await open(path, 'wx');
      await handle.writeFile(`${process.pid}\n`);
      // Keep long downloads and retries from looking like an abandoned lock.
      const heartbeat = setInterval(() => {
        const now = new Date();
        void handle.utimes(now, now).catch(() => {});
      }, 60_000);
      heartbeat.unref();
      return async () => {
        clearInterval(heartbeat);
        await handle.close();
        await rm(path, { force: true });
      };
    } catch (error: unknown) {
      if (!(error instanceof Error) || !('code' in error) || error.code !== 'EEXIST') throw error;
      try {
        const existing = await stat(path);
        if (Date.now() - existing.mtimeMs > 30 * 60_000) {
          await rm(path, { force: true });
          continue;
        }
      } catch {
        continue;
      }
      await new Promise((resolve) => setTimeout(resolve, 25 + attempt * 2));
    }
  }
  throw new Error(`Timed out waiting for cache lock: ${path}`);
}

// Public Planetary Computer downloads use temporary URLs. Persist and log
// only the unsigned, pinned object path. Never follow a redirect with a grant.
async function requestBody(
  url: string,
  request: typeof fetch,
  signal: AbortSignal,
  interval?: string,
) {
  const init = {
    headers: {
      'Accept-Encoding': 'identity',
      ...(interval ? { Range: `bytes=${interval}` } : {}),
      'User-Agent': 'PureJsImage-corpus (https://github.com/PureJsImage/PureJsImage-corpus)',
    },
    signal,
  };
  if (
    !/^https:\/\/landsateuwest\.blob\.core\.windows\.net\/landsat-c2\/level-2\/standard\/(?:oli-tirs|tm|etm)\/[0-9/]+\/(LC0[89]|LT0[45]|LE07)_[A-Z0-9_]+\/\1_[A-Z0-9_]+\.(?:TIF|txt)$/.test(
      url,
    ) &&
    !/^https:\/\/modiseuwest\.blob\.core\.windows\.net\/modis-061-cogs\/MOD13Q1\/[0-9/]+\/MOD13Q1\.[A-Za-z0-9._]+_(NDVI|EVI)\.tif$/.test(
      url,
    ) &&
    !/^https:\/\/sentinel3euwest\.blob\.core\.windows\.net\/sentinel-3\/SLSTR\/SL_2_LST___\/[0-9/]+\/S3[AB]_SL_2_LST_[A-Z0-9_]+\.SEN3\/LST_in\.nc$/.test(
      url,
    )
  )
    return request(url, { ...init, redirect: 'follow' });
  const endpoint = new URL('https://planetarycomputer.microsoft.com/api/sas/v1/sign');
  endpoint.searchParams.set('href', url);
  const response = await request(endpoint.href, { signal, redirect: 'error' });
  if (!response.ok) throw new Error(`Planetary Computer signing failed (${response.status})`);
  const result: unknown = await response.json();
  if (
    !result ||
    typeof result !== 'object' ||
    !('href' in result) ||
    typeof result.href !== 'string' ||
    !result.href.startsWith(`${url}?`) ||
    !new URL(result.href).searchParams.has('sig')
  )
    throw new Error('Planetary Computer returned a different or unsigned object');
  try {
    return await request(result.href, { ...init, redirect: 'error' });
  } catch {
    throw new Error('Planetary Computer asset request failed');
  }
}

async function fetchOnce(
  url: string,
  destination: string,
  asset: CaseAsset,
  maximumBytes: number,
  timeoutMs: number,
  fetchImplementation: typeof fetch,
  range?: ZipMemberRange,
): Promise<void> {
  const interval = range ? `${range.offset}-${range.offset + (asset.bytes - 1)}` : undefined;
  const response = await requestBody(
    url,
    fetchImplementation,
    AbortSignal.timeout(timeoutMs),
    interval,
  );
  if (!response.ok || !response.body) {
    await response.body?.cancel().catch(() => {});
    throw new Error(`${response.status} ${response.statusText}`);
  }
  const declared = response.headers.get('content-length');
  if (
    range &&
    (response.status !== 206 ||
      response.headers.get('content-range') !== `bytes ${interval}/${range.objectBytes}` ||
      (response.headers.get('content-encoding') ?? 'identity') !== 'identity' ||
      (declared !== null && Number(declared) !== asset.bytes))
  ) {
    await response.body.cancel().catch(() => {});
    throw new Error('Server did not return the exact ZIP member range');
  }
  const finalUrl = new URL(response.url || url);
  if (!['http:', 'https:'].includes(finalUrl.protocol)) {
    await response.body.cancel().catch(() => {});
    throw new Error(`Unsafe redirect protocol: ${finalUrl.protocol}`);
  }
  if (declared && Number(declared) > maximumBytes) {
    await response.body.cancel().catch(() => {});
    throw new Error(`Declared size ${declared} exceeds maximum ${maximumBytes}`);
  }
  let bytes = 0;
  const hash = createHash('sha256');
  const meter = new Transform({
    transform(chunk: Buffer, _encoding, callback) {
      bytes += chunk.byteLength;
      if (bytes > maximumBytes) {
        callback(new Error(`Download exceeds maximum ${maximumBytes} bytes`));
        return;
      }
      hash.update(chunk);
      callback(null, chunk);
    },
  });
  async function* chunks(): AsyncGenerator<Uint8Array> {
    const reader = response.body?.getReader();
    if (!reader) throw new Error('Response body disappeared');
    try {
      for (;;) {
        const result = await reader.read();
        if (result.done) return;
        yield result.value;
      }
    } finally {
      await reader.cancel().catch(() => {});
      reader.releaseLock();
    }
  }
  await pipeline(Readable.from(chunks()), meter, createWriteStream(destination, { flags: 'wx' }));
  const actualHash = hash.digest('hex');
  if (bytes !== asset.bytes)
    throw new Error(`Byte-size mismatch: expected ${asset.bytes}, got ${bytes}`);
  if (actualHash !== asset.sha256) {
    throw new Error(`Checksum mismatch: expected ${asset.sha256}, got ${actualHash}`);
  }
}

function archiveLimit(kind: 'gzip' | 'zip' | 'bzip2'): number {
  return (kind === 'bzip2' ? 256 : kind === 'zip' ? 128 : 32) * 1024 * 1024;
}

// Large FabIO acquisitions use the system bzip2 command only during opt-in sync.
async function decodeBzip2(source: string, path: string, limit: number): Promise<void> {
  const child = spawn('bzip2', ['-dc'], { stdio: ['pipe', 'pipe', 'ignore'], timeout: 120000 });
  const completed = new Promise<void>((resolve, reject) => {
    child.once('error', reject);
    child.once('close', (code) =>
      code === 0 ? resolve() : reject(new Error('bzip2 extraction failed')),
    );
  });
  let size = 0;
  const counter = new Transform({
    transform(chunk: Buffer, _encoding, callback) {
      size += chunk.length;
      if (size > limit) return callback(new Error('Unpacked file exceeds budget'));
      callback(null, chunk);
    },
  });
  try {
    await Promise.all([
      completed,
      pipeline(createReadStream(source), child.stdin),
      pipeline(child.stdout, counter, createWriteStream(path, { flags: 'wx' })),
    ]);
  } finally {
    child.kill();
  }
}
// The transport and the opened member have separate identities. Only hash-verified
// archives can reach the extractor. Publish the member under its own cache lock.
async function unpack(asset: CaseAsset, source: string, destination: string): Promise<void> {
  const archive = asset.archive;
  if (
    !archive ||
    archive.bytes > archiveLimit(archive.kind) ||
    asset.bytes > archiveLimit(archive.kind)
  )
    throw new Error('Archive exceeds extraction budget');
  const staging = await mkdtemp(`${destination}.tmp-`);
  try {
    let member: string;
    if (archive.kind === 'zip') {
      await extractAllowedZip(
        createReadStream(source, { highWaterMark: 8192 }),
        staging,
        [archive.member],
        asset.bytes,
      );
      member = join(staging, archive.member);
    } else {
      member = join(staging, 'payload');
      if (archive.kind === 'bzip2') await decodeBzip2(source, member, asset.bytes);
      else
        await writeFile(
          member,
          gunzipSync(await readFile(source), { maxOutputLength: asset.bytes }),
        );
    }
    if (!(await validBlob(member, asset.sha256, asset.bytes)))
      throw new Error('Unpacked checksum or size mismatch');
    await rename(member, destination);
  } finally {
    await rm(staging, { recursive: true, force: true });
  }
}

export async function fetchAsset(asset: CaseAsset, options: DownloadOptions): Promise<string> {
  if (asset.archive) {
    const destination = blobPath(asset.sha256, options.cacheRoot);
    const { archive, ...transport } = asset;
    const range = archive.kind === 'zip' ? archive.range : undefined;
    if (
      archive.sha256 === asset.sha256 ||
      archive.bytes > archiveLimit(archive.kind) ||
      asset.bytes > archiveLimit(archive.kind) ||
      (range && !validZipRange(range, archive.bytes))
    )
      throw new Error('Invalid archive bounds or identity');
    if (await validBlob(destination, asset.sha256, asset.bytes)) return destination;
    const source = await fetchTransport(
      { ...transport, sha256: archive.sha256, bytes: archive.bytes },
      options,
      range,
    );
    const release = await acquireLock(`${destination}.lock`);
    try {
      if (!(await validBlob(destination, asset.sha256, asset.bytes)))
        await unpack(asset, source, destination);
      return destination;
    } finally {
      await release();
    }
  }
  return fetchTransport(asset, options);
}

async function fetchTransport(
  asset: CaseAsset,
  options: DownloadOptions,
  range?: ZipMemberRange,
): Promise<string> {
  const destination = blobPath(asset.sha256, options.cacheRoot);
  if (await validBlob(destination, asset.sha256, asset.bytes)) return destination;
  if (options.offline) throw new Error(`Offline cache miss for ${asset.sha256}`);
  const urls = [asset.resolvedUrl, ...(asset.mirrors ?? [])].filter(
    (candidate): candidate is string => candidate !== undefined,
  );
  if (urls.length === 0) throw new Error(`No URL for external asset ${asset.path}`);
  const release = await acquireLock(`${destination}.lock`);
  try {
    if (await validBlob(destination, asset.sha256, asset.bytes)) return destination;
    await mkdir(dirname(destination), { recursive: true });
    const temporary = `${destination}.tmp-${process.pid}-${Date.now()}`;
    let lastError: unknown;
    const retries = options.retries ?? 2;
    for (const url of urls) {
      for (let attempt = 0; attempt <= retries; attempt += 1) {
        try {
          await rm(temporary, { force: true });
          await fetchOnce(
            url,
            temporary,
            asset,
            Math.min(options.maximumBytes ?? asset.bytes, asset.bytes),
            options.timeoutMs ?? Math.min(7_200_000, 60_000 + Math.ceil(asset.bytes / 1024)),
            options.fetchImplementation ?? fetch,
            range,
          );
          await rename(temporary, destination);
          return destination;
        } catch (error: unknown) {
          lastError = error;
          await rm(temporary, { force: true });
          if (attempt < retries) {
            await new Promise((resolve) => setTimeout(resolve, 50 * 2 ** attempt));
          }
        }
      }
    }
    throw lastError instanceof Error ? lastError : new Error(String(lastError));
  } finally {
    await release();
  }
}

export async function cleanTemporaryFiles(cacheRoot: string, olderThanMs: number): Promise<number> {
  const base = `${cacheRoot}/blobs/sha256`;
  let removed = 0;
  async function visit(directory: string): Promise<void> {
    let entries: Dirent[];
    try {
      entries = await import('node:fs/promises').then(({ readdir }) =>
        readdir(directory, { withFileTypes: true }),
      );
    } catch {
      return;
    }
    await Promise.all(
      entries.map(async (entry) => {
        const path = `${directory}/${entry.name}`;
        if (entry.isDirectory()) return visit(path);
        if (!entry.name.includes('.tmp-')) return;
        const info = await stat(path);
        if (Date.now() - info.mtimeMs > olderThanMs) {
          await rm(path, { force: true });
          removed += 1;
        }
      }),
    );
  }
  await visit(base);
  return removed;
}

import { createHash } from 'node:crypto';
import { mkdtemp, readdir, readFile, rm, stat, writeFile } from 'node:fs/promises';
import { createServer } from 'node:http';
import type { AddressInfo } from 'node:net';
import { tmpdir } from 'node:os';
import { gzipSync } from 'node:zlib';
import { zipSync } from 'fflate';
import { afterEach, describe, expect, it } from 'vitest';
import { loadCatalog } from '../src/catalog/load.js';
import { fromRoot } from '../src/catalog/paths.js';
import type { CaseAsset } from '../src/catalog/types.js';
import { fetchAsset } from '../src/download/fetch.js';
import { extractAllowedZip, validateArchiveMember } from '../src/materialize/archive.js';
import { materializeCase } from '../src/materialize/index.js';
import { createCorpusServer } from '../src/server/index.js';
import { rangeStarts } from '../src/server/ranges.js';

const cleanup: Array<() => Promise<void>> = [];

afterEach(async () => {
  await Promise.all(cleanup.splice(0).map(async (fn) => fn()));
});

async function listen(server: ReturnType<typeof createServer>): Promise<number> {
  await new Promise<void>((resolve, reject) => {
    server.once('error', reject);
    server.listen(0, '127.0.0.1', resolve);
  });
  cleanup.push(async () => {
    await new Promise<void>((resolve, reject) =>
      server.close((error) => (error ? reject(error) : resolve())),
    );
  });
  return (server.address() as AddressInfo).port;
}

it.each([
  'https://modiseuwest.blob.core.windows.net/modis-061-cogs/MOD13Q1/08/05/2024177/MOD13Q1.A2024177.h08v05.061.2024195021251_250m_16_days_NDVI.tif',
  'https://modiseuwest.blob.core.windows.net/modis-061-cogs/MOD13Q1/08/05/2024177/MOD13Q1.A2024177.h08v05.061.2024195021251_250m_16_days_EVI.tif',
  'https://sentinel3euwest.blob.core.windows.net/sentinel-3/SLSTR/SL_2_LST___/2024/06/30/S3B_SL_2_LST____20240630T182831_20240630T183131_20240701T122450_0179_094_355_2340_PS2_O_NT_004.SEN3/LST_in.nc',
  'https://landsateuwest.blob.core.windows.net/landsat-c2/level-2/standard/oli-tirs/2024/044/034/LC09_L2SP_044034_20240625_20240626_02_T1/LC09_L2SP_044034_20240625_20240626_02_T1_QA_PIXEL.TIF',
  'https://landsateuwest.blob.core.windows.net/landsat-c2/level-2/standard/tm/1989/044/034/LT04_L2SP_044034_19890727_20200916_02_T1/LT04_L2SP_044034_19890727_20200916_02_T1_QA_PIXEL.TIF',
  'https://landsateuwest.blob.core.windows.net/landsat-c2/level-2/standard/etm/2002/044/034/LE07_L2SP_044034_20020629_20200916_02_T1/LE07_L2SP_044034_20020629_20200916_02_T1_QA_PIXEL.TIF',
])(
  'resolves only the exact public Planetary Computer blob and keeps the unsigned cache identity %s',
  async (resolvedUrl) => {
    const cacheRoot = await mkdtemp(`${tmpdir()}/landsat-`);
    cleanup.push(async () => rm(cacheRoot, { recursive: true }));
    const bytes = Uint8Array.of(12, 34);
    const asset: CaseAsset = {
      path: 'QA_PIXEL.TIF',
      sourceId: 'test',
      role: 'primary',
      storage: 'external',
      resolvedUrl,
      bytes: 2,
      sha256: createHash('sha256').update(bytes).digest('hex'),
    };
    let calls = 0;
    const options = { cacheRoot, retries: 0 };
    await expect(
      fetchAsset(asset, {
        ...options,
        fetchImplementation: async () => Response.json({ href: `${resolvedUrl}2?sig=mock` }),
      }),
    ).rejects.toThrow('different');
    const path = await fetchAsset(asset, {
      ...options,
      fetchImplementation: async (input, init) => {
        expect(init?.redirect).toBe('error');
        if (calls++ === 0) {
          const url = new URL(String(input));
          expect(url.origin + url.pathname).toBe(
            'https://planetarycomputer.microsoft.com/api/sas/v1/sign',
          );
          expect(url.searchParams.get('href')).toBe(resolvedUrl);
          return Response.json({ href: `${resolvedUrl}?sig=mock` });
        }
        expect(input).toBe(`${resolvedUrl}?sig=mock`);
        return new Response(bytes);
      },
    });
    expect(calls).toBe(2);
    expect(await fetchAsset(asset, { ...options, offline: true })).toBe(path);
    expect(asset.resolvedUrl).toBe(resolvedUrl);
  },
);

it('streams a selected ZIP member across chunk boundaries without extracting its siblings', async () => {
  const folder = await mkdtemp(`${tmpdir()}/burst-`);
  cleanup.push(async () => rm(folder, { recursive: true }));
  const bytes = Uint8Array.from({ length: 40123 }, (_, i) => i % 251);
  const archive = zipSync({ skip: Uint8Array.of(1), 'iw/vv.tiff': bytes }, { level: 0 });
  async function* chunks() {
    for (let i = 0; i < archive.length; i += 1023) yield archive.subarray(i, i + 1023);
  }
  await extractAllowedZip(chunks(), folder, ['iw/vv.tiff'], bytes.length);
  expect(await readdir(folder)).toEqual(['iw']);
  expect(await readFile(`${folder}/iw/vv.tiff`)).toEqual(Buffer.from(bytes));
});

describe('downloading, archives, and range serving', () => {
  it('downloads atomically, reuses cache, fails offline misses, and rejects bad checksums', async () => {
    const bytes = new Uint8Array([1, 2, 3, 4]);
    let requests = 0;
    const upstream = createServer((request, response) => {
      expect(request.headers['accept-encoding']).toBe('identity');
      requests += 1;
      response.writeHead(200, { 'Content-Length': bytes.byteLength });
      response.end(bytes);
    });
    const port = await listen(upstream);
    const cacheRoot = await mkdtemp(`${tmpdir()}/corpus-download-`);
    cleanup.push(async () => rm(cacheRoot, { recursive: true }));
    const asset: CaseAsset = {
      path: 'input.bin',
      role: 'primary',
      storage: 'external',
      sourceId: 'test',
      resolvedUrl: `http://127.0.0.1:${port}/input.bin`,
      bytes: bytes.byteLength,
      sha256: createHash('sha256').update(bytes).digest('hex'),
    };
    const first = await fetchAsset(asset, { cacheRoot });
    expect(await readFile(first)).toEqual(Buffer.from(bytes));
    expect(await fetchAsset(asset, { cacheRoot, offline: true })).toBe(first);
    expect(requests).toBe(1);
    const prefixFiles = await readdir(`${cacheRoot}/blobs/sha256/${asset.sha256.slice(0, 2)}`);
    expect(prefixFiles.some((name) => name.includes('.tmp-'))).toBe(false);
    await expect(fetchAsset({ ...asset, sha256: '11'.repeat(32) }, { cacheRoot })).rejects.toThrow(
      'Checksum mismatch',
    );
    await expect(
      fetchAsset({ ...asset, sha256: '22'.repeat(32) }, { cacheRoot, offline: true }),
    ).rejects.toThrow('Offline cache miss');
  });

  it('rejects traversal and absolute archive paths', () => {
    expect(() => validateArchiveMember('../escape.bin')).toThrow('Unsafe archive member');
    expect(() => validateArchiveMember('/absolute.bin')).toThrow('Unsafe archive member');
    expect(() => validateArchiveMember('safe/file.bin')).not.toThrow();
  });

  it('bounds archive expansion while streaming', async () => {
    const destination = await mkdtemp(`${tmpdir()}/corpus-archive-`);
    cleanup.push(async () => rm(destination, { recursive: true }));
    const archive = zipSync({ 'large.bin': new Uint8Array(1024 * 1024) });
    await expect(extractAllowedZip(archive, destination, ['large.bin'], 1024)).rejects.toThrow(
      'configured limit',
    );
  });

  it('materializes copies that cannot mutate canonical blobs', async () => {
    const catalog = await loadCatalog();
    const corpusCase = catalog.cases.find((candidate) => candidate.id === 'ordinary/qoi/rgba-2x2');
    const asset = corpusCase?.assets[0];
    if (!corpusCase || !asset) throw new Error('QOI materialization fixture is missing');
    const cacheRoot = await mkdtemp(`${tmpdir()}/corpus-materialize-`);
    cleanup.push(async () => rm(cacheRoot, { recursive: true }));
    const directory = await materializeCase(corpusCase, {
      root: fromRoot(),
      cacheRoot,
      offline: true,
    });
    const source = `${fromRoot()}/assets/vendored/sha256/${asset.sha256.slice(0, 2)}/${asset.sha256}`;
    const output = `${directory}/${asset.path}`;
    expect((await stat(output)).ino).not.toBe((await stat(source)).ino);
    const canonical = await readFile(source);
    await writeFile(output, new Uint8Array(canonical.byteLength));
    expect(await readFile(source)).toEqual(canonical);
  });

  it('serves GET, HEAD, 206, 304, and 416 with SHA-256 ETags and CORS', async () => {
    const catalog = await loadCatalog();
    const corpusCase = catalog.cases.find((candidate) => candidate.id === 'ordinary/qoi/rgba-2x2');
    if (!corpusCase) throw new Error('QOI server fixture is missing');
    const asset = corpusCase.assets[0];
    if (!asset) throw new Error('QOI server fixture has no asset');
    const cacheRoot = await mkdtemp(`${tmpdir()}/corpus-server-`);
    cleanup.push(async () => rm(cacheRoot, { recursive: true }));
    const server = await createCorpusServer([corpusCase], {
      root: fromRoot(),
      cacheRoot,
      offline: true,
    });
    const port = await listen(server);
    const url = `http://127.0.0.1:${port}/cases/${corpusCase.id}/${corpusCase.layout.entrypoint}`;
    const html = await (await fetch(new URL('/range-check', url))).text();
    expect(html).toContain(asset.sha256);
    expect(html).toContain(`/cases/${corpusCase.id}`);
    expect(rangeStarts(2 ** 32 + 3000)).toContain(2 ** 32 - 2048);
    const head = await fetch(url, { method: 'HEAD' });
    expect(head.status).toBe(200);
    expect(head.headers.get('content-length')).toBe(String(asset.bytes));
    expect(head.headers.get('access-control-allow-origin')).toBe('*');
    const etag = head.headers.get('etag');
    expect(etag).toBe(`"sha256-${asset.sha256}"`);
    const partial = await fetch(url, { headers: { Range: 'bytes=1-3' } });
    expect(partial.status).toBe(206);
    expect(partial.headers.get('content-range')).toBe(`bytes 1-3/${asset.bytes}`);
    expect((await partial.arrayBuffer()).byteLength).toBe(3);
    expect((await fetch(url, { headers: { Range: 'bytes=999999-' } })).status).toBe(416);
    if (!etag) throw new Error('Server omitted ETag');
    expect((await fetch(url, { headers: { 'If-None-Match': etag } })).status).toBe(304);
  });
});

it.each(['zip', 'gzip'] as const)(
  'pins %s transport and member independently and reuses verified offline archives',
  async (kind) => {
    const cacheRoot = await mkdtemp(`${tmpdir()}/corpus-member-`);
    cleanup.push(async () => rm(cacheRoot, { recursive: true }));
    const bytes = Buffer.from('the selected raster');
    const member = 'directory/band.img';
    const archive =
      kind === 'zip' ? zipSync({ [member]: bytes, other: Uint8Array.of(1) }) : gzipSync(bytes);
    const digest = (data: Uint8Array) => createHash('sha256').update(data).digest('hex');
    let count = 0;
    const port = await listen(
      createServer((_request, response) => {
        count++;
        response.end(archive);
      }),
    );
    const asset: CaseAsset = {
      path: 'band.img',
      sourceId: 'test',
      role: 'primary',
      storage: 'external',
      resolvedUrl: `http://127.0.0.1:${port}/input`,
      sha256: digest(bytes),
      bytes: bytes.length,
      archive: { kind, member, bytes: archive.length, sha256: digest(archive) },
    };
    const path = await fetchAsset(asset, { cacheRoot });
    expect(await readFile(path)).toEqual(bytes);
    await rm(path);
    expect(await fetchAsset(asset, { cacheRoot, offline: true })).toBe(path);
    await expect(
      fetchAsset({ ...asset, sha256: '1'.repeat(64) }, { cacheRoot, offline: true }),
    ).rejects.toThrow('Unpacked checksum');
    await expect(
      fetchAsset({ ...asset, bytes: bytes.length - 1 }, { cacheRoot, offline: true }),
    ).rejects.toThrow();
    expect(count).toBe(1);
  },
);

describe('range-selected ZIP transport', () => {
  const member = 'instrument data/file.bin';
  const contents = Buffer.from('measurement');
  const archive = Buffer.from(zipSync({ unrelated: Buffer.alloc(4096, 7), [member]: contents }));
  const start = archive.indexOf(member) - 30;
  const end = start + 30 + Buffer.byteLength(member) + archive.readUInt32LE(start + 18);
  const fragment = archive.subarray(start, end);
  const digest = (input: Uint8Array) => createHash('sha256').update(input).digest('hex');
  const range = { offset: start, objectBytes: archive.length };
  const transport = {
    kind: 'zip' as const,
    member,
    bytes: fragment.length,
    sha256: digest(fragment),
    range,
  };
  const requestRange = `bytes=${start}-${end - 1}`;
  const responseRange = `bytes ${start}-${end - 1}/${archive.length}`;
  async function setup(serve: Parameters<typeof listen>[0]) {
    const cacheRoot = await mkdtemp(`${tmpdir()}/corpus-range-`);
    cleanup.push(async () => rm(cacheRoot, { recursive: true }));
    const port = await listen(serve);
    const asset: CaseAsset = {
      path: 'file.bin',
      sourceId: 'test',
      role: 'primary',
      storage: 'external',
      resolvedUrl: `http://127.0.0.1:${port}/input.zip`,
      sha256: digest(contents),
      bytes: contents.length,
      archive: transport,
    };
    return { asset, options: { cacheRoot, retries: 0 } };
  }

  it('hashes a complete ZIP local record and verifies it again offline before extraction', async () => {
    const requests: (string | undefined)[] = [];
    const { asset, options } = await setup(
      createServer((req, res) => {
        requests.push(req.headers.range);
        res.writeHead(206, { 'Content-Range': responseRange, 'Content-Length': fragment.length });
        res.end(fragment);
      }),
    );
    const [first, second] = await Promise.all([
      fetchAsset(asset, options),
      fetchAsset(asset, options),
    ]);
    expect(first).toBe(second);
    expect(await readFile(first)).toEqual(contents);
    await rm(first);
    expect(await readFile(await fetchAsset(asset, { ...options, offline: true }))).toEqual(
      contents,
    );
    expect(requests).toEqual([requestRange]);
    await expect(
      fetchAsset(
        { ...asset, archive: { ...transport, range: { ...range, offset: archive.length } } },
        options,
      ),
    ).rejects.toThrow('Invalid archive bounds');
    await expect(fetchAsset({ ...asset, sha256: '66'.repeat(32) }, options)).rejects.toThrow(
      'Unpacked checksum',
    );
    expect(requests).toHaveLength(1);
  });

  it.each(['ignored', 'different interval', 'different total', 'short', 'changed bytes'])(
    'refuses %s and keeps the cache clean',
    async (fault) => {
      const { asset, options } = await setup(
        createServer((_req, res) => {
          if (fault === 'ignored') return res.end(archive);
          const header =
            fault === 'different interval'
              ? `bytes 0-${fragment.length - 1}/${archive.length}`
              : fault === 'different total'
                ? `bytes ${start}-${end - 1}/${archive.length + 1}`
                : responseRange;
          const body =
            fault === 'short'
              ? fragment.subarray(1)
              : fault === 'changed bytes'
                ? Buffer.alloc(fragment.length, 2)
                : fragment;
          res.writeHead(206, { 'Content-Range': header, 'Content-Length': body.length });
          res.end(body);
        }),
      );
      await expect(fetchAsset(asset, options)).rejects.toThrow(
        fault === 'changed bytes' ? 'Checksum mismatch' : 'exact ZIP member range',
      );
      await expect(fetchAsset(asset, { ...options, offline: true })).rejects.toThrow(
        'Offline cache miss',
      );
      expect(
        (await readdir(options.cacheRoot, { recursive: true })).some(
          (path) => path.includes('.tmp-') || path.endsWith('.lock'),
        ),
      ).toBe(false);
    },
  );
});

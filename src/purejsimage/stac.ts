import { readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { arrayValue, callable, record } from './guards.js';

const origin = 'https://scene.invalid';

// The tiny generated response and its three files are the entire transport.
// A missing URL or unsupported range never falls through to global fetch.
export function localStacFetch(files: ReadonlyMap<string, Uint8Array>): typeof globalThis.fetch {
  return async (input, init) => {
    init?.signal?.throwIfAborted();
    const url = new URL(typeof input === 'string' || input instanceof URL ? input : input.url);
    const search = url.pathname === '/search';
    const file = files.get(search ? 'page.json' : url.pathname.slice(1));
    if (
      !file ||
      url.origin !== origin ||
      url.username ||
      url.password ||
      url.hash ||
      (!search && url.search) ||
      (init?.method ?? 'GET') !== 'GET'
    )
      throw new Error('Unexpected offline STAC request');
    if (search)
      return new Response(Uint8Array.from(file), {
        headers: { 'content-type': 'application/geo+json' },
      });
    const range = /^bytes=(\d+)-(\d+)$/u.exec(new Headers(init?.headers).get('range') ?? '');
    const first = Number(range?.[1]);
    const end = Number(range?.[2]);
    if (
      !Number.isSafeInteger(first) ||
      !Number.isSafeInteger(end) ||
      end < first ||
      first >= file.length
    )
      throw new Error('Invalid offline STAC byte range');
    const last = Math.min(file.length - 1, end);
    return new Response(file.slice(first, last + 1), {
      status: 206,
      headers: { 'content-range': `bytes ${first}-${last}/${file.length}` },
    });
  };
}

export async function openOffsetControl(directory: string, browser: unknown, reader: unknown) {
  const files = new Map<string, Uint8Array>();
  for (const name of ['page.json', 'red.tif', 'nir.tif', 'scl.tif'])
    files.set(name, Uint8Array.from(await readFile(join(directory, name))));
  const fetch = localStacFetch(files);
  const search = callable(record(browser, 'STAC API').searchStacItems, 'searchStacItems');
  const open = callable(
    record(reader, 'Sentinel-2 API').openSentinel2StacScene,
    'openSentinel2StacScene',
  );
  const items = arrayValue(
    await search({
      endpoint: `${origin}/search`,
      collections: ['sentinel-2-l2a'],
      bbox: [-124, 37, -122, 38],
      limit: 1,
      fetch,
    }),
    'STAC items',
  );
  if (items.length !== 1) throw new Error('Missing offset-applied STAC control');
  return record(
    await open(items[0], {
      allowedOrigins: [origin],
      products: ['ndvi', 'cloud-mask'],
      fetch,
    }),
    'Sentinel-2 STAC document',
  );
}

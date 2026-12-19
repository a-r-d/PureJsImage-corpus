import { createHash } from 'node:crypto';
import { expect, it, vi } from 'vitest';
import { loadCatalog } from '../src/catalog/load.js';
import type { SatelliteAnalysis } from '../src/catalog/types.js';
import { compareSatelliteAnalysis } from '../src/purejsimage/satellite.js';
import { localStacFetch } from '../src/purejsimage/stac.js';
import { validateSemantics } from '../src/validation/semantic.js';

const sha = (bytes: number[]) => createHash('sha256').update(Uint8Array.from(bytes)).digest('hex');

it('replays STAC ranges from local files only, including the short final range', async () => {
  const fetch = localStacFetch(new Map([['red.tif', Uint8Array.of(1, 3, 6, 9)]]));
  const href = 'https://scene.invalid/red.tif';
  const options = { headers: { range: 'bytes=2-80' } };
  const response = await fetch(href, options);
  expect(response.status).toBe(206);
  expect(response.headers.get('content-range')).toBe('bytes 2-3/4');
  expect(new Uint8Array(await response.arrayBuffer())).toEqual(Uint8Array.of(6, 9));
  for (const url of [
    `${href}?extra`,
    'https://other.invalid/red.tif',
    'https://scene.invalid/missing.tif',
  ])
    await expect(fetch(url, options)).rejects.toThrow('Unexpected offline');
  await expect(fetch(href)).rejects.toThrow('byte range');
  await expect(fetch(href, { headers: { range: 'bytes=4-8' } })).rejects.toThrow('byte range');
});
const region = { x: 5, y: 9, width: 2, height: 1 };
const pixelToWorld = [10, 0, 501000, 0, -10, 4100000];
const expected: SatelliteAnalysis = {
  // Canonical float32 zero and NaN, then one unflagged and one cloudy pixel.
  samplesSha256: sha([0, 0, 0, 0, 0, 0, 192, 127, 0, 1]),
  rgbaSha256: sha([1, 2, 3, 255, 0, 0, 0, 0, 0, 0, 0, 255, 255, 255, 255, 255]),
  windows: [
    {
      region,
      pixelToWorld,
      pixelRegistration: 'pixel-is-area',
      epsg: 32610,
      maskClouds: true,
      layers: [
        { product: 'ndvi', unit: 'ratio', values: [0, null] },
        { product: 'cloud-mask', unit: 'code', values: [0, 1] },
      ],
    },
  ],
};

function control() {
  const data = Float32Array.of(-0, NaN);
  new DataView(data.buffer).setUint32(4, 0x7fc00123, true);
  const result = {
    region,
    pixelToWorld: [...pixelToWorld],
    pixelRegistration: 'pixel-is-area',
    spatialReference: { authority: 'EPSG', code: 32610 },
    layers: [
      { product: 'ndvi', unit: 'ratio', data },
      { product: 'cloud-mask', unit: 'code', data: Uint8Array.of(0, 1) },
    ],
  };
  const visible = Uint8ClampedArray.of(1, 2, 3, 255, 0, 0, 0, 0);
  const api = {
    analyzeSatelliteRegion: vi.fn(async () => result),
    renderSatelliteLayer: ({ product }: { product: string }) =>
      product === 'ndvi' ? visible : Uint8ClampedArray.of(0, 0, 0, 255, 255, 255, 255, 255),
  };
  const check = (frames = 2, pixels = 4) =>
    compareSatelliteAnalysis(expected, {}, api, frames, pixels);
  return { check, api, data, result, visible };
}

it('checks the cropped grid, raw numerical bytes and rendered alpha separately', async () => {
  const { check, api, data, result, visible } = control();
  expect(await check()).toMatchObject({
    failures: [],
    pixels: 4,
    metadata: { satelliteLayers: 2, satelliteScalars: 4 },
  });
  expect(api.analyzeSatelliteRegion).toHaveBeenCalledWith(
    {},
    { region, maskClouds: true, products: ['ndvi', 'cloud-mask'] },
  );
  result.pixelToWorld[2] = 500999;
  data[1] = 0;
  visible[7] = 255;
  const { failures } = await check();
  expect(failures).toEqual([
    expect.stringContaining('registration'),
    expect.stringContaining('expected NaN'),
    expect.stringContaining('measurement digest'),
    expect.stringContaining('display digest'),
  ]);
});
it('rejects analysis above either limit before reading and checks units', async () => {
  const { check, result, api } = control();
  await expect(check(1)).rejects.toThrow('limits');
  await expect(check(2, 3)).rejects.toThrow('limits');
  expect(api.analyzeSatelliteRegion).not.toHaveBeenCalled();
  const layer = result.layers[0];
  if (!layer) throw Error('Missing control');
  layer.unit = 'K';
  await expect(check()).rejects.toThrow('units');
});
it('requires independent evidence, valid mask codes and an explicit analysis operation', async () => {
  const catalog = await loadCatalog();
  const c = catalog.cases.find((item) => item.id === 'geo/sentinel2/t10seg-20240625');
  if (c?.expected.comparison.method !== 'regions' || !c.expected.comparison.satellite)
    throw Error('Missing scene');
  const a = c.expected.comparison.satellite;
  const layer = a.windows[0]?.layers.find((l) => l.product === 'cloud-mask');
  if (!layer?.values) throw Error('Missing mask');
  layer.values[0] = 2;
  c.expected.operations = c.expected.operations.filter((op) => op !== 'satellite-analysis');
  c.certification.evidence = c.certification.evidence.filter(
    (e) => e.canonicalOutputSha256 !== a.samplesSha256,
  );
  c.expected.resourceLimits.maxFrames--;
  const issues = await validateSemantics(
    { ...catalog, cases: [c], collections: [] },
    process.cwd(),
  );
  expect(issues.map((i) => i.message)).toEqual(
    expect.arrayContaining([
      'regions exceed case limits',
      'invalid satellite analysis layer',
      'invalid optical analysis or missing digest evidence',
      'satellite analysis requires matching feature, operation and references',
    ]),
  );
});

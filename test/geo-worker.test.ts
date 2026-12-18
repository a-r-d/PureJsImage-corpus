import { expect, it, vi } from 'vitest';
import { loadCatalog } from '../src/catalog/load.js';
import { negativeGeoReaderId, readDocument, selectGeoReader } from '../src/purejsimage/worker.js';
import { verdictFor } from '../src/purejsimage/report.js';
import { validateSemantics } from '../src/validation/semantic.js';

it('targets the world-file reader for both malformed PNG companions', async () => {
  const { cases } = await loadCatalog();
  for (const id of ['negative/png/bad-checksum', 'negative/png/invalid-chunk-length']) {
    const c = cases.find((c) => c.id === id);
    if (!c) throw Error(`Missing ${id}`);
    expect(negativeGeoReaderId(c)).toBe('purejsimage/geo/world-file');
    expect(negativeGeoReaderId({ ...c, domain: 'geo' })).toBeUndefined();
  }
});

it('preserves only the named probe error and requires positive recognition', async () => {
  const error = Object.assign(new Error('bad tile size'), { code: 'INVALID_INPUT' });
  const reject = vi.fn(async () => {
    throw error;
  });
  const match = vi.fn(async () => ({ confidence: 1 }));
  const reader = (id: string, probe: () => Promise<{ confidence: number }>) => ({
    descriptor: { id, version: '1' },
    probe,
    open: async () => ({}),
  });
  const target = reader('target', reject),
    other = reader('other', match);
  await expect(selectGeoReader([other, target], {}, 'target')).rejects.toBe(error);
  expect(match).not.toHaveBeenCalled();
  await expect(selectGeoReader([target, other], {})).resolves.toBe(other);
  await expect(selectGeoReader([other], {}, 'target')).rejects.toThrow('UNSUPPORTED_FORMAT');
  await expect(
    selectGeoReader([reader('target', async () => ({ confidence: 0 }))], {}, 'target'),
  ).rejects.toThrow('UNSUPPORTED_FORMAT');
});

it('keeps the legacy NetCDF-4 samples and names repeated dimensions separately', async () => {
  const { cases } = await loadCatalog();
  const c = cases.find((entry) => entry.id === 'geo/netcdf/netcdf4-grouped');
  if (c?.expected.comparison.method !== 'regions') throw Error('Missing record arrays');
  expect(c.coverage.features).toContain('geo.pixel-space');
  const { regions } = c.expected.comparison;
  expect(regions).toHaveLength(7);
  expect(regions[0]).toMatchObject({
    dataset: 'br2',
    axes: [
      { id: 'D2', length: 2, coordinateType: 'index' },
      { id: 'Dr', length: 2, coordinateType: 'index' },
    ],
    noData: -127,
    validMask: [true, true, true, true],
    values: [-24, -26, -20, -22],
  });
  expect(regions.find((r) => r.dataset === 'br22')).toMatchObject({
    selection: { displayAxes: ['D2#2', 'D2#1'], fixedIndices: [{ axisId: 'Dr', index: 1 }] },
    values: [56, 54, 60, 58],
  });
});

it('checks non-affine coordinates and both records through the same native array', async () => {
  const catalog = await loadCatalog();
  const c = catalog.cases.find((c) => c.id === 'geo/netcdf-classic/netcdf-extra-dim-unlimited-nc');
  if (!c || c.expected.comparison.method !== 'regions') throw Error('Expected non-affine NetCDF');
  const r = c.expected.comparison.regions[0];
  if (!r?.axes || !('values' in r)) throw Error('Expected lookup axes and values');
  const lon = [-84.9375, -84.8125, -84];
  const records: number[] = [];
  const readPlane = async function* ({ fixedIndices }: { fixedIndices: { index: number }[] }) {
    records.push(fixedIndices[0]?.index ?? -1);
    const data = new Uint8Array(36);
    const view = new DataView(data.buffer);
    for (let i = 0; i < 9; i++) view.setFloat32(4 * i, 1e20);
    yield {
      data,
      x: 0,
      y: 0,
      width: 3,
      height: 3,
      stride: 12,
      format: { sampleType: 'float32', channels: 1, planar: false },
    };
  };
  const descriptor = {
    axes: [
      { id: 'time', length: 2 },
      {
        id: 'latitude',
        length: 3,
        unit: 'degrees_north',
        coordinates: { type: 'lookup', values: [33.0625, 33.1875, 33.3125] },
      },
      {
        id: 'longitude',
        length: 3,
        unit: 'degrees_east',
        coordinates: { type: 'lookup', values: lon },
      },
    ],
    sampleType: 'float32',
    components: [{}],
    capabilities: {
      planeReads: { kind: 'ordered-axis-pairs', pairs: [['longitude', 'latitude']] },
    },
  };
  const pixelSpace = { datasets: [{ id: 'pr' }], openDataset: () => ({ descriptor, readPlane }) };
  const close = vi.fn(),
    openDataset = vi.fn();
  const doc = { close, openDataset, datasets: [], pixelSpace };
  const run = () =>
    readDocument(
      { corpusCase: c, libraryPath: '.', materializedDirectory: '.' },
      doc,
      'geo',
      'test',
    );
  const result = await run();
  expect(result).toMatchObject({
    kind: 'success',
    adapter: 'geo',
    metadata: { pixelSpace: true, decodedFrames: 2 },
    outputBytes: 72,
  });
  expect(verdictFor(c, result)).toBe('pass');
  expect(records).toEqual([1, 0, 1]);
  lon[1] = -84.5;
  expect(verdictFor(c, await run())).toBe('fail');
  r.selection.sourceBands = [0, 1];
  await expect(run()).resolves.toMatchObject({
    kind: 'error',
    error: { message: expect.stringContaining('grid assertions') },
  });
  delete r.selection.sourceBands;
  r.pixelToWorld = [1, 0, 0, 0, 1, 0];
  await expect(run()).resolves.toMatchObject({
    kind: 'error',
    error: { message: expect.stringContaining('grid assertions') },
  });
  expect(openDataset).not.toHaveBeenCalled();
  expect(close).toHaveBeenCalledTimes(4);
  const lookup = r.axes[0]?.lookup;
  if (!lookup) throw Error('Expected first lookup');
  lookup.pop();
  const issues = await validateSemantics(
    { ...catalog, cases: [c], collections: [] },
    process.cwd(),
  );
  expect(issues.map((x) => x.message)).toEqual(
    expect.arrayContaining([
      expect.stringContaining('lookup coordinates'),
      expect.stringContaining('unsupported region operation'),
    ]),
  );
});

it('verifies the native scalar mask on an unregistered raster without accepting an affine', async () => {
  const { cases } = await loadCatalog();
  const c = cases.find((c) => c.id === 'geo/rmf/rmf-1bit-rsw');
  if (!c || c.expected.comparison.method !== 'regions') throw Error('Missing indexed RMF');
  const r = c.expected.comparison.regions[0];
  if (!r || !r.validMask) throw Error('Missing independent mask');
  const { x, y, width, height } = r.selection;
  const descriptor = { sampleType: 'uint8', axes: r.axes, components: [{}], noDataValue: 1 };
  const pixelSpace = {
    datasets: [{ id: 'index' }],
    openDataset: () => ({
      descriptor,
      async *readPlane() {
        yield {
          x,
          y,
          width,
          height,
          data: new Uint8Array(width * height).fill(1),
          stride: width,
          format: { sampleType: 'uint8', channels: 1, planar: false },
        };
      },
    }),
  };
  const run = () =>
    readDocument(
      { corpusCase: c, libraryPath: '.', materializedDirectory: '.' },
      { datasets: [], pixelSpace },
      'geo',
      'test',
    );
  expect(verdictFor(c, await run())).toBe('pass');
  descriptor.noDataValue = 0;
  expect(await run()).toMatchObject({
    regionFailures: [expect.stringContaining('marker mismatch')],
  });
  descriptor.noDataValue = 1;
  r.validMask[0] = true;
  expect(await run()).toMatchObject({ regionFailures: [expect.stringContaining('mask mismatch')] });
  r.pixelRegistration = 'pixel-is-point';
  await expect(run()).resolves.toMatchObject({
    kind: 'error',
    error: { message: expect.stringContaining('grid assertions') },
  });
});

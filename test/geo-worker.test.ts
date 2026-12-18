import { createHash } from 'node:crypto';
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

it('checks NITF 2DH codes, validity and pixel-only access', async () => {
  const catalog = await loadCatalog();
  const c = catalog.cases.find((entry) => entry.id === 'geo/nitf/nitf-u-1050a-ntf');
  if (c?.expected.comparison.method !== 'regions') throw Error('Missing C1 reference');
  const crop = c.expected.comparison.regions[1];
  if (!crop || !('values' in crop)) throw Error('Missing diagonal crop');
  const { x, y, width, height } = crop.selection;
  const data = Uint8Array.from(crop.values, Number);
  const one = {
    ...c,
    expected: {
      ...c.expected,
      operations: c.expected.operations.filter((op) => op !== 'full-decode'),
      comparison: { ...c.expected.comparison, regions: [crop] },
    },
  };
  const run = (overrides: Record<string, unknown> = {}, datasets: unknown[] = []) =>
    readDocument(
      { corpusCase: one, libraryPath: '.', materializedDirectory: '.' },
      {
        datasets,
        pixelSpace: {
          datasets: [{ id: 'image-1' }],
          openDataset: () => ({
            descriptor: {
              axes: ['x', 'y'].map((id) => ({ id, length: 1024, coordinates: { type: 'index' } })),
              sampleType: 'uint8',
              components: [{}],
              metadata: { compression: 'C1', coding: '2DH', mode: 'B', bitsPerSample: 1 },
              ...overrides,
            },
            async *readPlane() {
              yield {
                x,
                y,
                width,
                height,
                stride: width,
                data,
                format: { sampleType: 'uint8', channels: 1, planar: false },
              };
            },
          }),
        },
      },
      'geo',
      'test',
    );
  expect(verdictFor(one, await run())).toBe('pass');
  for (const override of [
    { noDataValue: 0 },
    { noDataValue: 1 },
    { spatialReference: {} },
    { metadata: {} },
  ])
    expect(verdictFor(one, await run(override))).toBe('fail');
  expect(await run({}, [{}])).toMatchObject({ kind: 'error' });
  data.reverse();
  expect(verdictFor(one, await run())).toBe('fail');
  delete c.expected.metadata.pixelSpace;
  const issues = await validateSemantics(
    { ...catalog, cases: [c], collections: [] },
    process.cwd(),
  );
  expect(issues.map((i) => i.message)).toContain('NITF 2DH requires pixel space');
});

it('checks every RPC double and rejects invented registration or missing data', async () => {
  const catalog = await loadCatalog();
  const c = catalog.cases.find((entry) => entry.id === 'geo/geotiff/byte-rpc-tif');
  if (c?.expected.comparison.method !== 'regions') throw Error('Missing RPC reference');
  const tag = Array.from({ length: 92 }, (_, i) => i + 0.125);
  const packed = Buffer.alloc(736);
  for (const [i, n] of tag.entries()) packed.writeDoubleBE(n, 8 * i);
  c.expected.metadata.rpcTagSha256 = createHash('sha256').update(packed).digest('hex');
  // A small stand-in uses only the pinned interior crop.
  const crop = c.expected.comparison.regions[0];
  if (!crop || !('values' in crop)) throw Error('Missing reference crop');
  const pixels = Uint8Array.from(crop.values.map((v) => Number(v)));
  const descriptor = {
    axes: ['x', 'y'].map((id) => ({ id, length: 20, coordinates: { type: 'index' } })),
    sampleType: 'uint8',
    components: [{}],
  };
  const pixelSpace = {
    datasets: [{ id: 'series-0' }],
    openDataset: () => ({
      descriptor,
      async *readPlane() {
        yield {
          x: 6,
          y: 7,
          width: 5,
          height: 3,
          stride: 5,
          data: pixels,
          format: { sampleType: 'uint8', channels: 1, planar: false },
        };
      },
    }),
  };
  const one = {
    ...c,
    expected: {
      ...c.expected,
      operations: c.expected.operations.filter((op) => op !== 'full-decode'),
      comparison: { ...c.expected.comparison, regions: [crop] },
    },
  };
  const run = (profile: unknown = { rpcTag: tag }, datasets: unknown[] = []) =>
    readDocument(
      { corpusCase: one, libraryPath: '.', materializedDirectory: '.' },
      { pixelSpace, datasets, inspectStructure: () => ({ geospatialMetadata: [profile] }) },
      'geo',
      'test',
    );
  expect(verdictFor(one, await run())).toBe('pass');
  expect(verdictFor(one, await run({ rpcTag: tag.with(91, 91.125 + 1e-13) }))).toBe('fail');
  for (const profile of [
    {},
    { rpcTag: tag.slice(0, 91) },
    { rpcTag: tag.with(5, NaN) },
    { rpcTag: tag, affine: [1, 0, 0, 0, 1, 0] },
    { rpcTag: tag, geographicCrs: 4326 },
  ])
    expect(await run(profile)).toMatchObject({ kind: 'error' });
  expect(await run({ rpcTag: tag }, [{}])).toMatchObject({ kind: 'error' });
  Object.assign(descriptor, { noDataValue: 0 });
  expect(verdictFor(one, await run())).toBe('fail');
  delete c.expected.metadata.rpcTagSha256;
  const issues = await validateSemantics(
    { ...catalog, cases: [c], collections: [] },
    process.cwd(),
  );
  expect(issues.map((i) => i.message)).toContainEqual(expect.stringContaining('tag digest'));
});

it('checks unverified Zarr attributes separately and refuses geographic results in pixel space', async () => {
  const catalog = await loadCatalog();
  const c = catalog.cases.find((entry) => entry.id === 'geo/geozarr/int16-2x3');
  if (c?.expected.comparison.method !== 'regions') throw Error('Missing unregistered Zarr');
  const raw = { crs: 'EPSG:4326', transform: [10, 0.5, 0, 20, 0, -0.5] };
  const values = [7, 1, -1, 32767, -32768, 42];
  const descriptor = {
    axes: [
      { id: 'y', kind: 'index', length: 2, coordinates: { type: 'index' } },
      { id: 'x', kind: 'index', length: 3, coordinates: { type: 'index' } },
    ],
    sampleType: 'int16',
    components: [{}],
    noDataValue: 0,
    capabilities: { planeReads: { kind: 'ordered-axis-pairs', pairs: [['x', 'y']] } },
  };
  const pixelSpace = {
    datasets: [{ id: 'pixels' }],
    openDataset: () => ({
      descriptor,
      async *readPlane({
        x,
        y,
        width,
        height,
      }: {
        x: number;
        y: number;
        width: number;
        height: number;
      }) {
        const data = new Uint8Array(width * height * 2);
        const view = new DataView(data.buffer);
        for (let i = 0; i < height; i++)
          for (let j = 0; j < width; j++)
            view.setInt16(2 * (i * width + j), values[(y + i) * 3 + x + j] ?? 0);
        yield {
          x,
          y,
          width,
          height,
          data,
          stride: width * 2,
          format: { sampleType: 'int16', channels: 1, planar: false },
        };
      },
    }),
  };
  const run = (datasets: unknown[] = []) =>
    readDocument(
      { corpusCase: c, libraryPath: '.', materializedDirectory: '.' },
      { datasets, pixelSpace, metadata: { unverifiedGeoreferencing: raw } },
      'geo',
      'test',
    );
  const result = await run();
  expect(result).toMatchObject({
    kind: 'success',
    metadata: { regions: 3, pixelSpace: true, decodedPixels: 6 },
  });
  expect(verdictFor(c, result)).toBe('pass');
  raw.transform[0] = 11;
  expect(verdictFor(c, await run())).toBe('fail');
  raw.transform[0] = 10;
  raw.crs = 'EPSG:3857';
  expect(verdictFor(c, await run())).toBe('fail');
  raw.crs = 'EPSG:4326';
  descriptor.axes.reverse();
  expect(verdictFor(c, await run())).toBe('fail');
  descriptor.axes.reverse();
  await expect(run([{}])).resolves.toMatchObject({
    kind: 'error',
    error: { message: expect.stringContaining('map grid') },
  });
  Object.assign(descriptor, { spatialReference: { crs: raw.crs } });
  expect(verdictFor(c, await run())).toBe('fail');
  delete c.expected.metadata.unverifiedCrs;
  const issues = await validateSemantics(
    { ...catalog, cases: [c], collections: [] },
    process.cwd(),
  );
  expect(issues.map((i) => i.message)).toContainEqual(
    expect.stringContaining('raw map attributes'),
  );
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

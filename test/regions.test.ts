import { createHash } from 'node:crypto';
import { expect, it, vi } from 'vitest';
import { loadCatalog } from '../src/catalog/load.js';
import type { Region } from '../src/catalog/types.js';
import {
  assembleRegion,
  compareSamples,
  ngffStackMetadata,
  runRegions,
  satelliteMetadata,
} from '../src/purejsimage/regions.js';
import { verdictFor } from '../src/purejsimage/report.js';

import { planeRequests } from '../src/purejsimage/worker.js';
import { validateSemantics } from '../src/validation/semantic.js';

it('preserves EIGER detector counts and frame order in the five-crop digest', async () => {
  const catalog = await loadCatalog();
  const c = catalog.cases.find((entry) => entry.id === 'scientific/eiger/200hz-0-1dpf-1-master-h5');
  if (c?.expected.comparison.method !== 'regions') throw new Error('Missing EIGER reference');
  const { processing, regions } = c.expected.comparison;
  expect(processing).toEqual({ segment: 1 });
  expect(regions.map((r) => r.selection.fixedIndices[0]?.index)).toEqual([49, 49, 0, 0, 49]);
  const hash = createHash('sha256');
  for (const region of regions) {
    if (!('values' in region)) throw new Error('Expected raw detector codes');
    const bytes = new Uint8Array(region.values.length * 2);
    const view = new DataView(bytes.buffer);
    for (const [index, value] of region.values.entries()) {
      if (value === null || !Number.isInteger(value) || value < 0 || value > 65535)
        throw new Error('Expected a uint16 sample');
      view.setUint16(index * 2, value);
    }
    hash.update(bytes);
  }
  const evidence = c.certification.evidence.find((item) => item.operation === 'hdf5_windows.py');
  expect(evidence?.canonicalOutputSha256).toBe(hash.digest('hex'));
});

it('detects NGFF dimension and channel order even when XY crops are unchanged', () => {
  const c = {
    id: 'c',
    kind: 'channel',
    length: 2,
    entries: [
      { name: 'A', color: 15 },
      { name: 'B', color: 0x009911 },
    ],
  };
  const z = { id: 'z', kind: 'space' };
  const descriptor = {
    axes: [c, z, { id: 'y' }, { id: 'x' }],
    metadata: { omeNgffVersion: '0.4' },
  };
  const original = ngffStackMetadata(descriptor);
  expect(original).toEqual({
    ngffVersion: '0.4',
    ngffAxes: 'c,z,y,x',
    ngffChannels: 'A,B',
    ngffColors: '00000F,009911',
  });
  expect(ngffStackMetadata({ ...descriptor, axes: [z, c, { id: 'y' }, { id: 'x' }] })).not.toEqual(
    original,
  );
  c.entries.reverse();
  expect(ngffStackMetadata(descriptor)).not.toEqual(original);
  c.entries.pop();
  expect(() => ngffStackMetadata(descriptor)).toThrow('Missing NGFF');
});

it('separates raw quality codes, missing temperature and calibrated zero probability', () => {
  const product = { metadata: { calibrationApplied: false, productId: 'scene' } };
  const grid = { noData: { kind: 'none' } };
  const spatialReference = { authority: 'EPSG', code: 32610 };
  const qa = { categorical: true, colorInterpretation: 'mask' };
  const optical = { grid, spatialReference, bands: [qa] };
  expect(satelliteMetadata('QA_RADSAT', product, optical, false)).toMatchObject({
    'QA_RADSAT.epsg': 32610,
    'QA_RADSAT.noData': 'none',
    'QA_RADSAT.categorical': true,
  });
  expect(() =>
    satelliteMetadata('QA_PIXEL', product, { ...optical, bands: [{ ...qa, scale: 1 }] }, false),
  ).toThrow('calibration');
  expect(() =>
    satelliteMetadata('ST_QA', product, { ...optical, bands: [{ noData: -9999 }] }, false),
  ).toThrow('no-data');
  expect(() =>
    satelliteMetadata('ST_B10', product, { ...optical, spatialReference: {} }, false),
  ).toThrow('registered');
  const prob = { categorical: false, scale: 1, offset: 0, unit: '%' };
  expect(
    satelliteMetadata('MSK_CLDPRB_20m', product, { ...optical, bands: [prob] }, false),
  ).toMatchObject({
    'MSK_CLDPRB_20m.noData': 'none',
    'MSK_CLDPRB_20m.offset': 0,
    'MSK_CLDPRB_20m.unit': '%',
  });
});

it('detects shifted IW sample bounds and rejects implied georeferencing', () => {
  const product = { metadata: { calibrationApplied: false, debursted: false } };
  function descriptor(first: number) {
    const burst = {
      azimuthTime: 't',
      startLine: 0,
      firstValidSample: [first],
      lastValidSample: [8],
    };
    return {
      components: [{ id: 'real' }, { id: 'imaginary' }],
      metadata: { burstLayout: { linesPerBurst: 1, bursts: [burst] } },
    };
  }
  const result = satelliteMetadata('VV', product, descriptor(2), true);
  expect(result.componentOrder).toBe('real,imaginary');
  expect(result.burstLayoutSha256).toBe(
    createHash('sha256').update('[["t",0,[2],[8]]]').digest('hex'),
  );
  expect(satelliteMetadata('VV', product, descriptor(3), true).burstLayoutSha256).not.toBe(
    result.burstLayoutSha256,
  );
  expect(() =>
    satelliteMetadata('VV', product, { ...descriptor(2), spatialReference: {} }, true),
  ).toThrow('unregistered');
});

it('covers all bins in an alternate plane without increasing frame or pixel budgets', () => {
  const ds = {
    axes: [
      { id: 'x', length: 16 },
      { id: 'y', length: 16 },
      { id: 'energy', length: 4096 },
    ],
    capabilities: {
      planeReads: {
        kind: 'ordered-axis-pairs',
        pairs: [
          ['x', 'y'],
          ['energy', 'x'],
        ],
      },
    },
  };
  const planes = planeRequests(ds, 1000, 1048576);
  expect(planes).toHaveLength(16);
  expect(planes?.[15]).toMatchObject({
    displayAxes: ['energy', 'x'],
    width: 4096,
    height: 16,
    fixedIndices: [{ axisId: 'y', index: 15 }],
  });
  expect(() => planeRequests(ds, 15, 1048576)).toThrow('maxFrames');
  expect(() => planeRequests(ds, 1000, 1048575)).toThrow('maxDecodedPixels');
});
const selection = {
  x: 3,
  y: 4,
  width: 2,
  height: 1,
  displayAxes: ['x', 'y'],
  fixedIndices: [],
} satisfies Region['selection'];
const region: Region = { selection, sampleType: 'uint16', values: [258, 772] };
const block = {
  x: 3,
  y: 4,
  width: 2,
  height: 1,
  stride: 4,
  data: Uint8Array.of(1, 2, 3, 4),
  format: { sampleType: 'uint16', channels: 1 },
};
async function* blocks(...items: unknown[]) {
  yield* items;
}

it('compares the BCF pixel total and stored aggregate separately before reduction', async () => {
  const c = (await loadCatalog()).cases.find(
    (item) => item.id === 'scientific/bcf/bruker-16x16-12bit-packed-8bit-bcf',
  );
  if (!c) throw Error('Missing BCF case');
  c.expected.operations = ['metadata', 'region-read'];
  c.expected.comparison = {
    method: 'regions',
    regions: [
      {
        ...region,
        dataset: 'map/0',
        reduction: { spectralAxis: 'energy', from: 0.42, to: 0.69, reduction: 'sum' },
      },
    ],
  };
  const bcf = { spectrum: 'SpectrumData0', spatialCounts: 20194, summedCounts: 20198 };
  const doc = {
    datasets: [{ id: 'map/0' }],
    openDataset: () => ({ descriptor: { metadata: { bcf } } }),
  };
  const api = {
    reduceSpectralRange: () => ({
      descriptor: { axes: [], sampleType: 'uint16', components: [{}] },
      readPlane: () => blocks(block),
    }),
  };
  const check = async () => verdictFor(c, await runRegions(c, doc, 'scientific', 'test', api));
  expect(await check()).toBe('pass');
  bcf.spatialCounts = bcf.summedCounts;
  expect(await check()).toBe('fail');
  bcf.spatialCounts = 20194;
  bcf.spectrum = 'SpectrumData1';
  expect(await check()).toBe('fail');
});

it('normalizes padded planes and out-of-order tiles, releases blocks and respects view offsets', async () => {
  const release = vi.fn();
  const item = {
    ...block,
    release,
    width: 1,
    planeStride: 6,
    format: { ...block.format, channels: 2, planar: true },
  };
  const right = { ...item, x: 4, data: Uint8Array.of(0, 3, 4, 0, 0, 0, 0, 7, 8).subarray(1) };
  const left = { ...item, data: Uint8Array.of(1, 2, 0, 0, 0, 0, 5, 6) };
  const result = await assembleRegion(region, blocks(right, left), 2, false);
  expect([...result]).toEqual([1, 2, 5, 6, 3, 4, 7, 8]);
  expect(release).toHaveBeenCalledTimes(2);
  expect(
    compareSamples(
      {
        selection,
        sampleType: 'uint16',
        sha256: createHash('sha256').update(result).digest('hex'),
      },
      result,
    ),
  ).toBeUndefined();
  expect(
    compareSamples({ selection, sampleType: 'uint16', sha256: '0'.repeat(64) }, result),
  ).toContain('digest mismatch');
});

it('separates absent IRIS returns from weak reflectivity and checks the peak', async () => {
  const catalog = await loadCatalog();
  const c = catalog.cases.find((item) => item.id === 'geo/iris/iris-iristest-dat');
  if (!c || c.expected.comparison.method !== 'regions') throw Error('Expected IRIS windows');
  const [empty, weak, peak] = c.expected.comparison.regions;
  if (!empty || !weak || !peak || !('values' in weak) || !('values' in peak))
    throw Error('Missing IRIS samples');
  expect(empty.selection).toMatchObject({ x: 102, y: 111, width: 5, height: 3 });
  expect(empty.validMask).toEqual(Array(15).fill(false));
  const gdal = new Uint8Array(60);
  const view = new DataView(gdal.buffer);
  for (let i = 0; i < 15; i++) view.setFloat32(4 * i, -32);
  expect(compareSamples(empty, gdal)).toContain('expected -9999');
  expect(weak.values.slice(0, 4)).toEqual([-31.5, -9999, -18.5, -16]);
  expect(weak.validMask?.slice(0, 4)).toEqual([true, false, true, true]);
  expect(peak.values[7]).toBe(54.5);
  expect(peak.validMask).toEqual(Array(15).fill(true));
  expect(peak.pixelToWorld).toEqual(empty.pixelToWorld);
});

it('checks both complex GeoTIFF components in selection order and rejects a lost imaginary part', async () => {
  const catalog = await loadCatalog();
  const c = catalog.cases.find((item) => item.id === 'geo/geotiff/cint16-tif');
  if (!c || c.expected.comparison.method !== 'regions') throw Error('Expected CInt16');
  const r = c.expected.comparison.regions[0];
  if (!r || !('values' in r)) throw Error('Missing component values');
  expect(r.sampleType).toBe('int16');
  expect(r.selection.sourceBands).toEqual([0, 1]);
  const tile = {
    ...block,
    sampleType: 'int16',
    componentCount: 2,
    rowStrideElements: 4,
    data: Int16Array.of(-32768, 91, 32767, -42),
  };
  const createView = vi.fn(() => ({ readPixelRegion: () => blocks(tile) }));
  const descriptor = {
    sampleType: 'int16',
    spatialDimensions: { x: { id: 'x' }, y: { id: 'y' } },
    primaryLevelId: 'base',
    axes: [],
    levels: [
      {
        id: 'base',
        width: 20,
        height: 20,
        geometry: {
          pixelRegistration: 'pixel-is-area',
          pixelToWorld: r.pixelToWorld,
          noData: { kind: 'components', values: [0, 91] },
        },
      },
    ],
  };
  const doc = { datasets: [{ id: 'grid' }], openDataset: () => ({ descriptor, createView }) };
  r.selection = { ...selection, sourceBands: [1, 0] };
  r.values = [-32768, 91, 32767, -42];
  const check = async () => (await runRegions(c, doc, 'geo', 'test')).regionFailures;
  expect(await check()).toEqual([]);
  expect(createView).toHaveBeenCalledWith(expect.objectContaining({ sourceBands: [1, 0] }));
  tile.data[0] = 0;
  expect(await check()).toEqual([expect.stringContaining('Sample 0 expected -32768')]);
  descriptor.sampleType = 'float32';
  expect(await check()).toEqual([expect.stringContaining('sample type expected int16')]);
  descriptor.sampleType = 'int16';
  tile.componentCount = 1;
  await expect(check()).rejects.toThrow('component count');
  r.selection.sourceBands = [1];
  const issues = await validateSemantics(
    { ...catalog, cases: [c], collections: [] },
    process.cwd(),
  );
  expect(issues.map((i) => i.message)).toContain('invalid geo source band selection');
  tile.data = Int16Array.of(91, -42);
  tile.rowStrideElements = 2;
  r.values = [91, -42];
  r.validMask = [false, true];
  r.noData = 91;
  expect(await check()).toEqual([]);
});

it('matches the stored float32 marker exactly while checking the original decimal metadata', async () => {
  const c = (await loadCatalog()).cases.find((item) => item.id === 'geo/gtx/gtx-hydroc1-gtx');
  if (!c) throw new Error('Missing GTX case');
  const marker = -88.8888;
  const rounded = Math.fround(marker);
  const adjacent = Math.fround(rounded + 2 ** -17);
  const tile = {
    ...block,
    data: Float32Array.of(rounded, adjacent),
    sampleType: 'float32',
    componentCount: 1,
    rowStrideElements: 2,
  };
  const noData = { kind: 'scalar', value: marker };
  const r: Region = {
    selection,
    sampleType: 'float32',
    values: [rounded, adjacent],
    noData: marker,
    validMask: [false, true],
  };
  c.expected.comparison = { method: 'regions', regions: [r] };
  const dataset = {
    descriptor: {
      sampleType: 'float32',
      spatialDimensions: { x: { id: 'x' }, y: { id: 'y' } },
      primaryLevelId: 'base',
      axes: [],
      levels: [{ id: 'base', width: 5, height: 8, geometry: { noData } }],
    },
    createView: () => ({ readPixelRegion: () => blocks(tile) }),
  };
  const document = { datasets: [{ id: 'sample' }], openDataset: () => dataset };
  const check = async () => (await runRegions(c, document, 'geo', 'test')).regionFailures;
  expect(await check()).toEqual([]);
  noData.value = rounded;
  expect(await check()).toEqual(['sample region 0 No-data marker mismatch']);
  noData.value = marker;
  r.validMask = [false, false];
  expect(await check()).toEqual(['sample region 0 Validity mask mismatch']);
});

it('checks a geo time coordinate by kind and rejects wrong spacing and missing kind', async () => {
  const catalog = await loadCatalog();
  const c = catalog.cases.find((item) => item.id === 'geo/netcdf-4/noaa-oisst-1981');
  if (!c) throw Error('Missing climate case');
  const r: Region = {
    selection,
    sampleType: 'float32',
    values: [1, 2],
    axes: [{ id: 'time', length: 2, coordinateType: 'linear', origin: 66352, step: 1 }],
  };
  c.expected.comparison = { method: 'regions', regions: [r] };
  const coordinates = { kind: 'linear', origin: 66352, step: 1 };
  const dataset = {
    descriptor: {
      sampleType: 'float32',
      spatialDimensions: { x: { id: 'x' }, y: { id: 'y' } },
      primaryLevelId: 'base',
      axes: [{ id: 'time', length: 2, coordinates }],
      levels: [{ id: 'base', width: 5, height: 8 }],
    },
    createView: () => ({
      readPixelRegion: () =>
        blocks({
          ...block,
          data: Float32Array.of(1, 2),
          sampleType: 'float32',
          componentCount: 1,
          rowStrideElements: 2,
        }),
    }),
  };
  const doc = { datasets: [{ id: 'sst' }], openDataset: () => dataset };
  const check = async () => (await runRegions(c, doc, 'geo', 'test')).regionFailures;
  expect(await check()).toEqual([]);
  coordinates.step = 2;
  expect(await check()).toEqual([expect.stringContaining('time.step')]);
  coordinates.step = 1;
  coordinates.kind = 'index';
  expect(await check()).toEqual([expect.stringContaining('time.coordinateType')]);
});

it('checks native geo samples, affine coordinates and no-data mask separately', async () => {
  const tile = {
    ...block,
    data: Uint16Array.of(258, 772),
    sampleType: 'uint16',
    componentCount: 1,
    rowStrideElements: 2,
  };
  const pixels = await assembleRegion(region, blocks(tile), 1, true);
  expect(compareSamples(region, pixels)).toBeUndefined();
  const c = (await loadCatalog()).cases.find(
    (item) => item.domain === 'geo' && item.expected.comparison.method === 'regions',
  );
  if (!c) throw new Error('Missing geo case');
  const affine = [2, 0, 3, 0, -2, 5];
  const r: Region = {
    ...region,
    axes: [{ id: 'x', length: 5 }],
    pixelToWorld: affine,
    noData: 772,
    validMask: [true, false],
  };
  c.expected.comparison = { method: 'regions', regions: [r] };
  c.expected.operations = ['metadata', 'region-read'];
  r.pixelRegistration = 'pixel-is-point';
  const geometry = {
    pixelRegistration: 'pixel-is-point',
    pixelToWorld: affine.slice(),
    noData: { kind: 'scalar', value: 772 },
  };
  const dataset = {
    descriptor: {
      sampleType: 'uint16',
      spatialDimensions: { x: { id: 'lon' }, y: { id: 'lat' } },
      primaryLevelId: 'base',
      axes: [],
      levels: [{ id: 'base', width: 5, height: 8, geometry }],
    },
    createView: vi.fn(() => ({ readPixelRegion: () => blocks(tile) })),
  };
  const document = { datasets: [{ id: 'sample' }], openDataset: () => dataset };
  const result = await runRegions(c, document, 'geo', 'test');
  expect(verdictFor(c, result)).toBe('pass');
  expect(verdictFor(c, { ...result, metadata: {} })).toBe('fail');
  expect(dataset.createView).toHaveBeenCalledWith(
    expect.objectContaining({ spatialDimensions: ['lon', 'lat'] }),
  );
  geometry.pixelRegistration = 'pixel-is-area';
  geometry.pixelToWorld[1] = 2;
  r.validMask = [true, true];
  r.axes = [{ id: 'x', length: 6 }];
  const changed = await runRegions(c, document, 'geo', 'test');
  expect(changed.regionFailures).toEqual([
    expect.stringContaining('x.length'),
    expect.stringContaining('registration'),
    expect.stringContaining('transform'),
    expect.stringContaining('mask'),
  ]);
  expect(verdictFor(c, changed)).toBe('fail');
});

it('rejects missing, repeated, misaligned and out-of-bounds blocks and enforces the byte budget', async () => {
  await expect(assembleRegion(region, blocks(), 1, false)).rejects.toThrow('Incomplete');
  await expect(assembleRegion(region, blocks(block, block), 1, false)).rejects.toThrow(
    'Overlapping',
  );
  for (const bad of [
    { x: 2 },
    { stride: 5 },
    { stride: 2 },
    { data: new Uint8Array(1) },
    { format: { sampleType: 'int16', channels: 1 } },
  ]) {
    const release = vi.fn();
    await expect(
      assembleRegion(region, blocks({ ...block, ...bad, release }), 1, false),
    ).rejects.toThrow();
    expect(release).toHaveBeenCalledOnce();
  }
  await expect(
    assembleRegion({ ...region, selection: { ...selection, width: 2 ** 31 } }, blocks(), 1, false),
  ).rejects.toThrow('32 MiB');
});

it('requires explicit NaNs and absolute tolerance for floating point samples', () => {
  const data = new Uint8Array(8);
  const view = new DataView(data.buffer);
  view.setFloat32(0, Number.NaN);
  view.setFloat32(4, 2.25);
  const expected: Region = { selection, sampleType: 'float32', values: [null, 2], tolerance: 0.25 };
  expect(compareSamples(expected, data)).toBeUndefined();
  expect(compareSamples({ ...expected, tolerance: 0.24 }, data)).toContain('Sample 1');
  expect(compareSamples({ ...expected, values: [0, 2] }, data)).toContain('Sample 0');
  expect(compareSamples(expected, data.subarray(4))).toContain('count');
});

it('assembles an offset spectrum across chunks and requires both requested operations', async () => {
  const series: Region = { ...region, selection: { ...selection, displayAxes: ['energy'], y: 0 } };
  const release = vi.fn();
  const first = { start: 3, length: 1, format: block.format, data: Uint8Array.of(1, 2), release };
  const second = { ...first, start: 4, data: Uint8Array.of(3, 4) };
  const dataset = {
    descriptor: { sampleType: 'uint16', axes: [{ id: 'energy', length: 12 }], components: [{}] },
    readSeries: vi.fn(() => blocks(second, first)),
  };
  const document = { datasets: [{ id: 'eds' }], openDataset: () => dataset };
  const c = (await loadCatalog()).cases.find((item) => item.format.family === 'emsa');
  if (!c) throw new Error('Missing series fixture');
  c.expected.operations = ['metadata', 'full-decode', 'region-read'];
  c.expected.comparison = { method: 'regions', regions: [series] };
  const result = await runRegions(c, document, 'scientific', 'test');
  expect(dataset.readSeries).toHaveBeenCalledWith({
    axisId: 'energy',
    fixedIndices: [],
    start: 3,
    length: 2,
  });
  expect(release).toHaveBeenCalledTimes(2);
  expect(result.regionFailures).toEqual([]);
  expect(verdictFor(c, result)).toBe('fail');
  expect(
    verdictFor(c, { ...result, executedOperations: [...result.executedOperations, 'full-decode'] }),
  ).toBe('pass');
  for (const bad of [
    { start: 2 },
    { length: 3 },
    { data: Uint8Array.of(1) },
    { data: Uint8Array.of(1, 2, 3) },
  ]) {
    release.mockClear();
    await expect(assembleRegion(series, blocks({ ...first, ...bad }), 1, false)).rejects.toThrow();
    expect(release).toHaveBeenCalledOnce();
  }
  await expect(assembleRegion(series, blocks(first), 1, false)).rejects.toThrow('Incomplete');
  await expect(assembleRegion(series, blocks(first, first), 1, false)).rejects.toThrow(
    'Overlapping',
  );
  await expect(assembleRegion(series, blocks(first), 1, true)).rejects.toThrow('series extent');
});

it('requires explicit index coordinates when calibration is absent', async () => {
  const c = (await loadCatalog()).cases.find((item) => item.format.family === 'emsa');
  if (!c) throw new Error('Missing series fixture');
  c.expected.comparison = {
    method: 'regions',
    regions: [
      {
        ...region,
        selection: { ...selection, displayAxes: ['z'], y: 0 },
        axes: [{ id: 'z', length: 6, coordinateType: 'index' }],
      },
    ],
  };
  const read = async (type: string) =>
    runRegions(
      c,
      {
        datasets: [{ id: 'index' }],
        openDataset: () => ({
          descriptor: {
            sampleType: 'uint16',
            axes: [{ id: 'z', length: 6, coordinates: { type } }],
            components: [{}],
          },
          readSeries: () =>
            blocks({ start: 3, length: 2, format: block.format, data: Uint8Array.of(1, 2, 3, 4) }),
        }),
      },
      'scientific',
      'test',
    );
  expect((await read('index')).regionFailures).toEqual([]);
  expect((await read('linear')).regionFailures).toEqual([
    'index region 0 z.coordinateType expected index, received linear',
  ]);
});

it('compares large integers using the complete big-endian word', () => {
  const data = new Uint8Array(8);
  const view = new DataView(data.buffer);
  view.setBigUint64(0, 9007199254740993n);
  const wide: Region = {
    selection: { ...selection, width: 1 },
    sampleType: 'uint64',
    sha256: createHash('sha256').update(data).digest('hex'),
  };
  expect(compareSamples(wide, data)).toBeUndefined();
  view.setBigUint64(0, 9007199254740992n);
  expect(compareSamples(wide, data)).toContain('digest mismatch');
});

it('allows one validity bit per GRIB2 sample and rejects extra values or missing flags', async () => {
  const catalog = await loadCatalog();
  const c = catalog.cases.find(
    (item) => item.id === 'scientific/grib2/minimum-temperature-spatial',
  );
  if (!c || c.expected.comparison.method !== 'regions') throw Error('No forecast');
  const edge = c.expected.comparison.regions[1];
  if (!edge?.validMask || !('values' in edge)) throw Error('Missing forecast edge');
  const check = async () =>
    (await validateSemantics({ ...catalog, cases: [c], collections: [] }, process.cwd())).filter(
      (issue) => issue.message === 'invalid scalar mask',
    );
  expect(await check()).toHaveLength(0);
  edge.validMask.pop();
  expect(await check()).toHaveLength(1);
  edge.validMask.push(true);
  edge.values.push(...edge.values);
  expect(await check()).toHaveLength(1);
});

it('uses the selected Zarr overview and checks exact time, unit and CRS independently of the samples', async () => {
  const c = (await loadCatalog()).cases.find(
    (item) => item.id === 'geo/geozarr/sentinel-1-rtc-32upb',
  );
  if (!c) throw Error('Missing Zarr pyramid');
  const time = '1782407230000000001';
  const r: Region = {
    ...region,
    dataset: 'vv',
    pixelRegistration: 'pixel-is-area',
    pixelToWorld: [2, 0, 3, 0, -2, 4],
    selection: { ...selection, resolutionLevel: 1, fixedIndices: [{ axisId: 'time', index: 1 }] },
  };
  c.expected.comparison = { method: 'regions', regions: [r] };
  c.expected.metadata = {
    levelAssets: 'fine,coarse',
    timeCoordinates: time,
    unit: '1',
    crs: 'EPSG:32632',
  };
  const geometry = { pixelRegistration: r.pixelRegistration, pixelToWorld: r.pixelToWorld };
  const overview = { id: 'zoom-out', sourceResolutionLevel: 1, arrayPath: 'coarse/vv', geometry };
  const descriptor = {
    primaryLevelId: 'original',
    sampleType: 'uint16',
    spatialDimensions: { x: { id: 'x' }, y: { id: 'y' } },
    levels: [{ id: 'original', sourceResolutionLevel: 0, arrayPath: 'fine/vv' }, overview],
    axes: [{ id: 'time' }],
    bands: [{ unit: '1' }],
    spatialReference: { authority: 'EPSG', code: '32632' },
  };
  const tile = {
    ...block,
    data: Uint16Array.of(258, 772),
    sampleType: 'uint16',
    componentCount: 1,
    rowStrideElements: 2,
  };
  const dataset = {
    descriptor,
    createView: vi.fn(() => ({ readPixelRegion: () => blocks(tile) })),
    readAxisCoordinates: vi.fn(() => ({ axisId: 'time', start: 1, values: [time] })),
  };
  const doc = { datasets: [{ id: 'vv' }], openDataset: () => dataset };
  const check = async () => verdictFor(c, await runRegions(c, doc, 'geo', 'test'));
  expect(await check()).toBe('pass');
  expect(dataset.createView).toHaveBeenCalledWith(expect.objectContaining({ levelId: 'zoom-out' }));
  expect(dataset.readAxisCoordinates).toHaveBeenCalledWith({ axisId: 'time', start: 1, length: 1 });
  dataset.readAxisCoordinates.mockReturnValueOnce({
    axisId: 'time',
    start: 1,
    values: [String(Number(time))],
  });
  expect(await check()).toBe('fail');
  descriptor.bands = [{ unit: 'K' }];
  expect(await check()).toBe('fail');
  descriptor.bands = [{ unit: '1' }];
  descriptor.spatialReference.code = '32626';
  expect(await check()).toBe('fail');
  overview.sourceResolutionLevel = 2;
  await expect(check()).rejects.toThrow('Missing requested grid level');
});

it('restricts geospatial resolution indices to registered Zarr pyramid selections', async () => {
  const catalog = await loadCatalog();
  const radar = catalog.cases.find((item) => item.id === 'geo/geozarr/sentinel-1-rtc-32upb');
  const climate = catalog.cases.find((item) => item.id === 'geo/geozarr/arco-era5-temperature');
  if (
    radar?.expected.comparison.method !== 'regions' ||
    climate?.expected.comparison.method !== 'regions'
  )
    throw Error('Missing cloud regions');
  const r = radar.expected.comparison.regions[0];
  const t = climate.expected.comparison.regions[0];
  if (!r || !t) throw Error('Missing grid');
  const issues = async () =>
    (
      await validateSemantics(
        { ...catalog, cases: [radar, climate], collections: [] },
        process.cwd(),
      )
    ).map((issue) => issue.message);
  expect(await issues()).not.toContain('invalid cloud Zarr grid or level selection');
  r.selection.resolutionLevel = 3;
  expect(await issues()).toContain('invalid cloud Zarr grid or level selection');
  r.selection.resolutionLevel = 0;
  t.selection.resolutionLevel = 0;
  expect(await issues()).toContain('unsupported region operation for domain');
});

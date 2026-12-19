import { expect, it, vi } from 'vitest';
import { loadCatalog, selectCollection } from '../src/catalog/load.js';
import type { CorpusCase, PeakRatio, Region } from '../src/catalog/types.js';
import { runRegions } from '../src/purejsimage/regions.js';
import { checkUnavailableWindow, readPeakRatio } from '../src/purejsimage/spectral.js';
import { createSchemaValidators } from '../src/validation/schema.js';
import { validateSemantics } from '../src/validation/semantic.js';

it('keeps the offline measurements reproducible from the two documented sync commands', async () => {
  const catalog = await loadCatalog();
  const focus = selectCollection(catalog, 'verified-measurements');
  const offline = selectCollection(catalog, 'verified-measurements-smoke');
  const local = (c: CorpusCase) => c.assets.every((a) => a.storage !== 'external');
  expect(offline.map((c) => c.id)).toEqual(focus.filter(local).map((c) => c.id));
  const ids = new Set([...selectCollection(catalog, 'numeric-smoke'), ...offline].map((c) => c.id));
  const replay = selectCollection(catalog, 'oracle-replay').filter(local);
  expect(replay.filter((c) => !ids.has(c.id)).map((c) => c.id)).toEqual([]);
});

it('keeps the three ENVI encodings equivalent and shares only the BIP payload with the unitless control', async () => {
  const catalog = await loadCatalog();
  const cases = catalog.cases.filter((c) => c.id.startsWith('scientific/envi/signal-'));
  const cube = (suffix: string) => {
    const c = cases.find((c) => c.id === `scientific/envi/signal-${suffix}`);
    if (c?.expected.comparison.method !== 'regions') throw new Error('Missing signal');
    return {
      payload: c.assets.find((a) => a.role === 'payload')?.sha256,
      header: c.assets.find((a) => a.role === 'header')?.sha256,
      regions: c.expected.comparison.regions,
    };
  };
  const bip = cube('bip');
  const control = cube('unitless');
  expect(control.payload).toBe(bip.payload);
  expect(control.header).not.toBe(bip.header);
  expect(control.regions[1]?.unavailableWindow?.unit).toBe('nm');
  expect(control.regions[0]).toEqual(bip.regions[0]);
  expect(cube('bsq').regions).toEqual(bip.regions);
  expect(cube('bil').regions).toEqual(bip.regions);
  expect(bip.regions[1]?.validMask?.filter((v) => !v)).toHaveLength(7);
  expect(new Set([bip.payload, cube('bsq').payload, cube('bil').payload]).size).toBe(3);
});

it('keeps the native apple minimum and the masked detector ratio in the replay inputs', async () => {
  const focus = selectCollection(await loadCatalog(), 'verified-measurements');
  const regions = (name: string) => {
    const c = focus.find((entry) => entry.id === `scientific/envi/${name}`);
    if (c?.expected.comparison.method !== 'regions') throw new Error('Missing ENVI acquisition');
    const data = c.layout.entrypoint;
    expect(c.layout.requiredPaths).toEqual([data, `${data}.hdr`]);
    expect(c.assets.every((a) => a.storage === 'external')).toBe(true);
    return c.expected.comparison.regions;
  };
  const apple = regions('apple-skin-flesh').find((r) => r.unavailableWindow);
  const dark = regions('headwall-dark').find((r) => r.peakRatio);
  if (!apple || !dark || !('values' in apple) || !('values' in dark))
    throw new Error('Missing calibration examples');
  expect(apple.values[4]).toBe(-0.0005483059212565422);
  expect(apple.axes?.find((a) => a.id === 'channel')?.unit).toBeUndefined();
  expect(apple.unavailableWindow?.unit).toBe('nm');
  expect(dark.peakRatio?.backgroundB.indices.at(-1)).toBe(977);
  const start = (1446 - dark.selection.x) * 7;
  expect(dark.values.slice(start, start + 7)).toEqual([
    57,
    43 / 3,
    84,
    14,
    57 - 4 * (43 / 3),
    0,
    null,
  ]);
  expect(dark.validMask?.slice(start, start + 7)).toEqual([
    true,
    true,
    true,
    true,
    true,
    true,
    false,
  ]);
});

it('keeps the HSpy commands identical across layouts and counts storage fill as data', async () => {
  const catalog = await loadCatalog();
  const sample = catalog.cases.find((item) => item.id === 'scientific/hspy/signal');
  if (sample?.expected.comparison.method !== 'regions') throw new Error('Missing HSpy controls');
  const [compressed, plain, fill, last] = sample.expected.comparison.regions;
  expect(compressed).toEqual({ ...plain, dataset: 'compressed' });
  expect(plain?.dataset).toBe('contiguous');
  if (!fill || !last || !('values' in fill) || !('values' in last))
    throw new Error('Missing raw HSpy samples');
  expect(fill.values.slice(-3)).toEqual([-23, -23, -23]);
  expect(last.values.at(-1)).toBe(1193);
  expect(compressed?.validMask?.slice(-7)).toEqual(new Array(7).fill(true));
});

const selection = {
  displayAxes: ['x', 'y'],
  fixedIndices: [],
  x: 2,
  y: 3,
  width: 2,
  height: 1,
} satisfies Region['selection'];
const interval = (k: number) => ({ from: 11 + k, to: 11 + k, indices: [k], centers: [11 + k] });
const peakRatio: PeakRatio = {
  spectralAxis: 'energy',
  unit: 'keV',
  sampleUnit: 'counts',
  peakA: interval(0),
  backgroundA: interval(1),
  peakB: interval(2),
  backgroundB: interval(3),
};

function measurement() {
  const values = [8, 2, 6, 3, 6, 3, 2, 10, 6, 2, 2, 4, 0, null];
  const expected: Region = {
    selection,
    peakRatio,
    values,
    sampleType: 'float64',
    noData: null,
    validMask: values.map((v) => v !== null),
  };
  const release = vi.fn();
  const data = new Float64Array([8, 10, 2, 6, 6, 2, 3, 2, 6, 4, 3, 0, 2, Number.NaN]);
  const valid = Uint8Array.from(data, (v) => (Number.isFinite(v) ? 1 : 0));
  const plan = {
    selection: {
      ...selection,
      displayAxes: [...selection.displayAxes],
      resolutionLevel: 0,
      fixedIndices: new Array<{ axisId: string; index: number }>(),
    },
    sampleType: 'uint16',
    invalid: 'propagate-nodata-nonfinite-zero-divisor',
    spectralAxis: 'energy',
    unit: 'keV',
    sampleUnit: 'counts',
    inclusion: 'inclusive-centers',
    selectedIndices: [0, 1, 2, 3],
    centers: [11, 12, 13, 14],
    outputs: [
      ...['peakA', 'backgroundA', 'peakB', 'backgroundB'].map((name, i) => ({
        kind: 'window',
        name,
        unit: 'counts',
        from: 11 + i,
        to: 11 + i,
        indices: [i],
        reduction: i % 2 ? 'mean' : 'sum',
      })),
      ...['A', 'B'].map((letter) => ({
        kind: 'correction',
        name: `net${letter}`,
        peak: `peak${letter}`,
        background: `background${letter}`,
        unit: 'counts',
        peakChannels: 1,
      })),
      { kind: 'ratio', name: 'ratio', unit: '1', numerator: 'netA', denominator: 'netB' },
    ],
  };
  const scientific = {
    prepareSpectralWindows: vi.fn(() => ({
      plan,
      async *read() {
        yield {
          x: 2,
          y: 3,
          width: 2,
          height: 1,
          componentCount: 7,
          layout: 'planar',
          sampleType: 'float64',
          rowStrideElements: 2,
          planeStrideElements: 2,
          data,
          valid,
          release,
        };
      },
    })),
  };
  return { expected, scientific, plan, data, valid, release };
}

it('checks measured centers, units, planar products and masks independently and releases failed tiles', async () => {
  const c = (await loadCatalog()).cases.find(
    (item) => item.id === 'scientific/wdf/renishaw-renishaw-test-map-wdf',
  );
  if (!c) throw new Error('Missing map');
  const { expected, scientific, plan, data, valid, release } = measurement();
  c.expected.comparison = { method: 'regions', regions: [expected] };
  c.expected.resourceLimits.maxDecodedPixels = 14;
  c.expected.resourceLimits.maxFrames = 7;
  const doc = {
    datasets: [{ id: 'map' }],
    openDataset: () => ({ descriptor: { sampleType: 'uint16', axes: [] } }),
  };
  const run = () => runRegions(c, doc, 'scientific', 'test', scientific);
  expect(await run()).toMatchObject({
    regionFailures: [],
    outputBytes: 126,
    metadata: { decodedPixels: 14 },
  });
  expect(scientific.prepareSpectralWindows).toHaveBeenCalledWith(
    expect.anything(),
    expect.objectContaining({
      selection,
      spectralAxis: 'energy',
      unit: 'keV',
      windows: expect.arrayContaining([
        { name: 'peakB', from: 13, to: 13, reduction: 'sum' },
        { name: 'backgroundA', from: 12, to: 12, reduction: 'mean' },
      ]),
    }),
  );
  await expect(runRegions(c, doc, 'scientific', 'test', {})).rejects.toThrow(
    'UNSUPPORTED_OPERATION',
  );
  // Correct live values cannot excuse a plan that would replay different pixels.
  plan.selection.displayAxes.reverse();
  plan.selection.x++;
  plan.invalid = 'ignore';
  plan.sampleType = 'int16';
  expect((await run()).regionFailures).toEqual([
    expect.stringContaining('plane selection'),
    expect.stringContaining('sample type or invalid'),
  ]);
  plan.selection.displayAxes.reverse();
  plan.selection.x--;
  plan.invalid = 'propagate-nodata-nonfinite-zero-divisor';
  plan.sampleType = 'uint16';
  plan.centers[2] = 13.5;
  plan.unit = 'eV';
  data[13] = 0;
  expect((await run()).regionFailures).toEqual([
    expect.stringContaining('axis, unit'),
    expect.stringContaining('centers'),
    expect.stringContaining('Sample 13'),
  ]);
  valid[13] = 1;
  await expect(run()).rejects.toThrow('mask mismatch at (3,3), component 6');
  expect(release).toHaveBeenCalledTimes(4);
  c.expected.resourceLimits.maxDecodedPixels = 13;
  await expect(run()).rejects.toThrow('limit');
  c.expected.resourceLimits.maxDecodedPixels = 14;
  c.expected.resourceLimits.maxFrames = 6;
  await expect(run()).rejects.toThrow('limit');
});

it('checks fixed coordinates independently of singleton expansion and axis order', () => {
  const { scientific, plan } = measurement();
  const axes = [
    { id: 'z', length: 5 },
    { id: 'time', length: 1 },
  ];
  const source = { descriptor: { sampleType: 'uint16', axes } };
  const request = { ...selection, fixedIndices: [{ axisId: 'z', index: 3 }] };
  const issues: string[] = [];
  const check = () => readPeakRatio(scientific, source, request, peakRatio, issues);
  plan.selection.fixedIndices = [
    { axisId: 'time', index: 0 },
    { axisId: 'z', index: 3 },
  ];
  check();
  expect(issues).toEqual([]);
  plan.selection.fixedIndices[1] = { axisId: 'z', index: 2 };
  check();
  expect(issues).toEqual([expect.stringContaining('plane selection')]);
  plan.selection.fixedIndices = [...request.fixedIndices, ...request.fixedIndices];
  check();
  expect(issues).toHaveLength(2);
});

it('does not accept wrong units, a missing reader, an arbitrary exception or raw success as a calibration refusal', () => {
  const issues: string[] = [];
  const probe = (prepareSpectralWindows: unknown) =>
    checkUnavailableWindow(
      { prepareSpectralWindows },
      {},
      selection,
      { spectralAxis: 'channel', unit: 'nm', from: 400, to: 500 },
      issues,
    );
  const failure = (code: string, message: string) => () => {
    throw Object.assign(new Error(message), { code });
  };
  probe(failure('UNSUPPORTED_OPERATION', 'channel lacks numeric calibration'));
  expect(issues).toEqual([]);
  expect(() => probe(failure('INVALID_INPUT', 'channel calibration requires nm'))).toThrow(
    'requires',
  );
  expect(() => probe(failure('UNSUPPORTED_OPERATION', 'unrelated dataset'))).toThrow('unrelated');
  expect(() => probe(undefined)).toThrow('No named spectral window');
  probe(() => ({}));
  expect(issues).toEqual(['Accepted a physical window without calibration']);
});

it('requires sorted physical selections, a mask for each result and a strict schema', async () => {
  const catalog = await loadCatalog();
  const c = catalog.cases.find(
    (item) => item.id === 'scientific/wdf/renishaw-renishaw-test-map-wdf',
  );
  if (c?.expected.comparison.method !== 'regions') throw new Error('Missing WDF reference');
  const ratio = c.expected.comparison.regions.find((r) => r.peakRatio);
  if (!ratio?.peakRatio || !ratio.validMask || !('values' in ratio))
    throw new Error('Missing ratio');
  const check = async () =>
    (await validateSemantics({ ...catalog, cases: [c], collections: [] }, process.cwd())).filter(
      (i) => i.message.includes('peak ratio'),
    );
  expect(await check()).toHaveLength(0);
  ratio.validMask[0] = !ratio.validMask[0];
  expect(await check()).toHaveLength(1);
  ratio.validMask[0] = !ratio.validMask[0];
  ratio.peakRatio.peakA.indices.reverse();
  expect(await check()).toHaveLength(1);
  ratio.peakRatio.peakA.indices.reverse();
  ratio.peakRatio.backgroundB.centers[0] = Number.MAX_VALUE;
  expect(await check()).toHaveLength(1);
  const schemas = await createSchemaValidators();
  Object.assign(ratio.peakRatio, { scaling: 2 });
  expect(schemas.case(c)).toBe(false);
});

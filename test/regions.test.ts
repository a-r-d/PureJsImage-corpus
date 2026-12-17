import { createHash } from 'node:crypto';
import { it, expect, vi } from 'vitest';
import type { Region } from '../src/catalog/types.js';
import { loadCatalog } from '../src/catalog/load.js';
import { assembleRegion, compareSamples, runRegions } from '../src/purejsimage/regions.js';
import { verdictFor } from '../src/purejsimage/report.js';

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
  const geometry = { pixelToWorld: affine.slice(), noData: { kind: 'scalar', value: 772 } };
  const dataset = {
    descriptor: {
      sampleType: 'uint16',
      primaryLevelId: 'base',
      axes: [],
      levels: [{ id: 'base', width: 5, height: 8, geometry }],
    },
    createView: () => ({ readPixelRegion: () => blocks(tile) }),
  };
  const document = { datasets: [{ id: 'sample' }], openDataset: () => dataset };
  const result = await runRegions(c, document, 'geo', 'test');
  expect(verdictFor(c, result)).toBe('pass');
  expect(verdictFor(c, { ...result, metadata: {} })).toBe('fail');
  geometry.pixelToWorld[1] = 2;
  r.validMask = [true, true];
  r.axes = [{ id: 'x', length: 6 }];
  const changed = await runRegions(c, document, 'geo', 'test');
  expect(changed.regionFailures).toEqual([
    expect.stringContaining('x.length'),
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

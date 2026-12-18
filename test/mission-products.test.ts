import { expect, it } from 'vitest';
import type { Region } from '../src/catalog/types.js';
import { checkMissionWindow } from '../src/purejsimage/mission-products.js';

it('checks raw, physical, validity, order and shape independently', () => {
  const region: Region = {
    dataset: 'viirs-lst.values',
    axes: [
      { id: 'x', length: 70 },
      { id: 'y', length: 50 },
    ],
    sampleType: 'float32',
    selection: { x: 1, y: 3, width: 2, height: 1, displayAxes: ['x', 'y'], fixedIndices: [] },
    values: [null, 234.5],
    noData: null,
    validMask: [false, true],
  };
  const result = {
    product: 'viirs-lst',
    sourceHeight: 50,
    sourceWidth: 70,
    rawNoData: -32768,
    valid: new Uint8Array([0, 1]),
    raw: new Int16Array([-32768, 6900]),
    values: new Float32Array([NaN, 234.5]),
  };
  expect(checkMissionWindow(region, result)).toEqual([]);
  for (const change of [
    { product: 'goes-abi-c13' },
    { sourceWidth: 50 },
    { valid: new Uint8Array([1, 1]) },
    { values: new Float32Array([NaN, 234.6]) },
  ])
    expect(checkMissionWindow(region, { ...result, ...change })).not.toEqual([]);
  const packed: Region = {
    ...region,
    dataset: 'viirs-lst.raw',
    noData: -32768,
    sampleType: 'int16',
    values: [-32768, 6900],
  };
  expect(checkMissionWindow(packed, result)).toEqual([]);
  expect(checkMissionWindow(packed, { ...result, rawNoData: 0 })).not.toEqual([]);
  expect(
    checkMissionWindow(packed, { ...result, raw: new Int16Array([-32768, 6901]) }),
  ).not.toEqual([]);
});

import type { CorpusCase, Region } from '../catalog/types.js';
import { arrayValue, numberValue, record, stringValue } from './guards.js';
import { compareSamples } from './regions.js';
import type { PureJsImageWorkerSuccess } from './types.js';

type Fields = Record<string, unknown>;

export function checkMissionWindow(region: Region, result: Fields): string[] {
  const { width, height, displayAxes, fixedIndices } = region.selection;
  const n = width * height;
  const { raw, valid, values } = result;
  const issues: string[] = [];
  const storage = region.dataset === `${result.product}.raw`;
  if (
    (!storage && region.dataset !== `${result.product}.values`) ||
    region.sampleType !== (storage ? 'int16' : 'float32') ||
    displayAxes.join(',') !== 'x,y' ||
    fixedIndices.length ||
    region.selection.sourceBands ||
    region.axes?.length !== 2 ||
    region.axes[0]?.id !== 'x' ||
    region.axes[1]?.id !== 'y' ||
    result.sourceWidth !== region.axes[0].length ||
    result.sourceHeight !== region.axes[1].length
  )
    issues.push('Wrong mission product, axes or type');
  if (
    !(raw instanceof Int16Array) ||
    !(values instanceof Float32Array) ||
    !(valid instanceof Uint8Array) ||
    raw.length !== n ||
    valid.length !== n ||
    values.length !== n
  )
    throw new Error('Invalid mission window buffers');
  if (
    !region.validMask ||
    region.validMask.length !== n ||
    region.validMask.some((v, i) => Number(v) !== valid[i]) ||
    region.noData !== (storage ? result.rawNoData : null)
  )
    issues.push('Wrong mission validity or fill code');
  if (region.pixelToWorld) {
    const grid = record(result.grid, 'mission grid');
    const actual = arrayValue(grid.pixelToWorld, 'mission affine');
    if (
      actual.length !== 6 ||
      region.pixelRegistration !== grid.pixelRegistration ||
      region.pixelToWorld.some((v, i) => Math.abs(numberValue(actual[i], 'coordinate') - v) > 1e-8)
    )
      issues.push('Wrong mission registration');
  } else if (result.grid !== undefined) issues.push('Unexpected map grid');
  const data = new Uint8Array(n * (storage ? 2 : 4));
  const view = new DataView(data.buffer);
  for (let i = 0; i < n; i++) {
    if (storage) view.setInt16(2 * i, raw[i] ?? NaN);
    else view.setFloat32(4 * i, values[i] ?? NaN);
  }
  const mismatch = compareSamples(region, data);
  if (mismatch) issues.push(mismatch);
  return issues;
}

export async function runMissionWindows(
  c: CorpusCase,
  implementation: string,
  read: (path: string, region: Region['selection']) => Promise<unknown>,
): Promise<PureJsImageWorkerSuccess> {
  const { comparison, resourceLimits } = c.expected;
  if (
    comparison.method !== 'regions' ||
    !comparison.regions.length ||
    comparison.regions.length > resourceLimits.maxFrames
  )
    throw new Error('Invalid mission region count');
  const metadata: Fields = {};
  const failures: string[] = [];
  let outputBytes = 0,
    decodedPixels = 0;
  for (const [i, region] of comparison.regions.entries()) {
    const { selection } = region;
    decodedPixels += selection.width * selection.height;
    if (decodedPixels > resourceLimits.maxDecodedPixels)
      throw new Error('Mission pixel limit exceeded');
    const modis = c.format.family === 'geotiff';
    const asset = modis
      ? c.assets.find((a) => a.path.endsWith(`_${region.dataset?.split('.')[0]}.tif`))
      : c.assets[0];
    if (!asset) throw new Error('Missing mission asset');
    const result = record(await read(asset.path, selection), 'mission measurement');
    const key = stringValue(result.product, 'product');
    for (const field of ['scale', 'offset', 'unit']) {
      const id = `${key}.${field}`;
      if (id in metadata && metadata[id] !== result[field])
        failures.push(`${id} changed between windows`);
      metadata[id] = result[field];
    }
    for (const issue of checkMissionWindow(region, result)) failures.push(`Region ${i} ${issue}`);
    outputBytes += selection.width * selection.height * 7;
  }
  return {
    kind: 'success',
    adapter: 'geo',
    operation: 'metadata+region-read',
    executedOperations: ['metadata', 'region-read'],
    implementation,
    regionFailures: failures,
    metadata: { ...metadata, regions: comparison.regions.length, decodedPixels },
    outputBytes,
  };
}

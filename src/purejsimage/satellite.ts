import { createHash } from 'node:crypto';
import type { SatelliteAnalysis } from '../catalog/types.js';
import { arrayValue, callable, record } from './guards.js';

// Stable across host byte order, signed zero and NaN payloads.
function canonicalSamples(data: Float32Array | Uint8Array) {
  if (data instanceof Uint8Array) return data;
  const bytes = new Uint8Array(data.byteLength);
  const view = new DataView(bytes.buffer);
  for (let i = 0; i < data.length; i++) {
    const v = data[i] ?? NaN;
    if (Number.isNaN(v)) view.setUint32(4 * i, 0x7fc00000, true);
    else view.setFloat32(4 * i, v === 0 ? 0 : v, true);
  }
  return bytes;
}

export async function compareSatelliteAnalysis(
  expected: SatelliteAnalysis,
  document: Record<string, unknown>,
  geo: Record<string, unknown>,
  frameBudget: number,
  pixelBudget: number,
) {
  const analyze = callable(geo.analyzeSatelliteRegion, 'analyzeSatelliteRegion');
  const render = callable(geo.renderSatelliteLayer, 'renderSatelliteLayer');
  const failures: string[] = [];
  const hash = createHash('sha256');
  const samples = createHash('sha256');
  let frames = 0,
    pixels = 0,
    scalars = 0,
    bytes = 0;
  for (const [i, w] of expected.windows.entries()) {
    const { region, maskClouds } = w;
    const size = region.width * region.height;
    frames += w.layers.length;
    pixels += size * w.layers.length;
    if (!Number.isSafeInteger(pixels) || frames > frameBudget || pixels > pixelBudget)
      throw new Error('Satellite analysis exceeds case limits');
    const products = w.layers.map((l) => l.product);
    const result = record(
      await analyze(document, { region: { ...region }, maskClouds, products }),
      'satellite region',
    );
    const area = record(result.region, 'satellite crop');
    const crs = record(result.spatialReference, 'satellite CRS');
    const transform = arrayValue(result.pixelToWorld, 'crop affine');
    if (
      Object.entries(region).some(([key, value]) => area[key] !== value) ||
      crs.authority !== 'EPSG' ||
      crs.code !== w.epsg ||
      result.pixelRegistration !== w.pixelRegistration ||
      transform.length !== 6 ||
      w.pixelToWorld.some((v, j) => v !== transform[j])
    )
      failures.push(`Satellite window ${i} registration mismatch`);
    const layers = arrayValue(result.layers, 'satellite layers');
    if (layers.length !== w.layers.length) throw new Error('Satellite layer count mismatch');
    for (const [j, reference] of w.layers.entries()) {
      const layer = record(layers[j], 'satellite layer');
      const data = layer.data;
      const rgb = reference.unit === 'reflectance';
      if (
        !(data instanceof Float32Array || data instanceof Uint8Array) ||
        (reference.product === 'cloud-mask') !== data instanceof Uint8Array ||
        layer.product !== reference.product ||
        layer.unit !== reference.unit ||
        data.length !== size * (rgb ? 3 : 1)
      )
        throw new Error(`Invalid ${reference.product} layer layout or units`);
      samples.update(canonicalSamples(data));
      const index = reference.values?.findIndex((v, k) =>
        v === null ? !Number.isNaN(data[k]) : v !== data[k],
      );
      if (reference.values && index !== undefined && index >= 0)
        failures.push(
          `Satellite window ${i} ${reference.product} sample ${index} expected ${reference.values[index] ?? 'NaN'}, received ${data[index]}`,
        );
      const rgba = render(layer);
      if (!(rgba instanceof Uint8ClampedArray) || rgba.length !== size * 4)
        throw new Error('Expected one RGBA8 pixel per satellite sample location');
      hash.update(rgba);
      scalars += data.length;
      bytes += data.byteLength + rgba.byteLength;
    }
  }
  const satelliteRgbaSha256 = hash.digest('hex');
  const satelliteSamplesSha256 = samples.digest('hex');
  if (satelliteSamplesSha256 !== expected.samplesSha256)
    failures.push(`Satellite measurement digest mismatch, observed ${satelliteSamplesSha256}`);
  if (satelliteRgbaSha256 !== expected.rgbaSha256)
    failures.push(`Satellite display digest mismatch, observed ${satelliteRgbaSha256}`);
  return {
    failures,
    pixels,
    bytes,
    metadata: {
      satelliteWindows: expected.windows.length,
      satelliteLayers: frames,
      satelliteScalars: scalars,
      satelliteRgbaSha256,
      satelliteSamplesSha256,
    },
  };
}

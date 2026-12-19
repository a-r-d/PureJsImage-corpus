import { createHash } from 'node:crypto';
import type { CorpusCase, Region, SampleType } from '../catalog/types.js';
import type { PureJsImageWorkerSuccess } from './types.js';
import { record, callable, numberValue, arrayValue, stringValue } from './guards.js';
import { compareSatelliteAnalysis } from './satellite.js';
import { checkUnavailableWindow, readPeakRatio } from './spectral.js';

type Fields = Record<string, unknown>;
const sampleBytes: Record<SampleType, number> = {
  int8: 1,
  uint8: 1,
  int16: 2,
  uint16: 2,
  int32: 4,
  uint32: 4,
  float32: 4,
  float64: 8,
  int64: 8,
  uint64: 8,
};

function valueAt(data: DataView, type: SampleType, offset: number): number {
  switch (type) {
    case 'uint8':
      return data.getUint8(offset);
    case 'int8':
      return data.getInt8(offset);
    case 'uint16':
      return data.getUint16(offset);
    case 'int16':
      return data.getInt16(offset);
    case 'uint32':
      return data.getUint32(offset);
    case 'int32':
      return data.getInt32(offset);
    case 'float32':
      return data.getFloat32(offset);
    case 'float64':
      return data.getFloat64(offset);
    default: {
      const value = Number(type === 'int64' ? data.getBigInt64(offset) : data.getBigUint64(offset));
      if (!Number.isSafeInteger(value)) throw new Error('Use a region digest for wide integers');
      return value;
    }
  }
}

function nonnegative(value: unknown, label: string): number {
  const n = numberValue(value, label);
  if (!Number.isSafeInteger(n) || n < 0) throw new Error(`Invalid ${label}`);
  return n;
}

// Scientific blocks expose big-endian bytes. Numeric and geo tiles use native typed arrays.
export async function assembleRegion(
  region: Region,
  blocks: unknown,
  channels: number,
  native: boolean,
  expectedMask?: readonly boolean[],
): Promise<Uint8Array> {
  const { x, y, width, height, displayAxes } = region.selection;
  const series = displayAxes.length === 1;
  if (series && (native || height !== 1 || y !== 0)) throw new Error('Invalid series extent');
  const bytes = sampleBytes[region.sampleType];
  const stride = channels * bytes;
  const size = width * height * stride;
  if (!Number.isSafeInteger(size) || size < 1 || size > 32 * 1024 * 1024)
    throw new Error('Region exceeds 32 MiB or is empty');
  const pixels = new Uint8Array(size);
  const seen = new Uint8Array(width * height);
  if (
    !blocks ||
    typeof blocks !== 'object' ||
    !(Symbol.asyncIterator in blocks) ||
    typeof blocks[Symbol.asyncIterator] !== 'function'
  )
    throw new Error('Expected raster blocks');
  for await (const item of blocks as AsyncIterable<unknown>) {
    const block = record(item, 'block');
    try {
      const format = native ? block : record(block.format, 'format');
      if (
        format.sampleType !== region.sampleType ||
        (native ? block.componentCount : format.channels) !== channels
      )
        throw new Error('Block sample type or component count changed');
      const left = nonnegative(series ? block.start : block.x, 'x') - x,
        top = series ? 0 : nonnegative(block.y, 'y') - y;
      const w = nonnegative(series ? block.length : block.width, 'width'),
        h = series ? 1 : nonnegative(block.height, 'height');
      if (!w || !h || left < 0 || top < 0 || left + w > width || top + h > height)
        throw new Error('Block outside requested region');
      const planar = native ? block.layout === 'planar' : format.planar === true;
      const row = series
        ? w * (planar ? bytes : stride)
        : native
          ? nonnegative(block.rowStrideElements, 'row stride') * bytes
          : nonnegative(block.stride, 'stride');
      const plane = native
        ? nonnegative(block.planeStrideElements ?? (h * row) / bytes, 'plane stride') * bytes
        : nonnegative(block.planeStride ?? h * row, 'plane stride');
      if (!ArrayBuffer.isView(block.data)) throw new Error('Missing block data');
      const data = new Uint8Array(block.data.buffer, block.data.byteOffset, block.data.byteLength);
      if (series && data.byteLength !== w * stride) throw new Error('Series is not tightly packed');
      const span = w * (planar ? bytes : stride);
      if (
        row % bytes ||
        plane % bytes ||
        row < span ||
        (planar && channels > 1 && plane < (h - 1) * row + span) ||
        (planar ? (channels - 1) * plane : 0) + (h - 1) * row + span > data.length
      )
        throw new Error('Invalid block strides or truncated data');
      if (
        expectedMask &&
        (!native ||
          !planar ||
          channels !== 7 ||
          !(block.data instanceof Float64Array) ||
          !(block.valid instanceof Uint8Array) ||
          typeof block.release !== 'function')
      )
        throw new Error('Expected planar float64 peak ratio with validity and release');
      const swap = native && new Uint8Array(new Uint16Array([1]).buffer)[0] === 1;
      for (let j = 0; j < h; j++) {
        const base = (top + j) * width + left;
        if (seen.subarray(base, base + w).includes(1)) throw new Error('Overlapping region blocks');
        seen.fill(1, base, base + w);
        if (!swap && (!planar || channels === 1)) {
          pixels.set(data.subarray(j * row, j * row + w * stride), base * stride);
          continue;
        }
        for (let i = 0; i < w; i++)
          for (let c = 0; c < channels; c++) {
            const source = j * row + (planar ? c * plane + i * bytes : i * stride + c * bytes);
            const dest = (base + i) * stride + c * bytes;
            if (
              expectedMask &&
              block.valid instanceof Uint8Array &&
              block.valid[source / bytes] !== Number(expectedMask[dest / bytes])
            )
              throw new Error(
                `Peak ratio mask mismatch at (${left + x + i},${top + y + j}), component ${c}`,
              );
            for (let b = 0; b < bytes; b++)
              pixels[dest + b] = data[source + (swap ? bytes - 1 - b : b)] ?? 0;
          }
      }
    } finally {
      if (typeof block.release === 'function') block.release();
    }
  }
  if (seen.includes(0)) throw new Error('Incomplete region');
  return pixels;
}

export function compareSamples(region: Region, pixels: Uint8Array): string | undefined {
  if ('sha256' in region) {
    const actual = createHash('sha256').update(pixels).digest('hex');
    if (actual !== region.sha256) return `Region digest mismatch, observed ${actual}`;
    return;
  }
  const data = new DataView(pixels.buffer, pixels.byteOffset, pixels.byteLength);
  const bytes = sampleBytes[region.sampleType];
  if (region.values.length * bytes !== pixels.length) return 'Unexpected sample count';
  for (const [index, want] of region.values.entries()) {
    const actual = valueAt(data, region.sampleType, index * bytes);
    if (want === null ? Number.isNaN(actual) : Math.abs(want - actual) <= (region.tolerance ?? 0))
      continue;
    return (
      'Sample ' +
      index +
      ' expected ' +
      (want ?? 'NaN') +
      ' ± ' +
      (region.tolerance ?? 0) +
      ', received ' +
      actual
    );
  }
}

function compareAxes(region: Region, axes: Fields[], failures: string[], geo = false) {
  for (const expected of region.axes ?? []) {
    const axis = axes.find((a) => a.id === expected.id);
    if (!axis) {
      failures.push(`Missing axis ${expected.id}`);
      continue;
    }
    const coordinates = axis.coordinates ? record(axis.coordinates, 'coordinates') : {};
    const coordinateType = geo ? coordinates.kind : coordinates.type;
    if (expected.coordinateType !== undefined && coordinateType !== expected.coordinateType) {
      failures.push(
        `${expected.id}.coordinateType expected ${expected.coordinateType}, received ${String(coordinateType)}`,
      );
    }
    if (expected.lookup) {
      const actual = coordinates.values;
      if (
        !Array.isArray(actual) ||
        actual.length !== expected.lookup.length ||
        expected.lookup.some((v, i) => v !== actual[i])
      )
        failures.push(`${expected.id} coordinate lookup mismatch`);
    }
    for (const key of ['length', 'unit', 'origin', 'step'] as const) {
      const want = expected[key];
      const value = key === 'step' || key === 'origin' ? coordinates[key] : axis[key];
      if (want === undefined || want === value) continue;
      if (
        typeof want === 'number' &&
        typeof value === 'number' &&
        key !== 'length' &&
        Math.abs(want - value) <= Math.abs(want) * 1e-9
      )
        continue;
      failures.push(`${expected.id}.${key} expected ${want}, received ${String(value)}`);
    }
  }
}

function checkMask(region: Region, pixels: Uint8Array, sentinel: unknown, failures: string[]) {
  if (!region.validMask) return;
  if (pixels.byteLength !== region.validMask.length * sampleBytes[region.sampleType])
    throw new Error('Scalar mask requires one sample per pixel');
  const value = sentinel === 'NaN' ? Number.NaN : sentinel;
  if (
    typeof value !== 'number' ||
    (region.noData === null ? !Number.isNaN(value) : region.noData !== value)
  )
    failures.push('No-data marker mismatch');
  else {
    const samples = new DataView(pixels.buffer, pixels.byteOffset, pixels.byteLength);
    // Compare metadata exactly above. Float32 cells can only hold the rounded marker.
    const stored = region.sampleType === 'float32' ? Math.fround(value) : value;
    if (
      region.validMask.some((valid, index) => {
        const v = valueAt(samples, region.sampleType, index * sampleBytes[region.sampleType]);
        return valid === (v === stored || (Number.isNaN(v) && Number.isNaN(stored)));
      })
    )
      failures.push('Validity mask mismatch');
  }
}

async function readGeo(dataset: Fields, descriptor: Fields, region: Region, failures: string[]) {
  const level = arrayValue(descriptor.levels, 'levels')
    .map((v) => record(v, 'level'))
    .find((l) =>
      region.selection.resolutionLevel === undefined
        ? l.id === descriptor.primaryLevelId
        : l.sourceResolutionLevel === region.selection.resolutionLevel,
    );
  if (!level) throw new Error('Missing requested grid level');
  const axes = arrayValue(descriptor.axes, 'axes').map((v) => record(v, 'axis'));
  compareAxes(
    region,
    [{ id: 'x', length: level.width }, { id: 'y', length: level.height }, ...axes],
    failures,
    true,
  );
  if (region.pixelToWorld) {
    const geometry = record(level.geometry, 'geometry');
    if (region.pixelRegistration && region.pixelRegistration !== geometry.pixelRegistration)
      failures.push('Pixel registration mismatch');
    const actual = geometry.pixelToWorld;
    if (
      !Array.isArray(actual) ||
      region.pixelToWorld.some(
        (v, i) =>
          typeof actual[i] !== 'number' ||
          !(Math.abs(actual[i] - v) <= 1e-10 * Math.max(1, Math.abs(v))),
      )
    )
      failures.push(`Pixel-to-world transform mismatch, observed ${JSON.stringify(actual)}`);
  }
  const { x, y, width, height, fixedIndices, sourceBands = [0] } = region.selection;
  // The catalog uses canonical X/Y roles. CF datasets may name them lon/lat.
  const spatial = record(descriptor.spatialDimensions, 'geo spatial dimensions');
  const displayAxes = ['x', 'y'].map((role) =>
    stringValue(record(spatial[role], 'geo dimension').id, 'dimension id'),
  );
  const view = record(
    await callable(dataset.createView, 'createView').call(dataset, {
      spatialDimensions: displayAxes,
      nonSpatial: fixedIndices.map((a) => ({ kind: 'index', ...a })),
      sourceBands,
      levelId: level.id,
    }),
    'view',
  );
  const pixels = await assembleRegion(
    region,
    await callable(view.readPixelRegion, 'readPixelRegion').call(view, {
      region: { x, y, width, height },
    }),
    sourceBands.length,
    true,
  );
  if (region.validMask) {
    const marker = record(record(level.geometry, 'geometry').noData, 'no data');
    const sentinel =
      marker.kind === 'components'
        ? arrayValue(marker.values, 'no-data values')[sourceBands[0] ?? 0]
        : marker.value;
    checkMask(region, pixels, sentinel, failures);
  }
  return pixels;
}

// Keep acquisition metadata separate from display pixels. The report
// compares these observations against the independently measured fields.
export function satelliteMetadata(
  id: string,
  document: Fields,
  descriptor: Fields,
  burst: boolean,
): Fields {
  const product = record(document.metadata, 'satellite product');
  const { calibrationApplied } = product;
  if (burst) {
    const info = record(descriptor.metadata, 'IW annotation');
    const timing = record(info.burstLayout, 'burst layout');
    const bounds = arrayValue(timing.bursts, 'bursts').map((value) => {
      const b = record(value, 'burst');
      return [b.azimuthTime, b.startLine, b.firstValidSample, b.lastValidSample];
    });
    if (
      descriptor.spatialReference !== undefined ||
      descriptor.noDataValue !== undefined ||
      product.debursted !== false
    )
      throw new Error('Expected unstitched, unregistered IW samples');
    return {
      calibrationApplied,
      swath: info.swath,
      linesPerBurst: timing.linesPerBurst,
      burstCount: bounds.length,
      azimuthTimeInterval: info.azimuthTimeInterval,
      azimuthPixelSpacing: info.azimuthPixelSpacing,
      componentOrder: arrayValue(descriptor.components, 'components')
        .map((c) => record(c, 'component').id)
        .join(','),
      burstLayoutSha256: createHash('sha256').update(JSON.stringify(bounds)).digest('hex'),
    };
  }
  const spatial = record(descriptor.spatialReference, 'satellite CRS');
  const bands = arrayValue(descriptor.bands, 'satellite bands');
  if (spatial.authority !== 'EPSG' || bands.length !== 1)
    throw new Error('Expected one registered optical band');
  const band = record(bands[0], 'band');
  const grid = record(descriptor.grid, 'satellite grid');
  const marker = record(grid.noData, 'satellite no-data');
  if (
    marker.kind === 'none'
      ? band.noData !== undefined
      : marker.kind !== 'scalar' || marker.value !== band.noData
  )
    throw new Error('Inconsistent satellite no-data marker');
  if (
    band.categorical === true &&
    (band.scale !== undefined || band.offset !== undefined || band.unit !== undefined)
  )
    throw new Error('Unexpected calibration on categorical satellite band');
  const classes =
    band.categories === undefined
      ? undefined
      : arrayValue(band.categories, 'classes').map((value) => {
          const item = record(value, 'class');
          return [item.value, item.label];
        });
  return {
    calibrationApplied,
    productId: product.productId,
    [`${id}.epsg`]: spatial.code,
    [`${id}.noData`]: marker.kind,
    [`${id}.color`]: band.colorInterpretation,
    [`${id}.categorical`]: band.categorical,
    ...(band.scale === undefined
      ? {}
      : { [`${id}.scale`]: band.scale, [`${id}.offset`]: band.offset }),
    ...(band.unit === undefined ? {} : { [`${id}.unit`]: band.unit }),
    ...(classes ? { [`${id}.classes`]: JSON.stringify(classes) } : {}),
  };
}

/** Check the array dimension order independently of XY crop assembly. */
export function ngffStackMetadata(descriptor: Fields) {
  const axes = arrayValue(descriptor.axes, 'NGFF axes').map((v) => record(v, 'NGFF axis'));
  const channel = axes.find((a) => a.kind === 'channel');
  const entries = arrayValue(channel?.entries, 'NGFF channel entries').map((e) =>
    record(e, 'NGFF channel'),
  );
  if (entries.length !== channel?.length) throw new Error('Missing NGFF channel entries');
  const labels = entries.map((e) => stringValue(e.name, 'NGFF label'));
  const colors = entries.map((e) => {
    const n = numberValue(e.color, 'NGFF RGB');
    if (!Number.isInteger(n) || n < 0 || n > 0xffffff) throw new Error('Invalid NGFF RGB');
    return n.toString(16).toUpperCase().padStart(6, '0');
  });
  return {
    ngffVersion: stringValue(
      record(descriptor.metadata, 'NGFF metadata').omeNgffVersion,
      'NGFF version',
    ),
    ngffAxes: axes.map((a) => stringValue(a.id, 'NGFF dimension')).join(','),
    ngffChannels: labels.join(','),
    ngffColors: colors.join(','),
  };
}

export async function runRegions(
  c: CorpusCase,
  document: Fields,
  adapter: 'scientific' | 'geo',
  implementation: string,
  scientific?: Fields,
  readers?: Fields,
  geo?: Fields,
): Promise<PureJsImageWorkerSuccess> {
  const comparison = c.expected.comparison;
  if (comparison.method !== 'regions') throw new Error('Expected regions');
  const summaries = arrayValue(document.datasets, 'datasets');
  const observations: Fields = {};
  const measured = new Set<string>();
  const burst = c.coverage.features.includes('satellite.iw-bursts');
  const optical = c.coverage.features.includes('satellite.reflectance');
  const failures: string[] = [];
  let outputBytes = 0,
    decodedPixels = 0,
    frames = 0;
  for (const [index, region] of comparison.regions.entries()) {
    const products = region.peakRatio ? 7 : 1;
    frames += products;
    decodedPixels += region.selection.width * region.selection.height * products;
    if (
      decodedPixels > c.expected.resourceLimits.maxDecodedPixels ||
      frames > c.expected.resourceLimits.maxFrames
    )
      throw new Error('Region limit exceeded');
    const id = region.dataset ?? stringValue(record(summaries[0], 'dataset').id, 'dataset id');
    const selected = region.timeWindow
      ? record(
          callable(readers?.selectEvt3Window, 'selectEvt3Window')(document, region.timeWindow),
          'event window',
        )
      : document;
    const source = await callable(selected.openDataset, 'openDataset').call(selected, id);
    if (
      c.format.family === 'ome-zarr' &&
      c.expected.metadata.ngffAxes !== undefined &&
      !measured.has(id)
    ) {
      Object.assign(
        observations,
        ngffStackMetadata(record(record(source, 'dataset').descriptor, 'NGFF descriptor')),
      );
      measured.add(id);
    }
    if (
      c.format.family === 'bcf' &&
      c.expected.metadata.bcfSpatialCounts !== undefined &&
      id === 'map/0' &&
      !measured.has(id)
    ) {
      const raw = record(record(source, 'dataset').descriptor, 'descriptor');
      const bcf = record(record(raw.metadata, 'metadata').bcf, 'BCF totals');
      if (bcf.spectrum !== 'SpectrumData0') failures.push('Unexpected BCF detector spectrum');
      observations.bcfSpatialCounts = nonnegative(bcf.spatialCounts, 'spatial counts');
      observations.bcfSummedCounts = nonnegative(bcf.summedCounts, 'stored counts');
      measured.add(id);
    }
    const dataset = record(
      region.reduction
        ? callable(scientific?.reduceSpectralRange, 'reduceSpectralRange')(source, region.reduction)
        : source,
      'dataset',
    );
    const descriptor = record(dataset.descriptor, 'descriptor');
    if (
      (c.coverage.features.includes('geo.zarr-pyramid') ||
        c.coverage.features.includes('geo.zarr-cf')) &&
      !measured.has(id)
    ) {
      const fields: Fields = {
        unit: record(arrayValue(descriptor.bands, 'bands')[0], 'band').unit,
      };
      const reference = record(descriptor.spatialReference, 'spatial reference');
      if (c.coverage.features.includes('geo.zarr-pyramid')) {
        fields.crs = `${String(reference.authority)}:${String(reference.code)}`;
        fields.levelAssets = arrayValue(descriptor.levels, 'levels')
          .map((value) => {
            const path = stringValue(record(value, 'level').arrayPath, 'array path');
            const [group, variable] = path.split('/');
            if (variable !== id) throw new Error('Wrong Zarr variable');
            return group;
          })
          .join(',');
      } else if (reference.code !== undefined) failures.push('Unexpected assigned CRS on CF grid');
      const times = new Set<number>();
      for (const r of comparison.regions) {
        if (r.dataset !== id) continue;
        for (const fixed of r.selection.fixedIndices)
          if (fixed.axisId === 'time') times.add(fixed.index);
      }
      if (times.size) {
        const coordinates = [];
        for (const start of times) {
          const axis = record(
            await callable(dataset.readAxisCoordinates, 'readAxisCoordinates').call(dataset, {
              axisId: 'time',
              start,
              length: 1,
            }),
            'time coordinates',
          );
          const values = arrayValue(axis.values, 'time values');
          if (
            axis.axisId !== 'time' ||
            axis.start !== start ||
            values.length !== 1 ||
            !(typeof values[0] === 'string' || Number.isSafeInteger(values[0]))
          )
            throw new Error('Invalid or imprecise time coordinate');
          coordinates.push(String(values[0]));
        }
        fields.timeCoordinates = coordinates.join(',');
      }
      for (const [key, value] of Object.entries(fields)) {
        if (key in observations && observations[key] !== value)
          failures.push(`Inconsistent Zarr ${key}`);
        observations[key] = value;
      }
      measured.add(id);
    }
    if ((burst || optical) && !measured.has(id)) {
      Object.assign(observations, satelliteMetadata(id, document, descriptor, burst));
      measured.add(id);
    }
    if (
      c.format.family === 'grib2' &&
      c.expected.metadata.orderOfSpatialDifferencing !== undefined &&
      !measured.has(id)
    ) {
      const grib = record(record(descriptor.metadata, 'GRIB2 metadata').grib2, 'forecast');
      const interval = record(grib.interval, 'GRIB2 interval');
      const component = record(arrayValue(descriptor.components, 'field components')[0], 'field');
      for (const key of [
        'orderOfSpatialDifferencing',
        'numberOfMissing',
        'validTime',
        'referenceTime',
        'dataRepresentationTemplateNumber',
        'productDefinitionTemplateNumber',
      ])
        observations[key] = grib[key];
      for (const key of ['statisticalProcess', 'duration', 'durationUnit'])
        observations[key] = interval[key];
      observations.unit = component.unit;
      measured.add(id);
    }
    const issues: string[] = [];
    if (c.coverage.features.includes('compression.ccitt-2dh')) {
      if (descriptor.spatialReference !== undefined || descriptor.noDataValue !== undefined)
        issues.push('Expected unregistered C1 pixels with both codes valid');
      const info = record(descriptor.metadata, 'C1 metadata');
      if (
        info.compression !== 'C1' ||
        info.coding !== '2DH' ||
        info.bitsPerSample !== 1 ||
        info.mode !== 'B'
      )
        issues.push('Expected one-bit NITF C1 2DH in block mode');
    }
    if (c.coverage.features.includes('geo.rpc-only')) {
      if (c.coverage.features.includes('geo.rpc-gml')) {
        const reference = record(descriptor.spatialReference, 'GML container');
        const profile = record(
          record(reference.metadata, 'TIFF metadata')['purejsimage:geotiff'],
          'GeoTIFF',
        );
        const items = arrayValue(profile.gdalMetadata, 'GDAL metadata');
        if (
          record(reference.crs, 'CRS').kind !== 'unknown' ||
          reference.pixelInterpretation !== 'unspecified' ||
          reference.pixelToModel !== undefined ||
          reference.modelToPixel !== undefined ||
          reference.bounds !== undefined ||
          !items.some((item) => record(item, 'metadata item').name === 'gml.root-instance')
        )
          issues.push('Expected unregistered RPC pixels with embedded GML');
      } else if (descriptor.spatialReference !== undefined)
        issues.push('RPC-only TIFF has a spatial reference');
      if (descriptor.noDataValue !== undefined)
        issues.push('Expected all-valid TIFF pixels without a missing value');
    }
    if (c.coverage.features.includes('geo.unverified-registration')) {
      if (descriptor.spatialReference !== undefined)
        issues.push('Unverified array has a spatial reference');
      const axes = arrayValue(descriptor.axes, 'axes').map((a) => record(a, 'axis'));
      if (
        axes.length !== 2 ||
        axes[0]?.id !== 'y' ||
        axes[1]?.id !== 'x' ||
        axes.some((a) => a.kind !== 'index' || a.calibration !== undefined || a.unit !== undefined)
      )
        issues.push('Expected uncalibrated Zarr index axes in y, x order');
    }
    if (!region.peakRatio && descriptor.sampleType !== region.sampleType) {
      failures.push(
        id +
          ' sample type expected ' +
          region.sampleType +
          ', received ' +
          String(descriptor.sampleType),
      );
      continue;
    }
    let data: Uint8Array;
    if (region.peakRatio) {
      if (adapter !== 'scientific' || !region.validMask)
        throw new Error('Expected scientific peak mask');
      compareAxes(
        region,
        arrayValue(descriptor.axes, 'axes').map((a) => record(a, 'axis')),
        issues,
      );
      const tiles = readPeakRatio(scientific, dataset, region.selection, region.peakRatio, issues);
      data = await assembleRegion(region, tiles, products, true, region.validMask);
      outputBytes += region.validMask.length;
    } else if (adapter === 'geo') data = await readGeo(dataset, descriptor, region, issues);
    else {
      compareAxes(
        region,
        arrayValue(descriptor.axes, 'axes').map((a) => record(a, 'axis')),
        issues,
      );
      const { displayAxes, fixedIndices, x, width, resolutionLevel } = region.selection;
      const series = displayAxes.length === 1;
      if (series && typeof dataset.readSeries !== 'function')
        throw new Error('UNSUPPORTED_OPERATION: No series reader');
      const blocks = series
        ? await callable(dataset.readSeries, 'readSeries').call(dataset, {
            axisId: displayAxes[0],
            fixedIndices,
            start: x,
            length: width,
            ...(resolutionLevel === undefined ? {} : { resolutionLevel }),
          })
        : await callable(dataset.readPlane, 'readPlane').call(dataset, region.selection);
      data = await assembleRegion(
        region,
        blocks,
        arrayValue(descriptor.components, 'components').length,
        false,
      );
    }
    if (region.unavailableWindow)
      checkUnavailableWindow(
        scientific,
        dataset,
        region.selection,
        region.unavailableWindow,
        issues,
      );
    if (adapter === 'scientific' && region.validMask && !region.peakRatio)
      checkMask(region, data, descriptor.noDataValue, issues);
    outputBytes += data.byteLength;
    const mismatch = compareSamples(region, data);
    if (mismatch) issues.push(mismatch);
    for (const issue of issues) failures.push(`${id} region ${index} ${issue}`);
  }
  const executedOperations: PureJsImageWorkerSuccess['executedOperations'] = [
    'metadata',
    'region-read',
  ];
  if (comparison.satellite) {
    if (!geo || adapter !== 'geo') throw new Error('Satellite comparison requires the geo API');
    const limits = c.expected.resourceLimits;
    const analysis = await compareSatelliteAnalysis(
      comparison.satellite,
      document,
      geo,
      limits.maxFrames - frames,
      limits.maxDecodedPixels - decodedPixels,
    );
    failures.push(...analysis.failures);
    Object.assign(observations, analysis.metadata);
    decodedPixels += analysis.pixels;
    outputBytes += analysis.bytes;
    executedOperations.push('satellite-analysis');
  }
  return {
    kind: 'success',
    adapter,
    implementation,
    operation: executedOperations.join('+'),
    executedOperations,
    outputBytes,
    regionFailures: failures,
    metadata: {
      ...observations,
      datasetCount: summaries.length,
      decodedPixels,
      regions: comparison.regions.length,
    },
  };
}

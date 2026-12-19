import { createHash } from 'node:crypto';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import type { CorpusCase, Domain } from '../catalog/types.js';
import { arrayValue, callable, numberValue, record, stringValue } from './guards.js';
import { runMissionWindows } from './mission-products.js';
import { runRegions } from './regions.js';
import { openOffsetControl } from './stac.js';
import type {
  PureJsImageAdapter,
  PureJsImageWorkerRequest,
  PureJsImageWorkerResult,
} from './types.js';

type UnknownRecord = Record<string, unknown>;

interface ReaderDescriptor extends UnknownRecord {
  id: string;
  version: string;
}

interface Reader {
  descriptor: ReaderDescriptor;
  probe(context: unknown): Promise<{ confidence: number; reason?: string }>;
  open(context: unknown): Promise<unknown>;
}

function isDomain(value: unknown): value is Domain {
  return value === 'ordinary' || value === 'scientific' || value === 'geo' || value === 'negative';
}

function isCorpusCase(value: unknown): value is CorpusCase {
  if (value === null || typeof value !== 'object') return false;
  const candidate = value as UnknownRecord;
  if (candidate.format === null || typeof candidate.format !== 'object') return false;
  if (candidate.layout === null || typeof candidate.layout !== 'object') return false;
  if (candidate.expected === null || typeof candidate.expected !== 'object') return false;
  const format = candidate.format as UnknownRecord;
  const layout = candidate.layout as UnknownRecord;
  const expected = candidate.expected as UnknownRecord;
  if (expected.resourceLimits === null || typeof expected.resourceLimits !== 'object') return false;
  const limits = expected.resourceLimits as UnknownRecord;
  return (
    candidate.schemaVersion === 1 &&
    typeof candidate.id === 'string' &&
    isDomain(candidate.domain) &&
    typeof format.family === 'string' &&
    typeof layout.entrypoint === 'string' &&
    typeof expected.classification === 'string' &&
    typeof expected.outcome === 'string' &&
    typeof limits.timeoutMs === 'number' &&
    typeof limits.maxInputBytes === 'number' &&
    typeof limits.maxDecodedPixels === 'number' &&
    typeof limits.maxFrames === 'number'
  );
}

function parseWorkerRequest(value: unknown): PureJsImageWorkerRequest {
  const request = record(value, 'worker request');
  if (typeof request.libraryPath !== 'string' || request.libraryPath.length === 0) {
    throw new Error('worker libraryPath is missing');
  }
  if (
    typeof request.materializedDirectory !== 'string' ||
    request.materializedDirectory.length === 0
  ) {
    throw new Error('worker materializedDirectory is missing');
  }
  if (!isCorpusCase(request.corpusCase)) throw new Error('worker corpusCase is invalid');
  return {
    libraryPath: request.libraryPath,
    materializedDirectory: request.materializedDirectory,
    corpusCase: request.corpusCase,
  };
}

function moduleUrl(libraryPath: string, relativePath: string): string {
  return pathToFileURL(join(libraryPath, 'dist', ...relativePath.split('/'))).href;
}

function adapterFor(request: PureJsImageWorkerRequest): PureJsImageAdapter {
  if (request.corpusCase.domain === 'ordinary') return 'codec';
  if (request.corpusCase.domain === 'scientific') return 'scientific';
  if (request.corpusCase.domain === 'geo') return 'geo';
  if (['geozarr', 'image-world-file', 'srtm-hgt'].includes(request.corpusCase.format.family)) {
    return 'geo';
  }
  if (request.corpusCase.format.family === 'meta-image') return 'scientific';
  return 'codec';
}

function entrypoint(request: PureJsImageWorkerRequest): string {
  return join(request.materializedDirectory, ...request.corpusCase.layout.entrypoint.split('/'));
}

function errorResult(
  adapter: PureJsImageAdapter,
  operation: string,
  error: unknown,
  request: PureJsImageWorkerRequest,
): PureJsImageWorkerResult {
  const value = error instanceof Error ? error : new Error(String(error));
  const explicitCode = record(value, 'error').code;
  const prefixedCode = /^([A-Z][A-Z_]+):/u.exec(value.message)?.[1];
  const code = typeof explicitCode === 'string' ? explicitCode : prefixedCode;
  const message = [request.materializedDirectory, request.libraryPath, process.cwd()].reduce(
    (current, localPath) => current.replaceAll(localPath, '[local-path]'),
    value.message,
  );
  return {
    kind: 'error',
    adapter,
    operation,
    error: {
      name: value.name,
      ...(typeof code === 'string' ? { code } : {}),
      message,
    },
  };
}

function jsonSafe(value: unknown, depth = 0): unknown {
  if (depth > 6) return '[depth-limit]';
  if (value === null || typeof value === 'boolean') return value;
  if (typeof value === 'string') {
    if (value.startsWith('/')) return `[local-path]/${value.split('/').at(-1) ?? 'resource'}`;
    return value;
  }
  if (typeof value === 'number') return Number.isFinite(value) ? value : String(value);
  if (typeof value === 'bigint') return value.toString();
  if (Array.isArray(value)) return value.slice(0, 128).map((item) => jsonSafe(item, depth + 1));
  if (value !== null && typeof value === 'object') {
    const output: UnknownRecord = {};
    for (const [key, item] of Object.entries(value).slice(0, 128)) {
      output[key] = jsonSafe(item, depth + 1);
    }
    return output;
  }
  return String(value);
}

function bytesOf(value: unknown, label: string): Uint8Array {
  if (!ArrayBuffer.isView(value)) throw new Error(`${label} is not a typed array`);
  return new Uint8Array(value.buffer, value.byteOffset, value.byteLength);
}

async function canonicalRgbaFrame(
  decoderValue: unknown,
  normalizePixelBlocksValue: unknown,
): Promise<{ bytes: Uint8Array; width: number; height: number }> {
  const decoder = record(decoderValue, 'image decoder');
  const width = numberValue(decoder.width, 'decoder width');
  const height = numberValue(decoder.height, 'decoder height');
  if (!Number.isSafeInteger(width) || !Number.isSafeInteger(height) || width < 1 || height < 1) {
    throw new Error('Decoder dimensions are invalid');
  }
  const pixelCount = width * height;
  if (!Number.isSafeInteger(pixelCount)) throw new Error('Decoder dimensions overflow');
  const decoded = callable(decoder.decode, 'image decoder decode').call(decoder);
  if (decoded === null || typeof decoded !== 'object' || !(Symbol.asyncIterator in decoded)) {
    throw new Error('Image decoder did not return an async iterable');
  }
  const normalized = callable(normalizePixelBlocksValue, 'normalizePixelBlocks')(
    decoded,
    stringValue(decoder.pixelFormat, 'decoder pixel format'),
  );
  if (
    normalized === null ||
    typeof normalized !== 'object' ||
    !(Symbol.asyncIterator in normalized)
  ) {
    throw new Error('Pixel normalization did not return an async iterable');
  }
  const output = new Uint8Array(pixelCount * 4);
  const coverage = new Uint8Array(pixelCount);
  for await (const blockValue of normalized as AsyncIterable<unknown>) {
    const block = record(blockValue, 'normalized pixel block');
    const x = numberValue(block.x, 'pixel block x');
    const y = numberValue(block.y, 'pixel block y');
    const blockWidth = numberValue(block.width, 'pixel block width');
    const blockHeight = numberValue(block.height, 'pixel block height');
    const stride = numberValue(block.stride, 'pixel block stride');
    const format = stringValue(block.format, 'pixel block format');
    const channels = format === 'gray8' ? 1 : format === 'rgb8' ? 3 : format === 'rgba8' ? 4 : 0;
    const data = bytesOf(block.data, 'pixel block data');
    if (
      channels === 0 ||
      ![x, y, blockWidth, blockHeight, stride].every(Number.isSafeInteger) ||
      x < 0 ||
      y < 0 ||
      blockWidth < 1 ||
      blockHeight < 1 ||
      x + blockWidth > width ||
      y + blockHeight > height ||
      stride < blockWidth * channels ||
      data.byteLength < stride * (blockHeight - 1) + blockWidth * channels
    ) {
      if (typeof block.release === 'function') block.release();
      throw new Error('Normalized pixel block is invalid');
    }
    for (let localY = 0; localY < blockHeight; localY += 1) {
      for (let localX = 0; localX < blockWidth; localX += 1) {
        const pixel = (y + localY) * width + x + localX;
        if (coverage[pixel] !== 0) {
          if (typeof block.release === 'function') block.release();
          throw new Error('Normalized pixel blocks overlap');
        }
        coverage[pixel] = 1;
        const source = localY * stride + localX * channels;
        const target = pixel * 4;
        const gray = data[source] ?? 0;
        output[target] = gray;
        output[target + 1] = channels === 1 ? gray : (data[source + 1] ?? 0);
        output[target + 2] = channels === 1 ? gray : (data[source + 2] ?? 0);
        output[target + 3] = channels === 4 ? (data[source + 3] ?? 0) : 255;
      }
    }
    if (typeof block.release === 'function') block.release();
  }
  if (coverage.some((value) => value !== 1)) throw new Error('Normalized pixel blocks have gaps');
  return { bytes: output, width, height };
}

async function runCodec(request: PureJsImageWorkerRequest): Promise<PureJsImageWorkerResult> {
  const adapter = 'codec';
  let operation = 'load-library';
  try {
    const [coreValue, codecsValue, heicValue, pixelValue] = await Promise.all([
      import(moduleUrl(request.libraryPath, 'index.js')),
      import(moduleUrl(request.libraryPath, 'codec-entries/all.js')),
      import(moduleUrl(request.libraryPath, 'codec-entries/experimental/heic.js')),
      import(moduleUrl(request.libraryPath, 'pixel.js')),
    ]);
    const core = record(coreValue, 'PureJsImage core module');
    const codecs = record(codecsValue, 'PureJsImage codecs module');
    const heic = record(heicValue, 'PureJsImage HEIC module');
    const pixel = record(pixelValue, 'PureJsImage pixel module');
    const allCodecs = arrayValue(codecs.allCodecs, 'allCodecs');
    const experimentalHeifCodec = record(heic.experimentalHeifCodec, 'experimentalHeifCodec');
    if (typeof core.CodecRegistry !== 'function') throw new Error('CodecRegistry is unavailable');
    if (typeof core.FileSource !== 'function') throw new Error('FileSource is unavailable');
    const registry = record(
      Reflect.construct(core.CodecRegistry, [[...allCodecs, experimentalHeifCodec]]),
      'codec registry',
    );
    const fileSource = core.FileSource as unknown as Record<string, unknown>;
    const limits = request.corpusCase.expected.resourceLimits;
    const resolvedLimits = {
      ...record(core.defaultImageLimits, 'default image limits'),
      maxWidth: Math.max(1, limits.maxDecodedPixels),
      maxHeight: Math.max(1, limits.maxDecodedPixels),
      maxInputBytes: Math.max(1, limits.maxInputBytes),
      maxPixels: Math.max(1, limits.maxDecodedPixels),
      maxFrames: Math.max(1, limits.maxFrames),
      maxDecodedBytes: Math.max(1, limits.maxDecodedPixels * 16),
    };
    operation = 'open';
    const source = record(
      await callable(fileSource.open, 'FileSource.open').call(core.FileSource, entrypoint(request)),
      'file source',
    );
    if (numberValue(source.size, 'input size') > resolvedLimits.maxInputBytes) {
      throw new Error(
        `LIMIT_EXCEEDED: Input is ${source.size as number} bytes; maxInputBytes is ${resolvedLimits.maxInputBytes}`,
      );
    }
    const codec = record(
      await callable(registry.detect, 'codec registry detect').call(registry, source),
      'image codec',
    );
    operation = 'metadata';
    const metadata = await callable(codec.metadata, 'codec metadata').call(
      codec,
      source,
      resolvedLimits,
      { tolerantDecoding: false },
    );
    const safeMetadata = record(jsonSafe(metadata), 'codec metadata');
    const frames =
      typeof safeMetadata.frames === 'number' && Number.isInteger(safeMetadata.frames)
        ? safeMetadata.frames
        : 1;
    if (frames < 1 || frames > limits.maxFrames) {
      throw new Error(`LIMIT_EXCEEDED: Image has ${frames} frames; maximum is ${limits.maxFrames}`);
    }
    operation = 'full-decode-all-frames-to-canonical-rgba8';
    const hash = createHash('sha256');
    hash.update('rgba8-decoder-v1\0');
    let outputBytes = 0;
    for (let frame = 0; frame < frames; frame += 1) {
      if (typeof codec.createDecoder !== 'function') {
        throw new Error(`UNSUPPORTED_OPERATION: ${String(codec.format)} decoder is unavailable`);
      }
      const decoder = await callable(codec.createDecoder, 'codec createDecoder').call(
        codec,
        source,
        resolvedLimits,
        { tolerantDecoding: false, frame },
      );
      const canonical = await canonicalRgbaFrame(decoder, pixel.normalizePixelBlocks);
      outputBytes += canonical.bytes.byteLength;
      const frameHeader = Buffer.allocUnsafe(12);
      frameHeader.writeUInt32BE(frame, 0);
      frameHeader.writeUInt32BE(canonical.width, 4);
      frameHeader.writeUInt32BE(canonical.height, 8);
      hash.update(frameHeader);
      hash.update(canonical.bytes);
    }
    return {
      kind: 'success',
      adapter,
      operation,
      executedOperations: [
        'metadata',
        'full-decode',
        ...(frames > 1 ? ['all-frames' as const] : []),
      ],
      implementation: `${stringValue(codec.format, 'codec format')}@registry`,
      outputBytes,
      outputSha256: hash.digest('hex'),
      canonical: 'rgba8-decoder-v1',
      metadata: { ...safeMetadata, decodedFrames: frames },
    };
  } catch (error: unknown) {
    return errorResult(adapter, operation, error, request);
  }
}

function readersFromModule(value: unknown): Reader[] {
  const readers: Reader[] = [];
  for (const candidate of Object.values(record(value, 'reader module'))) {
    if (candidate === null || typeof candidate !== 'object') continue;
    const item = candidate as UnknownRecord;
    if (typeof item.probe !== 'function' || typeof item.open !== 'function') continue;
    const descriptor = record(item.descriptor, 'reader descriptor');
    readers.push({
      descriptor: {
        ...descriptor,
        id: stringValue(descriptor.id, 'reader id'),
        version: stringValue(descriptor.version, 'reader version'),
      },
      probe: item.probe as Reader['probe'],
      open: item.open as Reader['open'],
    });
  }
  return readers.sort((left, right) => left.descriptor.id.localeCompare(right.descriptor.id));
}

function cartesianIndices(
  axes: Array<{ id: string; length: number }>,
  maxFrames: number,
): Array<Array<{ axisId: string; index: number }>> {
  if (maxFrames < 1) throw new Error('LIMIT_EXCEEDED: Full decode exceeds maxFrames');
  let selections: Array<Array<{ axisId: string; index: number }>> = [[]];
  for (const axis of axes) {
    if (selections.length * axis.length > maxFrames) {
      throw new Error(`LIMIT_EXCEEDED: Full decode exceeds maxFrames ${maxFrames}`);
    }
    selections = selections.flatMap((selection) =>
      Array.from({ length: axis.length }, (_, index) => [...selection, { axisId: axis.id, index }]),
    );
  }
  return selections;
}

export function planeRequests(
  descriptorValue: unknown,
  maxFrames: number,
  maxDecodedPixels: number,
): UnknownRecord[] | undefined {
  const descriptor = record(descriptorValue, 'scientific dataset descriptor');
  const axes = arrayValue(descriptor.axes, 'scientific axes').map((value) => {
    const axis = record(value, 'scientific axis');
    return {
      id: stringValue(axis.id, 'scientific axis id'),
      length: numberValue(axis.length, 'scientific axis length'),
      kind: typeof axis.kind === 'string' ? axis.kind : 'other',
    };
  });
  if (axes.length < 2) return undefined;
  const capabilities = record(descriptor.capabilities, 'scientific capabilities');
  const planeReads = record(capabilities.planeReads, 'scientific plane capability');
  if (planeReads.kind === 'none') return undefined;
  let displayAxes: readonly [string, string] | undefined;
  if (planeReads.kind === 'ordered-axis-pairs') {
    // Preserve the reader's preferred plane when it fits. For spectrum
    // images, a supported energy by X section can cover the same samples
    // with many fewer frames than one XY plane per energy bin.
    for (const pair of arrayValue(planeReads.pairs, 'scientific axis pairs')) {
      if (!Array.isArray(pair) || pair.length !== 2)
        throw new Error('Invalid scientific axis pair');
      const x = stringValue(pair[0], 'horizontal scientific axis');
      const y = stringValue(pair[1], 'vertical scientific axis');
      if (x === y || !axes.some((a) => a.id === x) || !axes.some((a) => a.id === y))
        throw new Error('Invalid scientific axis pair');
      displayAxes = [x, y];
      const frames = axes.reduce((n, a) => (a.id === x || a.id === y ? n : n * a.length), 1);
      if (frames <= maxFrames) break;
    }
  }
  if (displayAxes === undefined) {
    const spatial = axes.filter((axis) => axis.kind === 'space');
    const selected = spatial.length >= 2 ? spatial : axes;
    const horizontal = selected[0];
    const vertical = selected[1];
    if (!horizontal || !vertical) return undefined;
    displayAxes = [horizontal.id, vertical.id];
  }
  const horizontal = axes.find((axis) => axis.id === displayAxes[0]);
  const vertical = axes.find((axis) => axis.id === displayAxes[1]);
  if (!horizontal || !vertical) return undefined;
  const width = horizontal.length;
  const height = vertical.length;
  const fixedSelections = cartesianIndices(
    axes.filter((axis) => !displayAxes.includes(axis.id)),
    maxFrames,
  );
  if (width * height * fixedSelections.length > maxDecodedPixels) {
    throw new Error(`LIMIT_EXCEEDED: Full decode exceeds maxDecodedPixels ${maxDecodedPixels}`);
  }
  return fixedSelections.map((fixedIndices) => ({
    displayAxes,
    fixedIndices,
    x: 0,
    y: 0,
    width,
    height,
  }));
}

async function decodeScientificDataset(
  datasetValue: unknown,
  maxFrames: number,
  maxDecodedPixels: number,
): Promise<{
  bytes: number;
  sha256?: string;
  operation: string;
  frames: number;
  pixels: number;
}> {
  const dataset = record(datasetValue, 'scientific dataset');
  const descriptor = record(dataset.descriptor, 'descriptor');
  const axes = arrayValue(descriptor.axes, 'axes');
  const capabilities = record(descriptor.capabilities, 'capabilities');
  if (
    axes.length === 1 &&
    capabilities.seriesReads &&
    ['axes', 'any-axis'].includes(
      stringValue(record(capabilities.seriesReads, 'series reads').kind, 'series capability'),
    )
  ) {
    const axis = record(axes[0], 'series axis');
    const length = numberValue(axis.length, 'series length');
    if (maxFrames < 1 || length > maxDecodedPixels)
      throw new Error('LIMIT_EXCEEDED: Series exceeds case limits');
    const blocks = await callable(dataset.readSeries, 'readSeries').call(dataset, {
      axisId: axis.id,
      fixedIndices: [],
      start: 0,
      length,
    });
    if (!blocks || typeof blocks !== 'object' || !(Symbol.asyncIterator in blocks))
      throw new Error('Expected series blocks');
    const hash = createHash('sha256');
    let bytes = 0,
      start = 0;
    for await (const value of blocks as AsyncIterable<unknown>) {
      const block = record(value, 'series block');
      try {
        if (block.start !== start) throw new Error('Noncontiguous series');
        const data = bytesOf(block.data, 'series data');
        start += numberValue(block.length, 'series block length');
        bytes += data.length;
        hash.update(data);
      } finally {
        if (typeof block.release === 'function') block.release();
      }
    }
    if (start !== length || bytes === 0) throw new Error('Missing series samples');
    return { bytes, sha256: hash.digest('hex'), frames: 1, pixels: length, operation: 'series' };
  }
  const requests = planeRequests(dataset.descriptor, maxFrames, maxDecodedPixels);
  if (requests === undefined) {
    return { bytes: 0, operation: 'metadata-only', frames: 0, pixels: 0 };
  }
  const hash = createHash('sha256');
  let bytes = 0;
  let pixels = 0;
  for (const request of requests) {
    const iterable = await callable(dataset.readPlane, 'scientific readPlane').call(
      dataset,
      request,
    );
    if (iterable === null || typeof iterable !== 'object' || !(Symbol.asyncIterator in iterable)) {
      throw new Error('scientific readPlane did not return an async iterable');
    }
    pixels +=
      numberValue(request.width, 'scientific plane width') *
      numberValue(request.height, 'scientific plane height');
    for await (const blockValue of iterable as AsyncIterable<unknown>) {
      const block = record(blockValue, 'scientific raster block');
      const data = bytesOf(block.data, 'scientific raster block data');
      bytes += data.byteLength;
      hash.update(data);
      if (typeof block.release === 'function') block.release();
    }
  }
  return {
    bytes,
    sha256: hash.digest('hex'),
    operation: 'metadata+full-decode',
    frames: requests.length,
    pixels,
  };
}

async function runScientific(request: PureJsImageWorkerRequest): Promise<PureJsImageWorkerResult> {
  const adapter = 'scientific';
  let operation = 'load-library';
  try {
    const [scientificValue, nodeValue, readersValue] = await Promise.all([
      import(moduleUrl(request.libraryPath, 'scientific/index.js')),
      import(moduleUrl(request.libraryPath, 'scientific/node.js')),
      import(moduleUrl(request.libraryPath, 'scientific/readers/all.js')),
    ]);
    const scientific = record(scientificValue, 'scientific module');
    const node = record(nodeValue, 'scientific Node module');
    const module = record(readersValue, 'reader module');
    const comparison = request.corpusCase.expected.comparison;
    const processing =
      comparison.method !== 'regions'
        ? undefined
        : request.corpusCase.format.family === 'astro-zarr'
          ? { arrayPath: comparison.regions[0]?.dataset }
          : comparison.processing;
    let candidates: Reader[];
    if (processing) {
      const factories = new Map([
        ['astro-zarr', 'createAstroZarrReader'],
        ['afni', 'createAfniReader'],
        ['par-rec', 'createParRecReader'],
        ['pds3', 'createPds3Reader'],
        ['isis3', 'createIsis3Reader'],
        ['imzml', 'createImzmlReader'],
        ['dicom', 'createDicomSeriesReader'],
        ['eiger', 'createEigerReader'],
        ['ptu', 'createPtuReader'],
        ['sdt', 'createSdtReader'],
      ]);
      const factory = factories.get(request.corpusCase.format.family);
      if (!factory || typeof module[factory] !== 'function')
        throw new Error('UNSUPPORTED_OPERATION: Missing configured reader');
      const options =
        'series' in processing
          ? {
              fileNames: request.corpusCase.assets
                .map((a) => a.path)
                .filter((path) => path !== request.corpusCase.layout.entrypoint),
            }
          : processing;
      candidates = readersFromModule({ reader: callable(module[factory], factory)(options) });
    } else candidates = readersFromModule(module);
    const requested = request.corpusCase.coverage.features
      .find((f) => f.startsWith('purejsimage.reader.'))
      ?.slice('purejsimage.reader.'.length);
    const readerId =
      requested && request.corpusCase.domain === 'scientific'
        ? `purejsimage/${requested}`
        : undefined;
    const readers = readerId
      ? candidates.filter((reader) => reader.descriptor.id === readerId)
      : candidates;
    if (!readers.length) throw new Error(`UNSUPPORTED_FORMAT: No registered reader ${readerId}`);
    const library = record(
      callable(scientific.createScientificLibrary, 'createScientificLibrary')({ readers }),
      'scientific library',
    );
    operation = 'open';
    // Probes may ask for a fixed prefix longer than a short file. Actual input
    // sizes were verified before opening and are still bounded by the catalog.
    const maxInputBytes = Math.max(
      16 * 1024,
      request.corpusCase.expected.resourceLimits.maxInputBytes,
    );
    const context = await callable(node.createScientificPathContext, 'createScientificPathContext')(
      entrypoint(request),
      {
        id: request.corpusCase.id,
        ...(readerId ? { readerId } : {}),
        probeLimits: {
          maxReadBytes: maxInputBytes,
          maxTotalBytes: Math.min(
            Number.MAX_SAFE_INTEGER,
            maxInputBytes * Math.max(1, readers.length),
          ),
          maxTotalReads: 512,
          maxReaders: Math.max(1, readers.length),
          maxCompanionResolutions: Math.max(32, request.corpusCase.assets.length * 4),
        },
      },
    );
    const document = record(
      await callable(library.open, 'scientific library open').call(library, context),
      'scientific document',
    );
    const reader = record(document.reader, 'scientific document reader');
    const implementation = `${stringValue(reader.id, 'scientific reader id')}@${stringValue(reader.version, 'scientific reader version')}`;
    return await readDocument(request, document, adapter, implementation, scientific, module);
  } catch (error: unknown) {
    return errorResult(adapter, operation, error, request);
  }
}

export function negativeGeoReaderId(c: CorpusCase): string | undefined {
  if (c.domain !== 'negative') return undefined;
  const prefix = 'purejsimage.reader.';
  const tag = c.coverage.features.find((f) => f.startsWith(prefix))?.slice(prefix.length);
  if (!tag) return undefined;
  // The catalog names this profile after the image and its companion file.
  return `purejsimage/geo/${tag === 'image-world-file' ? 'world-file' : tag}`;
}

export async function selectGeoReader(
  readers: Reader[],
  context: unknown,
  readerId?: string,
): Promise<Reader> {
  // A named rejection tests that reader's own probe. Never substitute an
  // exception from a different format or treat zero confidence as recognition.
  if (readerId) {
    const reader = readers.find((r) => r.descriptor.id === readerId);
    if (!reader || !((await reader.probe(context)).confidence > 0))
      throw new Error(`UNSUPPORTED_FORMAT: No match for ${readerId}`);
    return reader;
  }
  const results: Array<{ reader: Reader; confidence: number }> = [];
  for (const reader of readers) {
    try {
      const result = await reader.probe(context);
      if (result.confidence > 0) results.push({ reader, confidence: result.confidence });
    } catch {
      // A strict probe may reject bytes belonging to another reader. Only a positive probe matches.
    }
  }
  const top = Math.max(0, ...results.map((item) => item.confidence));
  const matches = results.filter((item) => item.confidence === top);
  if (matches.length === 0)
    throw new Error('UNSUPPORTED_FORMAT: No geo reader matched the resource');
  if (matches.length > 1) {
    throw new Error(
      `UNSUPPORTED_FORMAT: Geo reader detection is ambiguous: ${matches.map((item) => item.reader.descriptor.id).join(', ')}`,
    );
  }
  const match = matches[0];
  if (!match) throw new Error('UNSUPPORTED_FORMAT: No geo reader matched the resource');
  return match.reader;
}

async function decodeGeoDataset(
  datasetValue: unknown,
  maxFrames: number,
  maxDecodedPixels: number,
): Promise<{ bytes: number; sha256: string; frames: number; pixels: number }> {
  const dataset = record(datasetValue, 'geo dataset');
  const descriptor = record(dataset.descriptor, 'geo dataset descriptor');
  const spatial = record(descriptor.spatialDimensions, 'geo spatial dimensions');
  const x = record(spatial.x, 'geo x dimension');
  const y = record(spatial.y, 'geo y dimension');
  const axes = arrayValue(descriptor.axes, 'geo axes');
  const levels = arrayValue(descriptor.levels, 'geo levels');
  const primaryLevelId = stringValue(descriptor.primaryLevelId, 'geo primary level id');
  const level = levels
    .map((value) => record(value, 'geo level'))
    .find((value) => value.id === primaryLevelId);
  if (!level) throw new Error(`Geo primary level is missing: ${primaryLevelId}`);
  const bands = arrayValue(descriptor.bands, 'geo bands');
  const width = numberValue(level.width, 'geo level width');
  const height = numberValue(level.height, 'geo level height');
  const normalizedAxes = axes.map((value) => {
    const axis = record(value, 'geo axis');
    return {
      id: stringValue(axis.id, 'geo axis id'),
      length: numberValue(axis.length, 'geo axis length'),
    };
  });
  const selections = cartesianIndices(normalizedAxes, maxFrames);
  if (width * height * selections.length > maxDecodedPixels) {
    throw new Error(`LIMIT_EXCEEDED: Full decode exceeds maxDecodedPixels ${maxDecodedPixels}`);
  }
  const spatialDimensions = [stringValue(x.id, 'geo x id'), stringValue(y.id, 'geo y id')];
  const sourceBands = bands.map((_, index) => index);
  const hash = createHash('sha256');
  let bytes = 0;
  for (const selection of selections) {
    const view = record(
      callable(dataset.createView, 'geo createView').call(dataset, {
        spatialDimensions,
        nonSpatial: selection.map(({ axisId, index }) => ({
          kind: 'index',
          axisId,
          index,
        })),
        sourceBands,
        levelId: primaryLevelId,
      }),
      'geo view',
    );
    const iterable = await callable(view.readPixelRegion, 'geo readPixelRegion').call(view, {
      region: { x: 0, y: 0, width, height },
    });
    if (iterable === null || typeof iterable !== 'object' || !(Symbol.asyncIterator in iterable)) {
      throw new Error('geo readPixelRegion did not return an async iterable');
    }
    for await (const tileValue of iterable as AsyncIterable<unknown>) {
      const tile = record(tileValue, 'geo tile');
      const data = bytesOf(tile.data, 'geo tile data');
      bytes += data.byteLength;
      hash.update(data);
      if (typeof tile.release === 'function') tile.release();
    }
  }
  return {
    bytes,
    sha256: hash.digest('hex'),
    frames: selections.length,
    pixels: width * height * selections.length,
  };
}

async function runGeo(request: PureJsImageWorkerRequest): Promise<PureJsImageWorkerResult> {
  const adapter = 'geo';
  let operation = 'load-library';
  try {
    const [nodeValue, readersValue] = await Promise.all([
      import(moduleUrl(request.libraryPath, 'scientific/node.js')),
      import(moduleUrl(request.libraryPath, 'geo/readers/all.js')),
    ]);
    const node = record(nodeValue, 'scientific Node module');
    const readersModule = record(readersValue, 'geo readers module');
    const c = request.corpusCase;
    if (c.format.family === 'sentinel2' && c.format.dialect === 'stac-offset-applied') {
      const browser: unknown = await import(moduleUrl(request.libraryPath, 'geo/browser.js'));
      const reader: unknown = await import(
        moduleUrl(request.libraryPath, 'geo/readers/sentinel2.js')
      );
      operation = 'open';
      const scene = await openOffsetControl(request.materializedDirectory, browser, reader);
      return await readDocument(
        request,
        scene,
        adapter,
        'purejsimage/geo/readers/sentinel2#openSentinel2StacScene',
      );
    }
    const pyramid = c.coverage.features.includes('geo.zarr-pyramid');
    if (c.format.family === 'geozarr' && (pyramid || c.coverage.features.includes('geo.zarr-cf'))) {
      const api = record(
        await import(moduleUrl(request.libraryPath, 'geo/readers/geozarr/node.js')),
        'GeoZarr Node module',
      );
      const comparison = c.expected.comparison;
      if (comparison.method !== 'regions') throw new Error('Expected Zarr regions');
      const variables = [
        ...new Set(comparison.regions.map((r) => stringValue(r.dataset, 'Zarr variable'))),
      ];
      const selection = pyramid
        ? {
            kind: 'group-pyramid',
            variables,
            levels: stringValue(c.expected.metadata.levelAssets, 'pyramid levels').split(','),
          }
        : { kind: 'cf-latlon', variables };
      operation = 'open';
      const document = record(
        await callable(api.openGeoZarrDirectory, 'openGeoZarrDirectory')(
          request.materializedDirectory,
          { conventionMode: 'compatibility', selection },
        ),
        'GeoZarr document',
      );
      return await readDocument(
        request,
        document,
        adapter,
        'purejsimage/geo/readers/geozarr/node#openGeoZarrDirectory',
      );
    }
    if (c.coverage.features.includes('satellite.packed-product')) {
      const modis = c.format.family === 'geotiff';
      const file = modis ? 'geotiff' : 'netcdf4';
      const fn = modis ? 'readModisVegetation' : 'readSatelliteTemperature';
      const api = record(
        await import(moduleUrl(request.libraryPath, `geo/readers/${file}.js`)),
        file,
      );
      if (typeof api[fn] !== 'function')
        return {
          kind: 'error',
          adapter,
          operation: 'open',
          error: { name: 'ImageError', code: 'UNSUPPORTED_OPERATION', message: `Missing ${fn}` },
        };
      const read = callable(api[fn], fn);
      operation = 'region-read';
      return await runMissionWindows(
        c,
        `purejsimage/geo/readers/${file}#${fn}`,
        async (path, selection) => {
          const context = await callable(
            node.createScientificPathContext,
            'createScientificPathContext',
          )(join(request.materializedDirectory, ...path.split('/')));
          return read(context, selection);
        },
      );
    }
    const pixels =
      c.domain === 'geo' &&
      c.format.family === 'geozarr' &&
      c.coverage.features.includes('geo.pixel-space');
    let candidates = arrayValue(readersModule.geoReaders, 'geoReaders');
    if (pixels) {
      // This is an explicit numeric contract. Never retry a failed grid read in pixel space.
      const module = record(
        await import(moduleUrl(request.libraryPath, 'geo/readers/geozarr/index.js')),
        'GeoZarr module',
      );
      candidates = [
        callable(module.createGeoZarrReader, 'createGeoZarrReader')({ pixelSpaceOnly: true }),
      ];
    }
    const readers = candidates.map((value) => {
      const item = record(value, 'geo reader');
      const descriptor = record(item.descriptor, 'geo reader descriptor');
      return {
        descriptor: {
          ...descriptor,
          id: stringValue(descriptor.id, 'geo reader id'),
          version: stringValue(descriptor.version, 'geo reader version'),
        },
        probe: callable(item.probe, 'geo reader probe') as Reader['probe'],
        open: callable(item.open, 'geo reader open') as Reader['open'],
      };
    });
    const readerId = pixels ? 'purejsimage/geo/geozarr' : negativeGeoReaderId(c);
    const context = await callable(node.createScientificPathContext, 'createScientificPathContext')(
      entrypoint(request),
      { id: c.id, ...(readerId ? { readerId } : {}) },
    );
    operation = 'probe';
    const reader = await selectGeoReader(readers, context, readerId);
    operation = 'open';
    const document = record(await reader.open(context), 'geo document');
    return await readDocument(
      request,
      document,
      adapter,
      `${reader.descriptor.id}@${reader.descriptor.version}`,
    );
  } catch (error: unknown) {
    return errorResult(adapter, operation, error, request);
  }
}

// A numerical region adds a check to cases that also require a full decode.
// Keep the full output digest separate from the small selection.
export async function readDocument(
  request: PureJsImageWorkerRequest,
  document: UnknownRecord,
  adapter: 'geo' | 'scientific',
  implementation: string,
  scientific?: UnknownRecord,
  readers?: UnknownRecord,
): Promise<PureJsImageWorkerResult> {
  const c = request.corpusCase;
  let operation = 'metadata+region-read';
  try {
    // Non-affine cases explicitly request the geo reader's native pixel arrays.
    // Never fall back from a failed grid read or skip a world-space assertion.
    const pixelSpace = adapter === 'geo' && c.coverage.features.includes('geo.pixel-space');
    const comparison = c.expected.comparison;
    if (
      pixelSpace &&
      (comparison.method !== 'regions' ||
        comparison.regions.some(
          (r) => r.pixelToWorld || r.pixelRegistration || r.selection.sourceBands,
        ))
    )
      throw new Error('Pixel-space reads cannot verify Geo grid assertions');
    const source = pixelSpace ? record(document.pixelSpace, 'geo pixel-space arrays') : document;
    const rawMetadata: Record<string, string> = {};
    if (
      pixelSpace &&
      c.coverage.features.includes('compression.ccitt-2dh') &&
      (arrayValue(document.datasets, 'map grids').length ||
        arrayValue(source.datasets, 'NITF images').length !== 1)
    )
      throw new Error('Expected a single C1 image without map grids');
    if (pixelSpace && c.coverage.features.includes('geo.rpc-only')) {
      if (arrayValue(document.datasets, 'map grids').length)
        throw new Error('RPC-only TIFF exposed a map grid');
      const report = record(
        await callable(document.inspectStructure, 'inspectStructure').call(document),
        'GeoTIFF report',
      );
      const profiles = arrayValue(report.geospatialMetadata, 'GeoTIFF metadata');
      if (profiles.length !== 1) throw new Error('Expected one RPC directory');
      const profile = record(profiles[0], 'RPC directory');
      if (
        profile.affine !== undefined ||
        profile.bounds !== undefined ||
        profile.projectedCrs !== undefined ||
        profile.geographicCrs !== undefined
      )
        throw new Error('Unexpected geographic registration on RPC-only TIFF');
      const tag = arrayValue(profile.rpcTag, 'RPC tag');
      if (tag.length !== 92) throw new Error('Expected 92 RPC values');
      const bytes = new Uint8Array(92 * 8);
      const view = new DataView(bytes.buffer);
      for (let i = 0; i < tag.length; i++) view.setFloat64(i * 8, numberValue(tag[i], 'RPC value'));
      rawMetadata.rpcTagSha256 = createHash('sha256').update(bytes).digest('hex');
    }
    if (pixelSpace && c.coverage.features.includes('geo.unverified-registration')) {
      if (arrayValue(document.datasets, 'map grids').length)
        throw new Error('Unverified registration exposed a map grid');
      const raw = record(
        record(document.metadata, 'document metadata').unverifiedGeoreferencing,
        'unverified georeferencing',
      );
      rawMetadata.unverifiedCrs = stringValue(raw.crs, 'raw CRS');
      rawMetadata.unverifiedTransform = JSON.stringify(arrayValue(raw.transform, 'raw transform'));
    }
    const readAdapter = pixelSpace ? 'scientific' : adapter;
    const geo =
      comparison.method === 'regions' && comparison.satellite
        ? record(
            await import(moduleUrl(request.libraryPath, 'geo/index.js')),
            'geo analysis module',
          )
        : undefined;
    const numerical =
      c.expected.comparison.method === 'regions'
        ? await runRegions(c, source, readAdapter, implementation, scientific, readers, geo)
        : undefined;
    if (numerical && !c.expected.operations.includes('full-decode'))
      return {
        ...numerical,
        adapter,
        metadata: {
          ...numerical.metadata,
          ...rawMetadata,
          ...(pixelSpace ? { pixelSpace: true } : {}),
        },
      };

    operation = numerical ? `${numerical.operation}+full-decode` : 'metadata+full-decode';
    const summaries = arrayValue(source.datasets, 'dataset summaries');
    const { maxFrames, maxDecodedPixels } = c.expected.resourceLimits;
    const decode = readAdapter === 'geo' ? decodeGeoDataset : decodeScientificDataset;
    const hash = createHash('sha256');
    let outputBytes = 0;
    let decodedDatasets = 0;
    let decodedFrames = 0;
    let decodedPixels = 0;
    for (const value of summaries.slice(0, maxFrames)) {
      const id = stringValue(record(value, 'dataset summary').id, 'dataset id');
      const dataset = await callable(source.openDataset, 'open dataset').call(source, id);
      const sample = await decode(
        dataset,
        maxFrames - decodedFrames,
        maxDecodedPixels - decodedPixels,
      );
      outputBytes += sample.bytes;
      decodedFrames += sample.frames;
      decodedPixels += sample.pixels;
      if (sample.sha256) hash.update(sample.sha256);
      if (sample.bytes > 0) decodedDatasets += 1;
    }
    return {
      kind: 'success',
      adapter,
      operation,
      implementation,
      executedOperations: [
        'metadata',
        ...(numerical?.executedOperations.filter((op) => op !== 'metadata') ?? []),
        ...(outputBytes > 0 ? ['full-decode' as const] : []),
      ],
      ...(numerical?.regionFailures ? { regionFailures: numerical.regionFailures } : {}),
      outputBytes,
      ...(outputBytes > 0 ? { outputSha256: hash.digest('hex') } : {}),
      metadata: {
        format: jsonSafe(document.format),
        datasetCount: summaries.length,
        ...(pixelSpace ? { pixelSpace: true } : {}),
        ...rawMetadata,
        ...(numerical ? numerical.metadata : {}),
        decodedDatasets,
        decodedFrames,
        decodedPixels,
        documentMetadata: jsonSafe(document.metadata),
      },
    };
  } catch (error: unknown) {
    return errorResult(adapter, operation, error, request);
  } finally {
    if (typeof document.close === 'function') await document.close();
  }
}

export async function runWorker(
  request: PureJsImageWorkerRequest,
): Promise<PureJsImageWorkerResult> {
  const adapter = adapterFor(request);
  if (adapter === 'codec') return runCodec(request);
  if (adapter === 'scientific') return runScientific(request);
  return runGeo(request);
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
  const encoded = process.argv[2];
  if (!encoded) throw new Error('PureJsImage worker request is missing');
  const request = parseWorkerRequest(
    JSON.parse(Buffer.from(encoded, 'base64url').toString('utf8')) as unknown,
  );
  const output = await runWorker(request);
  output.peakRssKiB = process.resourceUsage().maxRSS;
  if (process.send) {
    await new Promise<void>((resolveSend, rejectSend) => {
      process.send?.(output, (error) => {
        if (error) rejectSend(error);
        else resolveSend();
      });
    });
    process.disconnect?.();
  } else {
    await new Promise<void>((resolveWrite, rejectWrite) => {
      process.stdout.write(`${JSON.stringify(output)}\n`, (error) => {
        if (error) rejectWrite(error);
        else resolveWrite();
      });
    });
  }
}

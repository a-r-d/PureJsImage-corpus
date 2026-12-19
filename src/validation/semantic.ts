import { createHash } from 'node:crypto';
import { createReadStream } from 'node:fs';
import { stat } from 'node:fs/promises';
import { isAbsolute, win32 } from 'node:path';
import { vendoredBlobPath } from '../cache/paths.js';
import { selectCollection } from '../catalog/load.js';
import type { Catalog, CorpusCase, PeakRatio, Region, ZipMemberRange } from '../catalog/types.js';

function validPeakRatio(region: Region, ratio: PeakRatio) {
  const { width, height, fixedIndices, displayAxes } = region.selection;
  const count = width * height * 7;
  if (
    region.sampleType !== 'float64' ||
    !('values' in region) ||
    region.values.length !== count ||
    region.validMask?.length !== count ||
    region.noData !== null ||
    region.values.some((v, i) => (v !== null) !== region.validMask?.[i]) ||
    fixedIndices.some((item) => item.axisId === ratio.spectralAxis) ||
    displayAxes.some((id) => id === ratio.spectralAxis)
  )
    return false;
  const selected = new Map<number, number>();
  const intervals = [ratio.peakA, ratio.backgroundA, ratio.peakB, ratio.backgroundB];
  for (const { from, to, indices, centers } of intervals) {
    if (from > to || indices.length !== centers.length) return false;
    for (const [i, k] of indices.entries()) {
      const center = centers[i];
      if (
        center === undefined ||
        center < from ||
        center > to ||
        k <= (indices[i - 1] ?? -1) ||
        (selected.has(k) && selected.get(k) !== center)
      )
        return false;
      selected.set(k, center);
    }
  }
  // Shared centers must occur in every closed interval that covers them.
  return intervals.every(({ from, to, indices }) => {
    const present = new Set(indices);
    for (const [k, c] of selected) if (c >= from && c <= to && !present.has(k)) return false;
    return true;
  });
}

export interface ValidationIssue {
  location: string;
  message: string;
}

export function validZipRange({ offset, objectBytes }: ZipMemberRange, bytes: number): boolean {
  return (
    Number.isSafeInteger(offset) &&
    offset >= 0 &&
    Number.isSafeInteger(objectBytes) &&
    Number.isSafeInteger(bytes) &&
    bytes > 0 &&
    offset <= objectBytes - bytes
  );
}

function issue(location: string, message: string): ValidationIssue {
  return { location, message };
}

export function isSafeRelativePath(path: string): boolean {
  if (path.includes('\0') || path.includes('\\')) return false;
  if (isAbsolute(path) || win32.isAbsolute(path)) return false;
  const pieces = path.split('/');
  return (
    pieces.length > 0 && pieces.every((piece) => piece !== '' && piece !== '.' && piece !== '..')
  );
}

function hasExplicitDuplicateRelationship(
  candidate: CorpusCase,
  other: CorpusCase,
  hash: string,
  casesById: ReadonlyMap<string, CorpusCase>,
): boolean {
  if (
    candidate.relationships?.some((relationship) => relationship.caseId === other.id) ||
    other.relationships?.some((relationship) => relationship.caseId === candidate.id)
  ) {
    return true;
  }
  const otherParents = new Set(
    (other.relationships ?? [])
      .filter((relationship) => relationship.type === 'mutated-from')
      .map((relationship) => relationship.caseId),
  );
  return (candidate.relationships ?? []).some(
    (relationship) =>
      relationship.type === 'mutated-from' &&
      otherParents.has(relationship.caseId) &&
      casesById.get(relationship.caseId)?.assets.some((asset) => asset.sha256 === hash),
  );
}

function githubAssetIsPinned(value: string): boolean {
  const url = new URL(value);
  const parts = url.pathname.split('/').filter(Boolean);
  if (url.hostname === 'media.githubusercontent.com')
    return parts[0] === 'media' && /^[0-9a-f]{40}$/u.test(parts[3] ?? '');
  if (url.hostname === 'raw.githubusercontent.com') return /^[0-9a-f]{40}$/u.test(parts[2] ?? '');
  if (url.hostname === 'github.com' && (parts[2] === 'blob' || parts[2] === 'tree')) {
    return /^[0-9a-f]{40}$/u.test(parts[3] ?? '');
  }
  return true;
}

function contradictoryUnknown(features: Set<string>, prefix: string): boolean {
  return (
    features.has(`${prefix}unknown`) &&
    [...features].some((feature) => feature.startsWith(prefix) && feature !== `${prefix}unknown`)
  );
}

async function validateBlob(
  root: string,
  corpusCase: CorpusCase,
  assetIndex: number,
): Promise<ValidationIssue[]> {
  const asset = corpusCase.assets[assetIndex];
  if (!asset || asset.storage === 'external') return [];
  const location = `${corpusCase.id}/assets/${assetIndex}`;
  const path = vendoredBlobPath(asset.sha256, root);
  try {
    const info = await stat(path);
    if (info.size !== asset.bytes) {
      return [issue(location, `byte-size mismatch: catalog=${asset.bytes}, file=${info.size}`)];
    }
    const hash = createHash('sha256');
    for await (const chunk of createReadStream(path)) hash.update(chunk as Buffer);
    const actual = hash.digest('hex');
    return actual === asset.sha256
      ? []
      : [issue(location, `checksum mismatch: catalog=${asset.sha256}, file=${actual}`)];
  } catch (error: unknown) {
    const message = error instanceof Error ? error.message : String(error);
    return [issue(location, `missing content blob ${path}: ${message}`)];
  }
}

export async function validateSemantics(
  catalog: Catalog,
  root: string,
): Promise<ValidationIssue[]> {
  const issues: ValidationIssue[] = [];
  const sourceIds = new Set<string>();
  for (const source of catalog.sources) {
    if (sourceIds.has(source.id)) issues.push(issue(source.id, 'duplicate source ID'));
    sourceIds.add(source.id);
  }
  const collectionIds = new Set<string>();
  for (const collection of catalog.collections) {
    if (collectionIds.has(collection.id))
      issues.push(issue(collection.id, 'duplicate collection ID'));
    collectionIds.add(collection.id);
  }
  const caseIds = new Set<string>();
  const casesById = new Map(catalog.cases.map((corpusCase) => [corpusCase.id, corpusCase]));
  const hashes = new Map<string, CorpusCase>();
  const taxonomy = new Set(catalog.features);
  for (const corpusCase of catalog.cases) {
    if (caseIds.has(corpusCase.id)) issues.push(issue(corpusCase.id, 'duplicate case ID'));
    caseIds.add(corpusCase.id);
    const paths = new Set(corpusCase.assets.map((asset) => asset.path));
    if (!catalog.formats.includes(corpusCase.format.family)) {
      issues.push(issue(corpusCase.id, `unknown format family: ${corpusCase.format.family}`));
    }
    if (!paths.has(corpusCase.layout.entrypoint)) {
      issues.push(
        issue(corpusCase.id, `entrypoint is not an asset: ${corpusCase.layout.entrypoint}`),
      );
    }
    for (const required of corpusCase.layout.requiredPaths) {
      if (!paths.has(required))
        issues.push(issue(corpusCase.id, `required path is not an asset: ${required}`));
    }
    for (const path of paths) {
      if (!isSafeRelativePath(path))
        issues.push(issue(corpusCase.id, `unsafe asset path: ${path}`));
    }
    if (!sourceIds.has(corpusCase.provenance.sourceId)) {
      issues.push(
        issue(corpusCase.id, `unknown provenance source: ${corpusCase.provenance.sourceId}`),
      );
    }
    const claimedFeatures = new Set([
      ...corpusCase.format.features,
      ...corpusCase.coverage.features,
    ]);
    for (const feature of claimedFeatures) {
      if (!taxonomy.has(feature))
        issues.push(issue(corpusCase.id, `unknown feature claim: ${feature}`));
    }
    for (const prefix of ['image.bit-depth.', 'image.sample.', 'image.color.', 'compression.']) {
      if (contradictoryUnknown(claimedFeatures, prefix)) {
        issues.push(
          issue(corpusCase.id, `known and unknown feature claims conflict for ${prefix}`),
        );
      }
    }
    for (const feature of corpusCase.format.features) {
      if (!corpusCase.coverage.features.includes(feature)) {
        issues.push(issue(corpusCase.id, `format feature is missing from coverage: ${feature}`));
      }
    }
    if (corpusCase.expected.outcome === 'reject' && !corpusCase.expected.error) {
      issues.push(issue(corpusCase.id, 'expected rejection lacks an explicit error contract'));
    }
    if (corpusCase.expected.outcome !== 'reject' && corpusCase.expected.error) {
      issues.push(issue(corpusCase.id, 'non-rejection case has an error contract'));
    }
    const certification = corpusCase.certification;
    const comparison = corpusCase.expected.comparison;
    const pixelSpace = corpusCase.coverage.features.includes('geo.pixel-space');
    if (
      corpusCase.coverage.features.includes('compression.ccitt-2dh') &&
      (!pixelSpace ||
        corpusCase.format.family !== 'nitf' ||
        corpusCase.expected.metadata.pixelSpace !== true)
    )
      issues.push(issue(corpusCase.id, 'NITF 2DH requires pixel space'));
    const pyramid = corpusCase.coverage.features.includes('geo.zarr-pyramid');
    const cfZarr = corpusCase.coverage.features.includes('geo.zarr-cf');
    const levelNames = corpusCase.expected.metadata.levelAssets;
    const levels = typeof levelNames === 'string' ? levelNames.split(',') : [];
    if (
      (pyramid || cfZarr) &&
      (pyramid === cfZarr ||
        pixelSpace ||
        corpusCase.domain !== 'geo' ||
        corpusCase.format.family !== 'geozarr' ||
        comparison.method !== 'regions' ||
        (pyramid &&
          (!levels.length ||
            new Set(levels).size !== levels.length ||
            levels.some((name) => !/^[a-zA-Z0-9_-]+$/.test(name)))) ||
        comparison.regions.some(
          (r) =>
            !r.dataset ||
            !r.pixelToWorld ||
            !r.pixelRegistration ||
            (pyramid &&
              (r.selection.resolutionLevel === undefined ||
                r.selection.resolutionLevel >= levels.length)),
        ))
    )
      issues.push(issue(corpusCase.id, 'invalid cloud Zarr grid or level selection'));
    const rpc = corpusCase.coverage.features.includes('geo.rpc-only');
    const rpcHash = corpusCase.expected.metadata.rpcTagSha256;
    if (
      (rpc || rpcHash !== undefined) &&
      (!rpc ||
        !pixelSpace ||
        corpusCase.format.family !== 'geotiff' ||
        corpusCase.expected.metadata.pixelSpace !== true ||
        typeof rpcHash !== 'string' ||
        !/^[a-f0-9]{64}$/.test(rpcHash))
    )
      issues.push(issue(corpusCase.id, 'RPC-only TIFF requires pixel space and a tag digest'));
    const unverified = corpusCase.coverage.features.includes('geo.unverified-registration');
    if (unverified || (pixelSpace && corpusCase.format.family === 'geozarr')) {
      const { metadata } = corpusCase.expected;
      if (
        !unverified ||
        !pixelSpace ||
        corpusCase.format.family !== 'geozarr' ||
        metadata.pixelSpace !== true ||
        typeof metadata.unverifiedCrs !== 'string' ||
        typeof metadata.unverifiedTransform !== 'string'
      )
        issues.push(
          issue(
            corpusCase.id,
            'unregistered Zarr requires explicit pixel space and raw map attributes',
          ),
        );
    }
    if (pixelSpace && (comparison.method !== 'regions' || corpusCase.domain !== 'geo'))
      issues.push(issue(corpusCase.id, 'pixel space requires a geo region comparison'));
    const analysis = comparison.method === 'regions' ? comparison.satellite : undefined;
    if (
      Boolean(analysis) !== corpusCase.expected.operations.includes('satellite-analysis') ||
      Boolean(analysis) !== corpusCase.coverage.features.includes('satellite.analysis')
    )
      issues.push(
        issue(
          corpusCase.id,
          'satellite analysis requires matching feature, operation and references',
        ),
      );
    if (comparison.method === 'regions') {
      const limits = corpusCase.expected.resourceLimits;
      if (
        !['scientific', 'geo'].includes(corpusCase.domain) ||
        corpusCase.expected.outcome !== 'success' ||
        !corpusCase.expected.operations.includes('region-read') ||
        !certification.evidence.some((entry) => entry.result === 'success')
      )
        issues.push(
          issue(
            corpusCase.id,
            'region comparisons need a scientific or geo read and successful evidence',
          ),
        );
      const mode = comparison.processing;
      const family = corpusCase.format.family;
      if (mode) {
        const valid =
          'values' in mode
            ? mode.values === 'physical'
              ? ['pds3', 'isis3'].includes(family)
              : mode.values === 'fp'
                ? family === 'par-rec'
                : family === 'afni'
            : 'timeGate' in mode
              ? ['ptu', 'sdt'].includes(family) && mode.timeGate.fromNs < mode.timeGate.toNs
              : 'massWindow' in mode
                ? family === 'imzml' && mode.massWindow.from < mode.massWindow.to
                : 'segment' in mode
                  ? family === 'eiger'
                  : family === 'dicom' && corpusCase.assets.length > 1;
        if (!valid || corpusCase.domain !== 'scientific')
          issues.push(issue(corpusCase.id, 'invalid processing for format'));
      }
      let pixels = 0;
      let frames = comparison.regions.length;
      if (analysis) {
        if (
          corpusCase.domain !== 'geo' ||
          !['sentinel2', 'landsat'].includes(family) ||
          pixelSpace ||
          !corpusCase.coverage.features.includes('satellite.reflectance') ||
          ![analysis.samplesSha256, analysis.rgbaSha256].every((hash) =>
            certification.evidence.some(
              (e) => e.result === 'success' && e.canonicalOutputSha256 === hash,
            ),
          )
        )
          issues.push(issue(corpusCase.id, 'invalid optical analysis or missing digest evidence'));
        for (const { region, layers } of analysis.windows) {
          const count = region.width * region.height;
          pixels += count * layers.length;
          frames += layers.length;
          if (new Set(layers.map((l) => l.product)).size !== layers.length)
            issues.push(issue(corpusCase.id, 'duplicate satellite analysis layer'));
          for (const { product, unit, values } of layers) {
            const rgb = product === 'true-color' || product === 'false-color';
            const expectedUnit = rgb
              ? 'reflectance'
              : product === 'cloud-mask'
                ? 'code'
                : product === 'surface-temperature'
                  ? 'K'
                  : 'ratio';
            if (
              unit !== expectedUnit ||
              (count <= 1024 && !values) ||
              (values && values.length !== count * (rgb ? 3 : 1)) ||
              (product === 'surface-temperature' && family !== 'landsat') ||
              (product === 'cloud-mask' && values?.some((v) => v !== 0 && v !== 1 && v !== 255))
            )
              issues.push(issue(corpusCase.id, 'invalid satellite analysis layer'));
          }
        }
      }
      for (const region of comparison.regions) {
        const { width, height, displayAxes, fixedIndices, x, y } = region.selection;
        if (
          region.timeWindow &&
          (family !== 'evt3' || region.timeWindow.fromUs > region.timeWindow.toUs)
        )
          issues.push(issue(corpusCase.id, 'invalid event time window'));
        if (displayAxes.length === 1 && (height !== 1 || y !== 0 || region.reduction))
          issues.push(issue(corpusCase.id, 'invalid one-dimensional series selection'));
        const count = width * height;
        const bands = region.selection.sourceBands;
        const registered = corpusCase.domain === 'geo' && !pixelSpace;
        if (
          (bands && !registered) ||
          (registered &&
            'values' in region &&
            region.values.length !== count * (bands?.length ?? 1)) ||
          (bands && bands.length !== 1 && region.validMask)
        )
          issues.push(issue(corpusCase.id, 'invalid geo source band selection'));
        if (
          (region.peakRatio || region.unavailableWindow) &&
          (corpusCase.domain !== 'scientific' ||
            displayAxes.length !== 2 ||
            region.reduction ||
            region.timeWindow ||
            (region.peakRatio && region.unavailableWindow))
        )
          issues.push(issue(corpusCase.id, 'spectral measurements need a scientific plane'));
        if (region.peakRatio) {
          if (!validPeakRatio(region, region.peakRatio))
            issues.push(issue(corpusCase.id, 'invalid calibrated peak ratio'));
          frames += 6;
          pixels += 6 * count;
        }
        const decline = region.unavailableWindow;
        if (
          decline &&
          (decline.from > decline.to ||
            !fixedIndices.some((a) => a.axisId === decline.spectralAxis) ||
            !region.axes?.some(
              (a) => a.id === decline.spectralAxis && (a.coordinateType === 'index' || !a.unit),
            ))
        )
          issues.push(
            issue(corpusCase.id, 'unavailable window requires a fixed uncalibrated raw axis'),
          );
        if (
          region.validMask &&
          !region.peakRatio &&
          (region.validMask.length !== count ||
            (corpusCase.domain !== 'geo' &&
              !(
                corpusCase.domain === 'scientific' &&
                family === 'grib2' &&
                displayAxes.length === 2 &&
                'values' in region &&
                region.values.length === count
              )))
        )
          issues.push(issue(corpusCase.id, 'invalid scalar mask'));
        pixels += count;
        const ids = [...displayAxes, ...fixedIndices.map((axis) => axis.axisId)];
        if (new Set(ids).size !== ids.length)
          issues.push(issue(corpusCase.id, 'repeated selection axis'));
        if (region.axes) {
          for (const axis of region.axes) {
            if (
              axis.coordinateType === 'lookup'
                ? axis.lookup?.length !== axis.length
                : axis.lookup !== undefined
            )
              issues.push(
                issue(corpusCase.id, 'lookup coordinates must match the axis type and length'),
              );
          }
          const sizes = new Map(region.axes.map((axis) => [axis.id, axis.length]));
          if (
            sizes.size !== region.axes.length ||
            ids.length !== sizes.size ||
            ids.some((id) => !sizes.has(id)) ||
            fixedIndices.some((axis) => axis.index >= (sizes.get(axis.axisId) ?? 0)) ||
            x + width > (sizes.get(displayAxes[0]) ?? 0) ||
            (displayAxes.length === 2 && y + height > (sizes.get(displayAxes[1]) ?? 0))
          )
            issues.push(issue(corpusCase.id, 'selection outside declared axes'));
        }
        if (
          'values' in region &&
          (region.values.length % count !== 0 ||
            region.values.some((v) => v === null && !region.sampleType.startsWith('float')))
        )
          issues.push(issue(corpusCase.id, 'invalid region sample count or NaN type'));
        if (
          'sha256' in region &&
          !certification.evidence.some(
            (e) => e.result === 'success' && e.canonicalOutputSha256 === region.sha256,
          )
        )
          issues.push(issue(corpusCase.id, 'region digest lacks matching certification evidence'));
        if (
          corpusCase.domain === 'geo'
            ? region.reduction ||
              (!pyramid && region.selection.resolutionLevel !== undefined) ||
              (pixelSpace
                ? displayAxes.length !== 2 ||
                  !region.axes ||
                  region.pixelToWorld ||
                  region.pixelRegistration ||
                  (region.validMask && 'values' in region && region.values.length !== count)
                : displayAxes.join(',') !== 'x,y')
            : region.pixelToWorld || pixelSpace
        )
          issues.push(issue(corpusCase.id, 'unsupported region operation for domain'));
      }
      if (
        !Number.isSafeInteger(pixels) ||
        pixels > limits.maxDecodedPixels ||
        frames > limits.maxFrames
      )
        issues.push(issue(corpusCase.id, 'regions exceed case limits'));
    }
    if (
      certification.status !== 'uncertified' &&
      certification.status !== 'generator-reviewed' &&
      certification.evidence.length === 0
    ) {
      issues.push(issue(corpusCase.id, `${certification.status} certification lacks evidence`));
    }
    if (certification.status === 'multi-oracle') {
      const implementations = new Set(
        certification.evidence.map((entry) => `${entry.implementation}@${entry.version}`),
      );
      if (implementations.size < 2) {
        issues.push(
          issue(corpusCase.id, 'multi-oracle certification requires two implementations'),
        );
      }
    }
    if (corpusCase.expected.comparison.method === 'exact') {
      const expectedHash = corpusCase.expected.comparison.sha256;
      const supported = certification.evidence.some(
        (entry) => entry.canonicalOutputSha256 === expectedHash,
      );
      if (!supported) {
        issues.push(issue(corpusCase.id, 'exact comparison lacks matching certification evidence'));
      }
    }
    if (
      corpusCase.expected.operations.includes('range-read') ||
      corpusCase.coverage.features.includes('http.range')
    ) {
      issues.push(issue(corpusCase.id, 'HTTP Range claims require an implemented execution plan'));
    }
    for (const [assetIndex, asset] of corpusCase.assets.entries()) {
      if (!sourceIds.has(asset.sourceId))
        issues.push(
          issue(corpusCase.id, `asset ${asset.path} references unknown source ${asset.sourceId}`),
        );
      if (
        asset.archive &&
        (asset.storage !== 'external' ||
          Math.max(asset.archive.bytes, asset.bytes) >
            (asset.archive.kind === 'bzip2'
              ? 268435456
              : asset.archive.kind === 'zip'
                ? 134217728
                : 33554432) ||
          asset.archive.sha256 === asset.sha256 ||
          (asset.archive.kind === 'zip' &&
            (!isSafeRelativePath(asset.archive.member) ||
              (asset.archive.range && !validZipRange(asset.archive.range, asset.archive.bytes)))))
      )
        issues.push(issue(corpusCase.id, 'invalid or oversized archive member'));
      if (asset.storage === 'external' && !asset.resolvedUrl) {
        issues.push(issue(corpusCase.id, `external asset lacks resolvedUrl: ${asset.path}`));
      }
      for (const url of [asset.resolvedUrl, ...(asset.mirrors ?? [])]) {
        if (url && !githubAssetIsPinned(url)) {
          issues.push(issue(corpusCase.id, `unpinned GitHub asset URL: ${url}`));
        }
      }
      if (asset.storage !== 'external' && corpusCase.rights.redistribution !== 'allowed') {
        issues.push(
          issue(
            corpusCase.id,
            `${asset.storage} asset is not redistribution allowed: ${asset.path}`,
          ),
        );
      }
      const previous = hashes.get(asset.sha256);
      if (
        previous &&
        previous.id !== corpusCase.id &&
        !hasExplicitDuplicateRelationship(corpusCase, previous, asset.sha256, casesById)
      ) {
        issues.push(
          issue(corpusCase.id, `duplicate blob ${asset.sha256} also used by ${previous.id}`),
        );
      } else {
        hashes.set(asset.sha256, corpusCase);
      }
      issues.push(...(await validateBlob(root, corpusCase, assetIndex)));
    }
    const requiresPrivacyReview =
      corpusCase.format.family === 'dicom' || corpusCase.privacy.containsHumanData;
    const hasLocalAsset = corpusCase.assets.some((asset) => asset.storage !== 'external');
    if (
      hasLocalAsset &&
      (corpusCase.privacy.reviewStatus === 'pending' ||
        corpusCase.privacy.reviewStatus === 'failed' ||
        corpusCase.privacy.phi === 'present' ||
        (requiresPrivacyReview && corpusCase.privacy.reviewStatus !== 'passed'))
    ) {
      issues.push(
        issue(corpusCase.id, 'privacy-sensitive or unreviewed data must remain external'),
      );
    }
  }
  for (const corpusCase of catalog.cases) {
    for (const relationship of corpusCase.relationships ?? []) {
      if (!caseIds.has(relationship.caseId))
        issues.push(issue(corpusCase.id, `unknown related case: ${relationship.caseId}`));
    }
  }
  for (const collection of catalog.collections) {
    for (const id of [...collection.caseIds, ...collection.exclusions]) {
      if (!caseIds.has(id)) issues.push(issue(collection.id, `unknown case ID: ${id}`));
    }
    const vendoredHashes = new Set<string>();
    let bytes = 0;
    const selectedCases = selectCollection(catalog, collection.id);
    if (collection.id === 'smoke' || collection.id.endsWith('-smoke')) {
      for (const corpusCase of selectedCases) {
        if (corpusCase.certification.status === 'uncertified') {
          issues.push(issue(collection.id, `uncertified case in strict smoke: ${corpusCase.id}`));
        }
      }
    }
    for (const corpusCase of selectedCases) {
      for (const asset of corpusCase.assets) {
        if (collection.networkPolicy === 'offline' && asset.storage === 'external')
          issues.push(
            issue(collection.id, `external asset in offline collection: ${corpusCase.id}`),
          );
        if (asset.storage !== 'external' && !vendoredHashes.has(asset.sha256)) {
          vendoredHashes.add(asset.sha256);
          bytes += asset.bytes;
        }
      }
    }
    if (bytes > collection.maximumVendoredBytes) {
      issues.push(
        issue(
          collection.id,
          `vendored size ${bytes} exceeds configured maximum ${collection.maximumVendoredBytes}`,
        ),
      );
    }
  }
  return issues;
}

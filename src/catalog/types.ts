export type Domain = 'ordinary' | 'scientific' | 'geo' | 'negative';
export type StorageMode = 'vendored' | 'external' | 'generated';
export type LayoutKind =
  | 'single-file'
  | 'companion-set'
  | 'multi-file'
  | 'directory-tree'
  | 'archive';

export interface SourceRecord {
  schemaVersion: 1;
  id: string;
  project: string;
  homepage: string;
  sourceType:
    | 'github-repository'
    | 'github-tree'
    | 'http-file'
    | 'http-index'
    | 'archive'
    | 'object-tree'
    | 'generated';
  trackingRef?: string;
  pinnedRevision: string;
  evidence: { sourceUrls: string[]; licenseUrls: string[] };
  defaultRedistribution: 'allowed' | 'download-only' | 'unknown' | 'forbidden';
  expectedStability: 'immutable' | 'release' | 'repository' | 'unstable';
  updatePolicy: string;
  notes: string[];
}

/** Absolute byte offset of a complete local ZIP record within a larger pinned object. */
export interface ZipMemberRange {
  offset: number;
  objectBytes: number;
}

export interface CaseAsset {
  path: string;
  role:
    | 'primary'
    | 'header'
    | 'payload'
    | 'sidecar'
    | 'world-file'
    | 'directory-object'
    | 'archive'
    | 'label'
    | 'expected-output';
  storage: StorageMode;
  sourceId: string;
  sourcePath?: string;
  resolvedUrl?: string;
  mirrors?: string[];
  bytes: number;
  sha256: string;
  mediaType?: string;
  derivedFrom?: string;
  archive?: { bytes: number; sha256: string } & (
    | { kind: 'gzip' }
    | { kind: 'bzip2' }
    | { kind: 'zip'; member: string; range?: ZipMemberRange }
  );
}

export type SampleType =
  | 'uint8'
  | 'int8'
  | 'uint16'
  | 'int16'
  | 'uint32'
  | 'int32'
  | 'float32'
  | 'float64'
  | 'int64'
  | 'uint64';

export type Processing =
  | { values: 'scaled' | 'fp' | 'physical' }
  | { series: true }
  | { segment: number }
  | { timeGate: { fromNs: number; toNs: number } }
  | { massWindow: { from: number; to: number; reduction: 'sum' } };

export interface SignalInterval {
  from: number;
  to: number;
  indices: number[];
  centers: number[];
}

/** Pixel order is peak A sum, background A mean, peak B sum, background B
 * mean, corrected A, corrected B and their ratio. Each entry has its own mask. */
export interface PeakRatio {
  spectralAxis: string;
  unit: string;
  sampleUnit: string | null;
  peakA: SignalInterval;
  backgroundA: SignalInterval;
  peakB: SignalInterval;
  backgroundB: SignalInterval;
}

export type Region = {
  timeWindow?: { fromUs: number; toUs: number };
  dataset?: string;
  axes?: Array<{
    id: string;
    length: number;
    coordinateType?: 'index' | 'linear' | 'lookup';
    lookup?: number[];
    unit?: string;
    origin?: number;
    step?: number;
  }>;
  pixelRegistration?: 'pixel-is-point' | 'pixel-is-area';
  pixelToWorld?: number[];
  noData?: number | null;
  validMask?: boolean[];
  selection: {
    sourceBands?: number[];
    displayAxes: [string] | [string, string];
    fixedIndices: Array<{ axisId: string; index: number }>;
    x: number;
    y: number;
    width: number;
    height: number;
    resolutionLevel?: number;
  };
  reduction?: { spectralAxis: string; from: number; to: number; reduction: 'sum' | 'mean' };
  peakRatio?: PeakRatio;
  /** This raw plane is readable, but this physical window lacks calibration. */
  unavailableWindow?: { spectralAxis: string; unit: string; from: number; to: number };
  sampleType: SampleType;
} & ({ values: (number | null)[]; tolerance?: number } | { sha256: string });

export interface SatelliteAnalysis {
  samplesSha256: string;
  rgbaSha256: string;
  windows: Array<{
    region: { x: number; y: number; width: number; height: number };
    maskClouds: boolean;
    pixelToWorld: number[];
    pixelRegistration: 'pixel-is-area' | 'pixel-is-point';
    epsg: number;
    layers: Array<{
      product:
        | 'ndvi'
        | 'ndwi'
        | 'true-color'
        | 'false-color'
        | 'cloud-mask'
        | 'surface-temperature';
      unit: 'ratio' | 'reflectance' | 'code' | 'K';
      values?: (number | null)[];
    }>;
  }>;
}

export interface CorpusCase {
  schemaVersion: 1;
  id: string;
  caseRevision: number;
  title: string;
  description: string;
  domain: Domain;
  format: {
    family: string;
    container?: string;
    dialect?: string;
    profile?: string;
    level?: string;
    embeddedCodecs?: string[];
    extensions: string[];
    mediaTypes: string[];
    features: string[];
  };
  layout: { kind: LayoutKind; entrypoint: string; requiredPaths: string[] };
  assets: CaseAsset[];
  provenance: {
    sourceId: string;
    originalUrl: string;
    resolvedAt: string;
    method: 'migrated' | 'downloaded' | 'generated' | 'mutated' | 'indexed';
    parentSha256?: string;
  };
  rights: {
    spdx?: string;
    licenseName: string;
    evidenceUrl: string;
    attribution: string;
    redistribution: 'allowed' | 'download-only' | 'unknown' | 'forbidden';
  };
  privacy: {
    reviewStatus: 'passed' | 'not-required' | 'pending' | 'failed';
    containsHumanData: boolean;
    phi: 'none' | 'unknown' | 'present';
    burnedInText: 'none' | 'unknown' | 'present';
    gps: 'none' | 'unknown' | 'present';
    faces: 'none' | 'unknown' | 'present';
    deidentified: 'yes' | 'no' | 'unknown' | 'not-applicable';
    notes: string[];
  };
  certification: {
    status:
      | 'uncertified'
      | 'generator-reviewed'
      | 'single-oracle'
      | 'multi-oracle'
      | 'upstream-conformance-vector'
      | 'spec-derived';
    evidence: Array<{
      implementation: string;
      version: string;
      containerDigest?: string;
      operation: string;
      result: 'success' | 'reject' | 'implementation-defined';
      canonicalOutputSha256?: string;
      notes?: string;
    }>;
  };
  expected: {
    classification: 'valid' | 'invalid' | 'nonconformant' | 'crash-regression';
    outcome: 'success' | 'reject' | 'implementation-defined';
    operations: Array<
      | 'metadata'
      | 'thumbnail'
      | 'first-frame'
      | 'all-frames'
      | 'full-decode'
      | 'region-read'
      | 'satellite-analysis'
      | 'range-read'
    >;
    comparison:
      | { method: 'structural' }
      | {
          method: 'regions';
          regions: Region[];
          processing?: Processing;
          satellite?: SatelliteAnalysis;
        }
      | {
          method: 'exact';
          canonical: 'rgba8-decoder-v1' | 'rgba8-srgb-v1' | 'ndarray-v1' | 'metadata-json-v1';
          sha256: string;
        }
      | {
          method: 'tolerance';
          maxAbsoluteError: number;
          rmse: number;
          channelTolerance?: number[];
          alphaExact: boolean;
        };
    metadata: Record<string, string | number | boolean | null>;
    error?: {
      allowedOperations: string[];
      allowedCodes: string[];
      mustRecognizeFormat: boolean;
      messageIncludes: string[];
    };
    resourceLimits: {
      timeoutMs: number;
      maxInputBytes: number;
      maxDecodedPixels: number;
      maxFrames: number;
      maxHeapMiB: number;
    };
  };
  coverage: {
    features: string[];
    selectionReason: string;
    priority: 'critical' | 'high' | 'medium' | 'low';
    redundancyGroup?: string;
  };
  relationships?: Array<{
    type:
      | 'parent'
      | 'derivative-of'
      | 'mutated-from'
      | 'equivalent-encoding'
      | 'compressed-version-of'
      | 'supersedes'
      | 'alias';
    caseId: string;
  }>;
  notes: string[];
}

export interface Selector {
  domain?: Domain;
  formatFamily?: string;
  layoutKind?: LayoutKind;
  classification?: CorpusCase['expected']['classification'];
  feature?: string;
  storage?: StorageMode;
}

export interface CollectionRecord {
  schemaVersion: 1;
  id: string;
  title: string;
  description: string;
  intendedUse: string;
  networkPolicy: 'offline' | 'optional' | 'required';
  maximumVendoredBytes: number;
  caseIds: string[];
  selectors: Selector[];
  exclusions: string[];
}

export interface Catalog {
  sources: SourceRecord[];
  cases: CorpusCase[];
  collections: CollectionRecord[];
  features: string[];
  formats: string[];
}

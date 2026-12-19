import { preservation, uniqueSize } from './preservation.js';
import { readFile, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import type { Catalog, CorpusCase } from '../catalog/types.js';
import { loadCatalog } from '../catalog/load.js';
import { fromRoot } from '../catalog/paths.js';

const README_FORMAT_TABLE_TOKEN = '{{FORMAT_TABLE}}';
const README_CASE_COUNT_TOKEN = '{{CASE_COUNT}}';
const README_FORMAT_COUNT_TOKEN = '{{FORMAT_COUNT}}';

const FORMAT_DESCRIPTIONS: Record<string, string> = {
  afni: 'AFNI HEAD + BRIK.',
  al3d: 'Alicona 3D surface heights.',
  arina: 'Dectris ARINA master and detector frames.',
  asdf: 'ASDF.',
  'astro-zarr': 'Astronomy Zarr.',
  bag: 'Bathymetric Attributed Grid depths and uncertainty.',
  bcf: 'Bruker BCF.',
  bcrf: 'Floating-point BCR surface maps.',
  bdv: 'BigDataViewer HDF5.',
  bsb: 'BSB nautical charts with indexed colors.',
  byn: 'Canadian geoid grids.',
  chgcar: 'VASP CHGCAR.',
  czi: 'Zeiss CZI.',
  datx: 'Zygo DATX surface metrology.',
  delmic: 'Delmic SPARC cathodoluminescence acquisitions.',
  dsn6: 'DSN6 / BRIX.',
  dted: 'Digital Terrain Elevation Data profiles.',
  dv: 'DeltaVision DV.',
  'ebsd-text': 'ANG/CTF orientation map.',
  ebsp: 'Oxford EBSP.',
  edf: 'ESRF EDF.',
  eer: 'Cryo-EM EER.',
  ehdr: 'ESRI labeled binary rasters and detached headers.',
  eiger: 'EIGER NXmx.',
  elid: 'Phenom ELID electron microscopy data.',
  empad: 'EMPAD XML + RAW.',
  ers: 'ER Mapper raster headers and binary arrays.',
  evt3: 'Prophesee EVT3.',
  fit2d: 'Fit2D diffraction arrays.',
  'fit2d-mask': 'Fit2D detector mask bits.',
  flir: 'FLIR radiometric JPEG.',
  frt: 'FRT surface topography.',
  'gaussian-cube': 'Gaussian Cube.',
  'ge-detector': 'GE flat panel detector exposures.',
  'grass-ascii': 'GRASS ASCII grid extents and values.',
  grib1: 'GRIB edition 1 meteorological grids.',
  grib2: 'GRIB2.',
  gsc: 'GSC binary grids.',
  gtx: 'NOAA vertical datum shift grids.',
  gwy: 'Gwyddion GWY.',
  gxf: 'Geosoft Grid Exchange Format.',
  h5oina: 'Oxford H5OINA.',
  'hamamatsu-img': 'Hamamatsu streak camera IMG data.',
  hdf5: 'HDF5.',
  hfa: 'Erdas Imagine hierarchical raster files.',
  hspy: 'HyperSpy HSpy.',
  'igor-binary-wave': 'Igor Binary Wave v5.',
  ims: 'Imaris IMS.',
  imzml: 'imzML + IBD.',
  iris: 'Vaisala IRIS radar data.',
  isg: 'International Service for the Geoid grids.',
  isis3: 'USGS ISIS3.',
  jdem: 'Japanese digital elevation model.',
  'jobin-yvon': 'HORIBA Jobin Yvon Raman XML spectra and maps.',
  jpk: 'JPK image TIFF.',
  kcd: 'KappaCCD detector frames.',
  lan: 'Erdas LAN packed and byte imagery.',
  landsat: 'Landsat Collection 2 Level-2 reflectance, temperature and quality bands.',
  lcp: 'FARSITE landscape raster layers.',
  leveller: 'Leveller terrain surfaces.',
  lext: 'Olympus LEXT microscopy.',
  lif: 'Leica LIF.',
  lsm: 'Zeiss LSM.',
  mar345: 'MAR345.',
  marccd: 'MAR CCD detector frames.',
  mat: 'MATLAB v7.3.',
  mat5: 'MATLAB Level 5.',
  mdt: 'NT-MDT scanning probe data.',
  metropro: 'Zygo MetroPro DAT.',
  mgh: 'FreeSurfer MGH / MGZ.',
  mi: 'Molecular Imaging scanning probe measurements.',
  mib: 'Quantum Detectors Merlin MIB.',
  'micro-manager': 'Micro-Manager multipage TIFF.',
  minc1: 'NetCDF-backed MINC volumes.',
  minc2: 'MINC2.',
  mirax: 'MIRAX MRXS.',
  mpa: 'Multi-parameter acquisition histogram.',
  n5: 'N5.',
  'nanonis-3ds': 'Nanonis 3DS.',
  nanoscope: 'Bruker NanoScope raw images.',
  nd2: 'Nikon ND2.',
  ndpi: 'Hamamatsu NDPI.',
  neuroglancer: 'Neuroglancer precomputed.',
  'nexrad-level2': 'NEXRAD Level II.',
  nexus: 'NeXus NXdata.',
  nid: 'Nanosurf NID.',
  nitf: 'National Imagery Transmission Format images.',
  npz: 'NumPy NPZ.',
  ntv2: 'NTv2 horizontal grid shifts in both byte orders.',
  'nwt-grc': 'Northwood classified grids.',
  'nwt-grd': 'Northwood numeric grids.',
  'odim-h5': 'ODIM_H5 radar.',
  oir: 'Olympus OIR.',
  opd: 'Wyko optical profiler maps.',
  opdx: 'Dektak OPDx profilometry.',
  opendx: 'OpenDX.',
  'panta-rhei': 'Panta Rhei electron microscopy archives.',
  'par-rec': 'Philips PAR + REC.',
  pcidsk: 'PCI Geomatics raster segments and tiles.',
  pcraster: 'PCRaster drainage maps.',
  pds3: 'NASA PDS3.',
  pds4: 'NASA PDS4.',
  'philips-tiff': 'Philips TIFF.',
  plu: 'Sensofar PLU optical surface measurements.',
  plux: 'Sensofar PLUX surface archives.',
  ptu: 'PicoQuant PTU.',
  rmf: 'Raster Matrix Format maps and elevations.',
  scanimage: 'ScanImage TIFF.',
  scn: 'Leica SCN.',
  sdf: 'Surface Data File height fields.',
  sdt: 'Becker & Hickl SDT.',
  segy: 'SEG-Y.',
  semper: 'SEMPER UNF microscopy images and spectra.',
  sentinel1: 'Sentinel-1 SAFE products and IW annotation and measurement pairs.',
  sentinel2: 'Sentinel-2 Level-2A spectral, atmospheric and quality layers.',
  sfrm: 'Bruker SFRM.',
  sif: 'Andor SIF.',
  smv: 'ADSC SMV.',
  spe: 'Princeton Instruments SPE 3.',
  spx: 'Bruker SPX X-ray spectra.',
  surfer: 'Golden Software Surfer ASCII and binary grids.',
  terragen: 'Terragen floating-point elevations.',
  trivista: 'TriVista spectroscopy and line scans.',
  tvips: 'TVIPS electron microscopy frame sequences.',
  usgsdem: 'USGS DEM elevation profiles.',
  ventana: 'Ventana BIF.',
  vicar: 'VICAR.',
  vk: 'Keyence VK laser microscopy across generations.',
  vti: 'VTK XML ImageData.',
  wdf: 'Renishaw WiRE WDF.',
  xisf: 'XISF.',
  xsf: 'XCrySDen XSF.',
  zarr: 'Zarr.',
  zspy: 'HyperSpy ZSpy.',
  'aperio-svs': 'Aperio pyramidal whole-slide microscopy images.',
  avif: 'AV1 Image File Format still images and metadata.',
  blockfile: 'NanoMegas ASTAR microscopy block data.',
  bmp: 'Windows and OS/2 bitmap variants, palettes, masks, and RLE.',
  cbf: 'Crystallographic Binary Format detector arrays.',
  dicom: 'Medical images and metadata in DICOM datasets.',
  'digital-surf': 'Digital Surf surface-metrology measurements.',
  dm3: 'Gatan DigitalMicrograph 3 microscopy data.',
  dm4: 'Gatan DigitalMicrograph 4 microscopy data.',
  emsa: 'EMSA/MAS spectroscopy text data.',
  envi: 'ENVI scientific raster headers with binary payloads.',
  'esri-ascii-grid': 'Text-based geospatial elevation or raster grids.',
  fits: 'Astronomy images and arrays in FITS containers.',
  'geo-envi': 'Georeferenced ENVI rasters in BIL, BIP, or BSQ layout.',
  geotiff: 'TIFF rasters with CRS and affine geospatial metadata.',
  geozarr: 'Chunked geospatial arrays stored as Zarr trees.',
  gif: 'Palette images and animation using GIF/LZW.',
  gsf: 'Gwyddion Simple Field surface data.',
  heic: 'HEIF/HEIC image containers and Apple image samples.',
  ico: 'Windows icon containers with bitmap or PNG images.',
  'image-world-file': 'Ordinary images paired with affine world files.',
  jp2: 'JPEG 2000 images in JP2 containers.',
  jpeg: 'Baseline, progressive, metadata-rich, and color JPEG images.',
  'jpeg-xl': 'JPEG XL images and JPEG reconstruction streams.',
  'meta-image': 'MetaImage headers with embedded or detached arrays.',
  mrc: 'MRC/CCP4 microscopy volumes and maps.',
  'nanonis-sxm': 'Nanonis scanning-probe microscopy measurements.',
  'ncem-emd': 'NCEM electron-microscopy data in HDF5.',
  'netcdf-4': 'Grouped HDF5-backed NetCDF-4 datasets.',
  'netcdf-cf': 'NetCDF datasets using Climate and Forecast metadata.',
  'netcdf-classic': 'Classic NetCDF multidimensional arrays.',
  nifti: 'NIfTI-1 and NIfTI-2 neuroimaging volumes.',
  npy: 'NumPy array files with explicit shape and dtype.',
  nrrd: 'Nearly Raw Raster Data images and volumes.',
  'ome-tiff': 'OME-XML microscopy metadata embedded in TIFF.',
  'ome-zarr': 'OME-NGFF multiscale microscopy stored as Zarr trees.',
  pam: 'Netpbm arbitrary maps, including alpha channels.',
  pbm: 'Netpbm monochrome bitmap images.',
  pfm: 'Portable floating-point maps in either byte order.',
  pgm: 'Netpbm grayscale images.',
  png: 'Lossless portable images, palettes, alpha, and animation.',
  ppm: 'Netpbm RGB images.',
  qoi: 'Quite OK Image streams and bounded parser failures.',
  'radiance-hdr': 'RGBE high-dynamic-range images.',
  rpl: 'Raw Parameter List headers paired with scientific arrays.',
  'srtm-hgt': 'SRTM elevation tiles encoded as signed big-endian samples.',
  tga: 'Truevision TGA raster images.',
  'tia-emi': 'FEI/TIA metadata paired with SER microscopy data.',
  'tia-ser': 'FEI/TIA SER microscopy images and spectra.',
  tiff: 'Tagged Image File Format strips, compression, and sample layouts.',
  'velox-emd': 'Thermo Fisher Velox electron-microscopy containers.',
  webp: 'Lossy, lossless, alpha, and animated WebP images.',
  x3p: 'OpenGPS XML plus binary surface-metrology archives.',
};

function stableJson(value: unknown): string {
  return `${JSON.stringify(value, null, 2)}\n`;
}

function countBy(
  cases: CorpusCase[],
  key: (corpusCase: CorpusCase) => string[],
): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const corpusCase of cases) {
    for (const value of key(corpusCase)) counts[value] = (counts[value] ?? 0) + 1;
  }
  return Object.fromEntries(Object.entries(counts).sort(([a], [b]) => a.localeCompare(b)));
}

function featureValues(corpusCase: CorpusCase, prefix: string): string[] {
  return corpusCase.coverage.features
    .filter((feature) => feature.startsWith(prefix))
    .map((feature) => feature.slice(prefix.length));
}

export function buildCoverage(catalog: Catalog): Record<string, unknown> {
  const cases = catalog.cases;
  const assets = cases.flatMap((c) => c.assets);
  const external = assets.filter((a) => a.storage === 'external');
  const research = cases.filter((c) => c.domain === 'scientific' || c.domain === 'geo');
  const verified = cases.filter((c) => c.expected.comparison.method === 'regions');
  const regions = verified.flatMap((c) =>
    c.expected.comparison.method === 'regions' ? c.expected.comparison.regions : [],
  );
  const measured = new Set(verified.map((c) => c.format.family));
  return {
    schemaVersion: 1,
    totalCases: cases.length,
    families: new Set(cases.map((c) => c.format.family)).size,
    research: {
      cases: research.length,
      families: new Set(research.map((c) => c.format.family)).size,
    },
    uniqueStorage: {
      inGit: uniqueSize(assets.filter((a) => a.storage !== 'external')),
      externalMembers: uniqueSize(external),
      externalDownloads: uniqueSize(external.map((a) => a.archive ?? a)),
    },
    numerical: {
      cases: verified.length,
      families: measured.size,
      regions: regions.length,
      series: regions.filter((r) => r.selection.displayAxes.length === 1).length,
      calibrated: regions.filter((r) => r.axes?.some((a) => a.step !== undefined)).length,
      transforms: regions.filter((r) => r.pixelToWorld).length,
      masks: regions.filter((r) => r.validMask).length,
      reductions: regions.filter((r) => r.reduction).length,
      peakRatios: regions.filter((r) => r.peakRatio).length,
      unavailableWindows: regions.filter((r) => r.unavailableWindow).length,
      missingResearchFamilies: [
        ...new Set(research.map((c) => c.format.family).filter((f) => !measured.has(f))),
      ].sort(),
    },
    dimensions: {
      discipline: countBy(cases, (c) => featureValues(c, 'discipline.')),
      comparison: countBy(cases, (c) => [c.expected.comparison.method]),
      numericalEvidence: countBy(verified, (c) =>
        featureValues(c, 'oracle.').filter((k) => k !== 'region'),
      ),
      numericalCasesByFamily: countBy(verified, (c) => [c.format.family]),
      formatFamily: countBy(cases, (item) => [item.format.family]),
      dialect: countBy(cases, (item) => [item.format.dialect ?? 'unspecified']),
      layoutType: countBy(cases, (item) => [item.layout.kind]),
      classification: countBy(cases, (item) => [item.expected.classification]),
      certification: countBy(cases, (item) => [item.certification.status]),
      bitDepth: countBy(cases, (item) => featureValues(item, 'image.bit-depth.')),
      sampleType: countBy(cases, (item) => featureValues(item, 'image.sample.')),
      colorModel: countBy(cases, (item) => featureValues(item, 'image.color.')),
      compression: countBy(cases, (item) => featureValues(item, 'compression.')),
      endianness: countBy(cases, (item) => featureValues(item, 'endian.')),
      frameCount: countBy(cases, (item) => featureValues(item, 'frames.')),
      dimensionalityAndAxes: countBy(cases, (item) => featureValues(item, 'axes.')),
      tiling: countBy(cases, (item) => featureValues(item, 'tiling.')),
      pyramids: countBy(cases, (item) => featureValues(item, 'pyramids.')),
      companionFiles: countBy(cases, (item) =>
        item.layout.kind === 'companion-set' ? ['yes'] : ['no'],
      ),
      directoryTrees: countBy(cases, (item) =>
        item.layout.kind === 'directory-tree' ? ['yes'] : ['no'],
      ),
      httpRange: countBy(cases, (item) =>
        item.coverage.features.includes('http.range') ? ['yes'] : ['no'],
      ),
      pureJsImageRegistration: countBy(cases, (item) => featureValues(item, 'purejsimage.reader.')),
    },
  };
}

function coverageMarkdown(coverage: Record<string, unknown>): string {
  const dimensions = coverage.dimensions as Record<string, Record<string, number>>;
  const lines = ['# Corpus coverage', '', `Total cases: ${String(coverage.totalCases)}`, ''];
  for (const [dimension, values] of Object.entries(dimensions)) {
    lines.push(`## ${dimension}`, '', '| Value | Cases |', '| --- | ---: |');
    for (const [value, count] of Object.entries(values)) lines.push(`| ${value} | ${count} |`);
    lines.push('');
  }
  return lines.join('\n');
}

function notice(catalog: Catalog): string {
  const groups = new Map<string, { evidence: string; attribution: Set<string>; cases: string[] }>();
  for (const corpusCase of catalog.cases) {
    const key = `${corpusCase.rights.licenseName}\n${corpusCase.rights.evidenceUrl}`;
    const group = groups.get(key) ?? {
      evidence: corpusCase.rights.evidenceUrl,
      attribution: new Set<string>(),
      cases: [],
    };
    if (corpusCase.rights.attribution) group.attribution.add(corpusCase.rights.attribution);
    group.cases.push(corpusCase.id);
    groups.set(key, group);
  }
  const lines = [
    '# NOTICE',
    '',
    'This file is generated from case-level rights records. It is evidence, not legal advice.',
    '',
  ];
  for (const [license, group] of [...groups].sort(([a], [b]) => a.localeCompare(b))) {
    lines.push(`## ${license.split('\n')[0]}`, '', `Evidence: ${group.evidence}`, '');
    if (group.attribution.size > 0) {
      lines.push('Attribution:', '');
      for (const value of [...group.attribution].sort()) lines.push(`- ${value}`);
      lines.push('');
    }
    lines.push('Cases:', '');
    for (const id of group.cases.sort()) lines.push(`- ${id}`);
    lines.push('');
  }
  return lines.join('\n');
}

function joinedValues(values: Iterable<string>): string {
  return [...new Set(values)].sort().join(', ');
}

export function formatInventoryTable(catalog: Catalog): string {
  const undescribed = catalog.formats.filter((format) => FORMAT_DESCRIPTIONS[format] === undefined);
  const staleDescriptions = Object.keys(FORMAT_DESCRIPTIONS).filter(
    (format) => !catalog.formats.includes(format),
  );
  if (undescribed.length > 0 || staleDescriptions.length > 0) {
    throw new Error(
      `Format descriptions do not match the taxonomy: missing=${undescribed.join(',') || 'none'} stale=${staleDescriptions.join(',') || 'none'}`,
    );
  }

  const lines = [
    '| Format | What it exercises | Cases | Files | 📦 Local | ☁️ External | Domains | Layouts |',
    '| --- | --- | ---: | ---: | ---: | ---: | --- | --- |',
  ];
  let totalFiles = 0;
  let totalLocal = 0;
  let totalExternal = 0;
  for (const format of catalog.formats) {
    const cases = catalog.cases.filter((corpusCase) => corpusCase.format.family === format);
    const assets = cases.flatMap((corpusCase) => corpusCase.assets);
    const local = assets.filter((asset) => asset.storage !== 'external').length;
    const external = assets.length - local;
    totalFiles += assets.length;
    totalLocal += local;
    totalExternal += external;
    lines.push(
      `| **\`${format}\`** | ${FORMAT_DESCRIPTIONS[format]} | ${cases.length} | ${assets.length} | ${local} | ${external} | ${joinedValues(cases.map((item) => item.domain))} | ${joinedValues(cases.map((item) => item.layout.kind))} |`,
    );
  }
  lines.push(
    `| **Total: ${catalog.formats.length} formats** | Logical files, including shared references | **${catalog.cases.length}** | **${totalFiles}** | **${totalLocal}** | **${totalExternal}** | — | — |`,
  );
  return lines.join('\n');
}

export function renderReadme(template: string, catalog: Catalog): string {
  const replacements = new Map([
    [README_FORMAT_TABLE_TOKEN, formatInventoryTable(catalog)],
    [README_CASE_COUNT_TOKEN, String(catalog.cases.length)],
    [README_FORMAT_COUNT_TOKEN, String(catalog.formats.length)],
  ]);
  let readme = template;
  for (const [token, value] of replacements) {
    const parts = readme.split(token);
    if (parts.length !== 2) {
      throw new Error(`README.template.md must contain exactly one ${token}`);
    }
    readme = `${parts[0]}${value}${parts[1]}`;
  }
  return readme;
}

export function generatedFiles(catalog: Catalog): Record<string, string> {
  const catalogDocument = {
    schemaVersion: 1,
    sources: catalog.sources,
    cases: catalog.cases,
    collections: catalog.collections,
    taxonomy: { features: catalog.features, formats: catalog.formats },
  };
  const checksums = new Map<string, string>();
  for (const corpusCase of catalog.cases) {
    for (const asset of corpusCase.assets) {
      if (asset.storage !== 'external')
        checksums.set(
          asset.sha256,
          `assets/vendored/sha256/${asset.sha256.slice(0, 2)}/${asset.sha256}`,
        );
    }
  }
  const coverage = buildCoverage(catalog);
  return {
    'catalog.json': stableJson(catalogDocument),
    'cases.jsonl': `${catalog.cases.map((item) => JSON.stringify(item)).join('\n')}\n`,
    'checksums.sha256': `${[...checksums]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([hash, path]) => `${hash}  ${path}`)
      .join('\n')}\n`,
    'NOTICE.md': notice(catalog),
    'coverage.json': stableJson(coverage),
    'preservation.json': stableJson(preservation(catalog)),
    'coverage.md': coverageMarkdown(coverage),
  };
}

export async function buildIndexes(root = fromRoot(), check = false): Promise<void> {
  const catalog = await loadCatalog(root);
  const files = generatedFiles(catalog);
  for (const [name, content] of Object.entries(files)) {
    const path = join(root, 'generated', name);
    if (check) {
      let existing = '';
      try {
        existing = await readFile(path, 'utf8');
      } catch {
        // A missing generated file is reported as a difference below.
      }
      if (existing !== content) throw new Error(`Generated file is stale: generated/${name}`);
    } else {
      await writeFile(path, content);
    }
  }
  const readmePath = join(root, 'README.md');
  const readme = renderReadme(await readFile(join(root, 'README.template.md'), 'utf8'), catalog);
  if (check) {
    let existing = '';
    try {
      existing = await readFile(readmePath, 'utf8');
    } catch {
      // A missing generated README is reported as a difference below.
    }
    if (existing !== readme) throw new Error('Generated file is stale: README.md');
  } else {
    await writeFile(readmePath, readme);
  }
}

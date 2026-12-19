<!-- Generated from README.template.md and the catalog by `npm run corpus -- build-index`. -->

<div align="center">

<h1>
  <a href="https://purejsimage.com/">
    <picture>
      <source media="(prefers-reduced-motion: reduce) and (prefers-color-scheme: dark)" srcset="docs/assets/purejsimage-accent-for-dark-1024.png">
      <source media="(prefers-reduced-motion: reduce)" srcset="docs/assets/purejsimage-accent-for-light-1024.png">
      <source media="(prefers-color-scheme: dark)" srcset="docs/assets/purejsimage-accent-for-dark-1024.gif">
      <img src="docs/assets/purejsimage-accent-for-light-1024.gif" width="510" alt="PureJsImage">
    </picture>
  </a>
  <br>Image test corpus
</h1>

<p><strong>Reproducible tests for image codecs, scientific instruments and geospatial rasters</strong></p>

<p>
  <a href="https://github.com/PureJsImage/PureJsImage-corpus/actions/workflows/ci.yml"><img alt="CI status" src="https://img.shields.io/github/actions/workflow/status/PureJsImage/PureJsImage-corpus/ci.yml?branch=main&amp;logo=githubactions&amp;logoColor=white&amp;label=CI&amp;labelColor=262a3e"></a>
  <a href="#format-table"><img alt="Logical datasets" src="https://img.shields.io/badge/datasets-711-d52677?labelColor=262a3e"></a>
  <a href="generated/coverage.md"><img alt="Format families" src="https://img.shields.io/badge/format_families-187-0866cd?labelColor=262a3e"></a>
  <a href="LICENSE"><img alt="Code license MIT" src="https://img.shields.io/badge/code_license-MIT-6b57e8?labelColor=262a3e"></a>
</p>

<p>
  <a href="#quick-start"><strong>Quick start</strong></a> ·
  <a href="#format-table">Formats</a> ·
  <a href="docs/SCIENTIFIC.md">Scientific results</a> ·
  <a href="docs/ADDING_CASES.md">Add a case</a> ·
  <a href="https://github.com/a-r-d/PureJsImage">PureJsImage</a> ·
  <a href="https://github.com/PureJsImage/PureJsImage-LabViewer">LabViewer</a>
</p>

</div>

Use the corpus to check whether an image reader opens a file, returns the
right samples and preserves their scientific meaning. A case can be a JPEG,
a volume with a separate header, a Zarr directory or a whole slide. Negative
cases specify how a reader should reject a damaged input.

The [scientific and geospatial collections](#scientific-collections) have an
independent numerical reference for every dataset. A comparison covers the
selected samples, axes and metadata. Other planes or resolutions can still
behave differently. See the [measurement recipes](docs/ORACLES.md),
[coverage report](generated/coverage.md) and [preservation plan](docs/PRESERVATION.md).
The [download inventory](generated/preservation.json) counts each archive once.

## What a test case contains

A **case** is one thing a reader opens. It may use one file or a group of related files.

| Every case records | Why it matters |
| --- | --- |
| Exact file sizes and SHA-256 hashes | Tests always use the bytes that were reviewed. |
| Original source and pinned revision | A result can be traced back to where the file came from. |
| License and redistribution decision | The repository only ships files it is allowed to ship. |
| Privacy review | Medical or human-derived data is not included casually. |
| Certification status and evidence | Generator review is kept distinct from independent conformance evidence. |
| Expected result | Valid files should open; broken files should fail cleanly. |
| Time, memory, frame, and pixel limits | A small hostile file cannot consume unlimited resources. |

| File type | Where the bytes come from |
| --- | --- |
| `vendored` | Reviewed source bytes stored in this repository by content hash. |
| `generated` | Reproducible fixtures built from a checked-in recipe. |
| `external` | Downloaded when needed, then checked against its recorded size and SHA-256. |

Downloaded files are cached under `.cache/blobs/sha256/`. Ready-to-open case layouts are assembled
under `.cache/materialized/`. Git LFS is not required.

## Quick start

Use Node.js 22 or newer. The checks use local fixtures and need no data downloads.

```sh
git clone https://github.com/PureJsImage/PureJsImage-corpus.git
cd PureJsImage-corpus
npm ci
npm run check
npm run corpus -- inspect scientific/nrrd/float32-gzip-be
```

The last command shows a compressed, big-endian volume. The expected first
sample is 5.25 and the slice spacing is 4 mm. The `smoke` and `numeric-smoke`
collections each have a 25 MiB budget. To compare samples with a reader,
follow [Test PureJsImage](#test-purejsimage).

| Command | What it does |
| --- | --- |
| `npm run corpus -- list` | List every case. Add `--format dm4` to filter by format. |
| `npm run corpus -- inspect <case-id>` | Show the files, source, rights, limits, and expectations for one case. |
| `npm run corpus -- sync --collection scientific-small` | Download and verify the external files used by a collection. |
| `npm run corpus -- sync --case scientific/aperio-svs/cmu-small-region` | Download and verify one case. |
| `npm run corpus -- serve --collection smoke --port 8787` | Serve cases locally with GET, HEAD, ETags, CORS, and byte ranges. |

## Scientific collections

| Collection | Purpose |
| --- | --- |
| `numeric-smoke` | Check local datasets including NPY storage order, NRRD spacing, ENVI layouts, ND2 positions and EBSD phase columns. |
| `extended-science` | Run all scientific and geospatial cases, including unsupported profiles. |
| `oracle-replay` | Replay local Python measurements after sync. |
| [`verified-measurements`](docs/ORACLES.md#verified-scientific-measurements) | Check native stage order, physical windows and raw signals without an assigned calibration. |
| `published-regions` | Compare independently measured selections from the pinned scientific references. |
| `science-benchmarks` | Read bounded regions in large datasets. |
| [`satellite-acquisitions`](docs/ORACLES.md#satellite-acquisitions) | Check Sentinel-1 radar, Sentinel-2 and Landsat 4/5/7/9 optical measurements, MODIS vegetation indices, Sentinel-3 and VIIRS surface temperature and GOES brightness temperature. |
| `large-range` | Check the local server from a browser at `/range-check`. |

Choose a discipline with `science-microscopy`, `science-diffraction`,
`science-spectroscopy`, `science-surfaces`, `science-medical`, `science-astronomy`,
`science-planetary`, `science-geo`, `science-weather`, `science-earth`,
`science-chemistry`, `science-cameras` or `science-arrays`.

Review privacy and storage requirements before syncing collections. The complete
catalog needs over 10 GB of downloads plus space for extraction and materialization.
The EIGER acquisition uses the system `bzip2` program during sync. Offline CI
needs neither Python nor bzip2.

## Test PureJsImage

Build a sibling [PureJsImage checkout](https://github.com/PureJsImage/PureJsImage)
with `npm ci` and `npm run build` there. From the corpus root, first check
one offline case. Then run the offline numerical collection. Supply
`--library <path>` if the built checkout is outside `../PureJsImage`.

```sh
npm run report:purejsimage -- --case scientific/nrrd/float32-gzip-be --offline
npm run report:purejsimage -- --collection numeric-smoke --offline
```

The command writes detailed Markdown and JSON plus a compact `.summary.json`
under `reports/purejsimage/`. Keep detailed output local because it can include
reader metadata. The compact report omits raw document metadata and messages.
Each case runs in its own process with the limits recorded in the catalog. The report identifies the exact library
build and hashes the built `dist/` directory.

| Verdict | Meaning |
| --- | --- |
| `pass` | Every declared operation ran and matched its structural, metadata, exact-hash, or rejection contract. |
| `fail` | A declared operation did not run, an expectation differed, or rejection did not match its contract. |
| `unsupported` | The tested library does not claim to handle this valid format or operation. |
| `timeout` | The case exceeded its time limit. |
| `crash` | The isolated worker exited without a usable result. |
| `unavailable` | A required file could not be found or did not match its recorded bytes. |

Ordinary images decode every frame. Scientific and geospatial cases check
windows or one-dimensional series. Cases that also require `full-decode` must
read the available planes, series or primary grids within their limits. Tagged
scientific cases select the named reader so a generic container cannot silently
satisfy a specialist test. An untagged case may use a generic reader. Inspect
the recorded implementation when interpreting a pass. Add `--jobs 4` to run
up to four isolated workers. The default is one.

The [compatibility report](docs/SCIENTIFIC.md#pinned-compatibility-results)
links each run to its library revision. Cases marked `geo.pixel-space` check
native arrays without assuming an affine grid. See the
[comparison rules](docs/ORACLES.md#scientific-regions) for coordinate vectors,
no-data checks and masks.

```sh
npm run report:purejsimage -- --offline
npm run report:purejsimage -- --collection smoke --offline
npm run report:purejsimage -- --collection purejsimage-0-17-smoke --offline
npm run report:purejsimage -- --case ordinary/qoi/rgba-2x2 --offline
```

The full command reports failures, timeouts, crashes and missing files with
a nonzero exit code after writing the reports. The full offline run requires a populated cache. The 0.17 smoke command above
reports three ENVI transform failures on the pinned package. CI checks the
[complete 0.17 baseline](expectations/purejsimage/README.md) including those
discrepancies and all output digests.

## Format table

This table is rebuilt from the catalog by `npm run corpus -- build-index`. “Files” counts every file
reference, including companions and objects inside directory formats. Local files are vendored or
generated; external files are checksum-checked downloads.

| Format | What it exercises | Cases | Files | 📦 Local | ☁️ External | Domains | Layouts |
| --- | --- | ---: | ---: | ---: | ---: | --- | --- |
| **`afni`** | AFNI HEAD + BRIK. | 2 | 4 | 0 | 4 | scientific | companion-set |
| **`al3d`** | Alicona 3D surface heights. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`aperio-svs`** | Aperio pyramidal whole-slide microscopy images. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`arina`** | Dectris ARINA master and detector frames. | 1 | 2 | 0 | 2 | scientific | companion-set |
| **`asdf`** | ASDF. | 6 | 7 | 0 | 7 | scientific | companion-set, single-file |
| **`astro-zarr`** | Astronomy Zarr. | 2 | 44 | 0 | 44 | scientific | directory-tree |
| **`avif`** | AV1 Image File Format still images and metadata. | 1 | 1 | 0 | 1 | ordinary | single-file |
| **`bag`** | Bathymetric Attributed Grid depths and uncertainty. | 4 | 4 | 0 | 4 | geo | single-file |
| **`bcf`** | Bruker BCF. | 8 | 8 | 0 | 8 | scientific | single-file |
| **`bcrf`** | Floating-point BCR surface maps. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`bdv`** | BigDataViewer HDF5. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`blockfile`** | NanoMegas ASTAR microscopy block data. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`bmp`** | Windows and OS/2 bitmap variants, palettes, masks, and RLE. | 14 | 14 | 0 | 14 | ordinary | single-file |
| **`bsb`** | BSB nautical charts with indexed colors. | 3 | 3 | 0 | 3 | geo | single-file |
| **`byn`** | Canadian geoid grids. | 1 | 1 | 0 | 1 | geo | single-file |
| **`cbf`** | Crystallographic Binary Format detector arrays. | 2 | 2 | 1 | 1 | scientific | single-file |
| **`chgcar`** | VASP CHGCAR. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`czi`** | Zeiss CZI. | 3 | 3 | 0 | 3 | scientific | single-file |
| **`datx`** | Zygo DATX surface metrology. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`delmic`** | Delmic SPARC cathodoluminescence acquisitions. | 14 | 14 | 0 | 14 | scientific | single-file |
| **`dicom`** | Medical images and metadata in DICOM datasets. | 6 | 12 | 0 | 12 | scientific | companion-set, single-file |
| **`digital-surf`** | Digital Surf surface-metrology measurements. | 12 | 12 | 0 | 12 | scientific | single-file |
| **`dm3`** | Gatan DigitalMicrograph 3 microscopy data. | 27 | 27 | 0 | 27 | scientific | single-file |
| **`dm4`** | Gatan DigitalMicrograph 4 microscopy data. | 30 | 30 | 0 | 30 | scientific | single-file |
| **`dsn6`** | DSN6 / BRIX. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`dted`** | Digital Terrain Elevation Data profiles. | 2 | 2 | 0 | 2 | geo | single-file |
| **`dv`** | DeltaVision DV. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`ebsd-text`** | ANG/CTF orientation map. | 1 | 1 | 1 | 0 | scientific | single-file |
| **`ebsp`** | Oxford EBSP. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`edf`** | ESRF EDF. | 12 | 12 | 0 | 12 | scientific | single-file |
| **`eer`** | Cryo-EM EER. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`ehdr`** | ESRI labeled binary rasters and detached headers. | 2 | 5 | 0 | 5 | geo | companion-set |
| **`eiger`** | EIGER NXmx. | 1 | 2 | 0 | 2 | scientific | companion-set |
| **`elid`** | Phenom ELID electron microscopy data. | 5 | 5 | 0 | 5 | scientific | single-file |
| **`empad`** | EMPAD XML + RAW. | 1 | 2 | 0 | 2 | scientific | companion-set |
| **`emsa`** | EMSA/MAS spectroscopy text data. | 9 | 9 | 0 | 9 | scientific | single-file |
| **`envi`** | ENVI scientific raster headers with binary payloads. | 5 | 10 | 10 | 0 | scientific | companion-set |
| **`ers`** | ER Mapper raster headers and binary arrays. | 2 | 4 | 0 | 4 | geo | companion-set |
| **`esri-ascii-grid`** | Text-based geospatial elevation or raster grids. | 7 | 8 | 1 | 7 | geo | companion-set, single-file |
| **`evt3`** | Prophesee EVT3. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`fit2d`** | Fit2D diffraction arrays. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`fit2d-mask`** | Fit2D detector mask bits. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`fits`** | Astronomy images and arrays in FITS containers. | 20 | 20 | 1 | 19 | scientific | single-file |
| **`flir`** | FLIR radiometric JPEG. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`frt`** | FRT surface topography. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`gaussian-cube`** | Gaussian Cube. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`ge-detector`** | GE flat panel detector exposures. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`geo-envi`** | Georeferenced ENVI rasters in BIL, BIP, or BSQ layout. | 9 | 18 | 6 | 12 | geo | companion-set |
| **`geotiff`** | TIFF rasters with CRS and affine geospatial metadata. | 21 | 22 | 1 | 21 | geo | companion-set, single-file |
| **`geozarr`** | Chunked geospatial arrays stored as Zarr trees. | 5 | 99 | 4 | 95 | geo, negative | directory-tree |
| **`gif`** | Palette images and animation using GIF/LZW. | 2 | 2 | 0 | 2 | ordinary | single-file |
| **`grass-ascii`** | GRASS ASCII grid extents and values. | 1 | 1 | 0 | 1 | geo | single-file |
| **`grib1`** | GRIB edition 1 meteorological grids. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`grib2`** | GRIB2. | 16 | 16 | 0 | 16 | scientific | single-file |
| **`gsc`** | GSC binary grids. | 1 | 1 | 0 | 1 | geo | single-file |
| **`gsf`** | Gwyddion Simple Field surface data. | 1 | 1 | 1 | 0 | scientific | single-file |
| **`gtx`** | NOAA vertical datum shift grids. | 1 | 1 | 0 | 1 | geo | single-file |
| **`gwy`** | Gwyddion GWY. | 3 | 3 | 0 | 3 | scientific | single-file |
| **`gxf`** | Geosoft Grid Exchange Format. | 2 | 2 | 0 | 2 | geo | single-file |
| **`h5oina`** | Oxford H5OINA. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`hamamatsu-img`** | Hamamatsu streak camera IMG data. | 5 | 5 | 0 | 5 | scientific | single-file |
| **`hdf5`** | HDF5. | 11 | 11 | 0 | 11 | scientific | single-file |
| **`heic`** | HEIF/HEIC image containers and Apple image samples. | 4 | 4 | 0 | 4 | ordinary | single-file |
| **`hfa`** | Erdas Imagine hierarchical raster files. | 5 | 5 | 0 | 5 | geo | single-file |
| **`hspy`** | HyperSpy HSpy. | 9 | 9 | 1 | 8 | scientific | single-file |
| **`ico`** | Windows icon containers with bitmap or PNG images. | 1 | 1 | 1 | 0 | ordinary | single-file |
| **`igor-binary-wave`** | Igor Binary Wave v5. | 5 | 5 | 0 | 5 | scientific | single-file |
| **`image-world-file`** | Ordinary images paired with affine world files. | 3 | 6 | 6 | 0 | geo, negative | companion-set |
| **`ims`** | Imaris IMS. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`imzml`** | imzML + IBD. | 2 | 4 | 0 | 4 | scientific | companion-set |
| **`iris`** | Vaisala IRIS radar data. | 1 | 1 | 0 | 1 | geo | single-file |
| **`isg`** | International Service for the Geoid grids. | 1 | 1 | 0 | 1 | geo | single-file |
| **`isis3`** | USGS ISIS3. | 2 | 3 | 0 | 3 | scientific | companion-set, single-file |
| **`jdem`** | Japanese digital elevation model. | 1 | 1 | 0 | 1 | geo | single-file |
| **`jobin-yvon`** | HORIBA Jobin Yvon Raman XML spectra and maps. | 9 | 9 | 0 | 9 | scientific | single-file |
| **`jp2`** | JPEG 2000 images in JP2 containers. | 1 | 1 | 0 | 1 | ordinary | single-file |
| **`jpeg`** | Baseline, progressive, metadata-rich, and color JPEG images. | 11 | 11 | 0 | 11 | ordinary | single-file |
| **`jpeg-xl`** | JPEG XL images and JPEG reconstruction streams. | 1 | 1 | 0 | 1 | ordinary | single-file |
| **`jpk`** | JPK image TIFF. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`kcd`** | KappaCCD detector frames. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`lan`** | Erdas LAN packed and byte imagery. | 2 | 2 | 0 | 2 | geo | single-file |
| **`landsat`** | Landsat Collection 2 Level-2 reflectance, temperature and quality bands. | 4 | 47 | 0 | 47 | geo | companion-set |
| **`lcp`** | FARSITE landscape raster layers. | 1 | 1 | 0 | 1 | geo | single-file |
| **`leveller`** | Leveller terrain surfaces. | 1 | 1 | 0 | 1 | geo | single-file |
| **`lext`** | Olympus LEXT microscopy. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`lif`** | Leica LIF. | 3 | 3 | 0 | 3 | scientific | single-file |
| **`lsm`** | Zeiss LSM. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`mar345`** | MAR345. | 3 | 3 | 0 | 3 | scientific | single-file |
| **`marccd`** | MAR CCD detector frames. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`mat`** | MATLAB v7.3. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`mat5`** | MATLAB Level 5. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`mdt`** | NT-MDT scanning probe data. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`meta-image`** | MetaImage headers with embedded or detached arrays. | 3 | 5 | 5 | 0 | negative, scientific | companion-set |
| **`metropro`** | Zygo MetroPro DAT. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`mgh`** | FreeSurfer MGH / MGZ. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`mi`** | Molecular Imaging scanning probe measurements. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`mib`** | Quantum Detectors Merlin MIB. | 1 | 2 | 0 | 2 | scientific | companion-set |
| **`micro-manager`** | Micro-Manager multipage TIFF. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`minc1`** | NetCDF-backed MINC volumes. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`minc2`** | MINC2. | 3 | 3 | 0 | 3 | scientific | single-file |
| **`mirax`** | MIRAX MRXS. | 2 | 26 | 0 | 26 | scientific | directory-tree |
| **`mpa`** | Multi-parameter acquisition histogram. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`mrc`** | MRC/CCP4 microscopy volumes and maps. | 5 | 5 | 1 | 4 | scientific | single-file |
| **`n5`** | N5. | 2 | 10 | 0 | 10 | scientific | directory-tree |
| **`nanonis-3ds`** | Nanonis 3DS. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`nanonis-sxm`** | Nanonis scanning-probe microscopy measurements. | 3 | 3 | 1 | 2 | scientific | single-file |
| **`nanoscope`** | Bruker NanoScope raw images. | 6 | 6 | 0 | 6 | scientific | single-file |
| **`ncem-emd`** | NCEM electron-microscopy data in HDF5. | 11 | 11 | 0 | 11 | scientific | single-file |
| **`nd2`** | Nikon ND2. | 3 | 3 | 0 | 3 | scientific | single-file |
| **`ndpi`** | Hamamatsu NDPI. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`netcdf-4`** | Grouped HDF5-backed NetCDF-4 datasets. | 12 | 12 | 0 | 12 | geo, scientific | single-file |
| **`netcdf-cf`** | NetCDF datasets using Climate and Forecast metadata. | 1 | 1 | 1 | 0 | geo | single-file |
| **`netcdf-classic`** | Classic NetCDF multidimensional arrays. | 10 | 10 | 1 | 9 | geo | single-file |
| **`neuroglancer`** | Neuroglancer precomputed. | 1 | 7 | 0 | 7 | scientific | directory-tree |
| **`nexrad-level2`** | NEXRAD Level II. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`nexus`** | NeXus NXdata. | 6 | 6 | 0 | 6 | scientific | single-file |
| **`nid`** | Nanosurf NID. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`nifti`** | NIfTI-1 and NIfTI-2 neuroimaging volumes. | 7 | 7 | 2 | 5 | scientific | single-file |
| **`nitf`** | National Imagery Transmission Format images. | 5 | 5 | 0 | 5 | geo | single-file |
| **`npy`** | NumPy array files with explicit shape and dtype. | 19 | 19 | 17 | 2 | scientific | single-file |
| **`npz`** | NumPy NPZ. | 3 | 3 | 0 | 3 | scientific | single-file |
| **`nrrd`** | Nearly Raw Raster Data images and volumes. | 17 | 17 | 17 | 0 | scientific | single-file |
| **`ntv2`** | NTv2 horizontal grid shifts in both byte orders. | 2 | 2 | 0 | 2 | geo | single-file |
| **`nwt-grc`** | Northwood classified grids. | 1 | 2 | 0 | 2 | geo | companion-set |
| **`nwt-grd`** | Northwood numeric grids. | 1 | 2 | 0 | 2 | geo | companion-set |
| **`odim-h5`** | ODIM_H5 radar. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`oir`** | Olympus OIR. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`ome-tiff`** | OME-XML microscopy metadata embedded in TIFF. | 2 | 3 | 1 | 2 | scientific | companion-set, single-file |
| **`ome-zarr`** | OME-NGFF multiscale microscopy stored as Zarr trees. | 3 | 44 | 43 | 1 | scientific | directory-tree, single-file |
| **`opd`** | Wyko optical profiler maps. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`opdx`** | Dektak OPDx profilometry. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`opendx`** | OpenDX. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`pam`** | Netpbm arbitrary maps, including alpha channels. | 1 | 1 | 1 | 0 | ordinary | single-file |
| **`panta-rhei`** | Panta Rhei electron microscopy archives. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`par-rec`** | Philips PAR + REC. | 2 | 4 | 0 | 4 | scientific | companion-set |
| **`pbm`** | Netpbm monochrome bitmap images. | 2 | 2 | 1 | 1 | ordinary | single-file |
| **`pcidsk`** | PCI Geomatics raster segments and tiles. | 3 | 3 | 0 | 3 | geo | single-file |
| **`pcraster`** | PCRaster drainage maps. | 1 | 1 | 0 | 1 | geo | single-file |
| **`pds3`** | NASA PDS3. | 2 | 4 | 0 | 4 | scientific | companion-set |
| **`pds4`** | NASA PDS4. | 1 | 2 | 0 | 2 | scientific | companion-set |
| **`pfm`** | Portable floating-point maps in either byte order. | 2 | 2 | 2 | 0 | ordinary | single-file |
| **`pgm`** | Netpbm grayscale images. | 1 | 1 | 1 | 0 | ordinary | single-file |
| **`philips-tiff`** | Philips TIFF. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`plu`** | Sensofar PLU optical surface measurements. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`plux`** | Sensofar PLUX surface archives. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`png`** | Lossless portable images, palettes, alpha, and animation. | 3 | 3 | 0 | 3 | ordinary | single-file |
| **`ppm`** | Netpbm RGB images. | 1 | 1 | 1 | 0 | ordinary | single-file |
| **`ptu`** | PicoQuant PTU. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`qoi`** | Quite OK Image streams and bounded parser failures. | 8 | 8 | 8 | 0 | negative, ordinary | single-file |
| **`radiance-hdr`** | RGBE high-dynamic-range images. | 1 | 1 | 1 | 0 | ordinary | single-file |
| **`rmf`** | Raster Matrix Format maps and elevations. | 6 | 6 | 0 | 6 | geo | single-file |
| **`rpl`** | Raw Parameter List headers paired with scientific arrays. | 2 | 4 | 2 | 2 | scientific | companion-set |
| **`scanimage`** | ScanImage TIFF. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`scn`** | Leica SCN. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`sdf`** | Surface Data File height fields. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`sdt`** | Becker & Hickl SDT. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`segy`** | SEG-Y. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`semper`** | SEMPER UNF microscopy images and spectra. | 9 | 9 | 0 | 9 | scientific | single-file |
| **`sentinel1`** | Sentinel-1 SAFE products and IW annotation and measurement pairs. | 2 | 7 | 0 | 7 | scientific | companion-set, directory-tree |
| **`sentinel2`** | Sentinel-2 Level-2A spectral, atmospheric and quality layers. | 2 | 30 | 4 | 26 | geo | companion-set, directory-tree |
| **`sfrm`** | Bruker SFRM. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`sif`** | Andor SIF. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`smv`** | ADSC SMV. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`spe`** | Princeton Instruments SPE 3. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`spx`** | Bruker SPX X-ray spectra. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`srtm-hgt`** | SRTM elevation tiles encoded as signed big-endian samples. | 2 | 2 | 2 | 0 | geo, negative | single-file |
| **`surfer`** | Golden Software Surfer ASCII and binary grids. | 3 | 3 | 0 | 3 | geo | single-file |
| **`terragen`** | Terragen floating-point elevations. | 1 | 1 | 0 | 1 | geo | single-file |
| **`tga`** | Truevision TGA raster images. | 1 | 1 | 1 | 0 | ordinary | single-file |
| **`tia-emi`** | FEI/TIA metadata paired with SER microscopy data. | 1 | 2 | 0 | 2 | scientific | companion-set |
| **`tia-ser`** | FEI/TIA SER microscopy images and spectra. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`tiff`** | Tagged Image File Format strips, compression, and sample layouts. | 10 | 10 | 3 | 7 | negative, ordinary | single-file |
| **`trivista`** | TriVista spectroscopy and line scans. | 9 | 9 | 0 | 9 | scientific | single-file |
| **`tvips`** | TVIPS electron microscopy frame sequences. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`usgsdem`** | USGS DEM elevation profiles. | 1 | 1 | 0 | 1 | geo | single-file |
| **`velox-emd`** | Thermo Fisher Velox electron-microscopy containers. | 8 | 8 | 0 | 8 | scientific | archive, single-file |
| **`ventana`** | Ventana BIF. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`vicar`** | VICAR. | 14 | 14 | 0 | 14 | scientific | single-file |
| **`vk`** | Keyence VK laser microscopy across generations. | 3 | 3 | 0 | 3 | scientific | single-file |
| **`vti`** | VTK XML ImageData. | 2 | 2 | 0 | 2 | scientific | single-file |
| **`wdf`** | Renishaw WiRE WDF. | 13 | 13 | 0 | 13 | scientific | single-file |
| **`webp`** | Lossy, lossless, alpha, and animated WebP images. | 7 | 7 | 0 | 7 | ordinary | single-file |
| **`x3p`** | OpenGPS XML plus binary surface-metrology archives. | 6 | 6 | 1 | 5 | scientific | archive, single-file |
| **`xisf`** | XISF. | 4 | 4 | 0 | 4 | scientific | single-file |
| **`xsf`** | XCrySDen XSF. | 1 | 1 | 0 | 1 | scientific | single-file |
| **`zarr`** | Zarr. | 2 | 7 | 0 | 7 | scientific | directory-tree |
| **`zspy`** | HyperSpy ZSpy. | 4 | 4 | 0 | 4 | scientific | single-file |
| **Total: 187 formats** | Logical files, including shared references | **711** | **1060** | **151** | **909** | — | — |

## Use the catalog in another tool

Tools can read the JSON records under `catalog/` or the generated `generated/catalog.json` and
`generated/cases.jsonl`. The local server supports normal requests and HTTP byte ranges for testing
remote readers without changing the source files.

Passing a case only means the selected operation matched the recorded expectation. The separate
certification field says whether that expectation is merely generator-reviewed or supported by an
independent oracle, upstream conformance vector, or specification-derived evidence. A pass does not
mean PureJsImage supports every format in this repository. PureJsImage-specific results live
under [`expectations/purejsimage/`](expectations/purejsimage/); comparison rules are described in
[`docs/ORACLES.md`](docs/ORACLES.md).

## Rights and medical data

The MIT license covers this repository's code and documentation, not every image file. Each case
has its own license evidence and redistribution decision. Files with unclear rights stay external.
See [`ASSET-LICENSING.md`](ASSET-LICENSING.md) and [`docs/LICENSING.md`](docs/LICENSING.md).

Medical and human-derived files receive an explicit privacy review. Files with unresolved PHI,
identifying text, faces, or location data are not vendored merely because they are public.

## Contributing

Read [`docs/ADDING_CASES.md`](docs/ADDING_CASES.md) before adding data. A case is ready when its bytes,
source, license, privacy review, expected behavior, and resource limits are real and validation
passes:

```sh
npm run check
```

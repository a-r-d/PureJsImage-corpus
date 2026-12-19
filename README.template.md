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
  <a href="#format-table"><img alt="Logical datasets" src="https://img.shields.io/badge/datasets-{{CASE_COUNT}}-d52677?labelColor=262a3e"></a>
  <a href="generated/coverage.md"><img alt="Format families" src="https://img.shields.io/badge/format_families-{{FORMAT_COUNT}}-0866cd?labelColor=262a3e"></a>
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

{{FORMAT_TABLE}}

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

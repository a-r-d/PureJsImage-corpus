# Scientific coverage and next measurements

The catalog has 607 scientific and geospatial datasets in 168 format families.
Each has independent numerical evidence. The current catalog has 603 single-oracle
cases and four [cases with multiple oracles](ORACLES.md). The Zarr array, the
RPC-only GeoTIFF and the NITF 2DH image have pixel checks without a verified affine grid.
The table below records the original expansion.
Start with the 58 offline cases in `numeric-smoke`. For real acquisitions, pick a
discipline from the [collection list](../README.md#scientific-collections).
Review [privacy and rights](LICENSING.md) before downloading medical or slide
collections. The [preservation plan](PRESERVATION.md) prioritizes rare examples.

## Expansion from the initial catalog

| Measure | Before, a4ef57b | After, dc689ab |
| --- | ---: | ---: |
| Logical datasets, all domains | 117 | 682 |
| Format families, all domains | 53 | 185 |
| Scientific and geospatial datasets | 39 | 604 |
| Scientific and geospatial families | 34 | 166 |
| Sources | 37 | 91 |
| Scientific registry IDs with a case tag | 30 | 105 |
| Single-oracle cases | 0 | 604 |
| Generator-reviewed only | 51 | 26 |
| Uncertified | 66 | 52 |
| Unique fixture bytes in Git | 2,901,484 | 2,918,839 |
| Unique external download bytes | 40,236,416 | 9,477,989,176 |
| Unique external bytes after extraction | 40,236,416 | 9,674,978,030 |

Counts use the existing case taxonomy, including distinct scientific and geo
profiles where the catalog already separates them. One directory, stack or
companion set counts once. Format families include versions and specialized
containers. A registration tag describes a target. Ordinary images run through
the codec adapter. See the [coverage JSON](../generated/coverage.json) for
numerical gaps by family. Storage counts each SHA-256 once per category.
The 17,355 added Git fixture bytes are deterministic CC0 examples. The other
532 new cases use external data. No new third-party file is stored in Git.

The later [NGFF fixture revision](ORACLES.md#scientific-regions) adds 829 bytes
of generated metadata. Git now holds 93 distinct fixture objects totaling
2,919,668 bytes. Case counts, families and external storage are unchanged.

The [satellite acquisitions](ORACLES.md#satellite-acquisitions) add three cases,
two format families and 47 unique downloads. The catalog now has 685 cases
in 187 families from 94 sources. The external files take 10,736,745,306 bytes
to download and 10,955,872,275 bytes after extraction, counting each hash once.
The satellite cases add no fixture bytes to Git.

The [oracle instructions](ORACLES.md) separate 532 locally replayed cases from
75 published-reference cases. Across 168 families there are 708 selections,
including 52 one-dimensional series, 106 selections with linear calibration,
154 affine transforms, 100 validity masks and five spectral reductions. Of the
masks, 34 contain invalid pixels. The local script recreates the independent expectation.
The compatibility worker measures a consumer against it.

The [optical analysis checks](ORACLES.md#calibrated-optical-analysis) extend
two existing acquisitions with 12 windows covering 67 layer results. They
compare 7,309,806 numerical components and the corresponding RGBA8 displays.
These checks reuse the registered files and keep the original region tests.

### Closing the numerical backlog

The second pass added measurements to all 293 remaining research cases across
88 families. Of these, 268 previously lacked evidence and 25 had generator
review alone. All 293 retain their full-decode requirement. The 78 cases
outside these scientific and geo domains keep their prior contracts.
No fixtures, external downloads or families were added in this pass.

The new recipes include CZI scenes, ND2 positions, OME-TIFF stacks, Phenom
spectra, surface heights, GRIB grids, raw NetCDF fields and time-varying
MINC data. Each selection records its exact extent and axis choices. Nineteen
of the 293 have only one distinct scalar in the selection. A constant array
can still expose signedness or fill handling errors, but it cannot expose a
permutation of identical samples. Ten earlier point grids also have revised
origins from Rasterio's sample centers.

## Source selection

The starting points were the [roadmap progress report](https://github.com/a-r-d/PureJsImage/blob/c155168a0dd82e3e5ed0d14ee1d215b45450a589/docs/scientific-roadmap-progress.md),
[manifest](https://github.com/a-r-d/PureJsImage/blob/c155168a0dd82e3e5ed0d14ee1d215b45450a589/capabilities/manifest.json)
and [external reference checks](https://github.com/a-r-d/PureJsImage/tree/c155168a0dd82e3e5ed0d14ee1d215b45450a589/benchmark/scientific-readers).
The new source records and measured case assets are the acquisition recipes.
`resolvedAt` identifies the December 17 admission batch. For mutable indexes
the digest pins the observed bytes. Availability can change.

| Collection | What it exercises |
| --- | --- |
| [HyperSpy and RosettaSciIO](https://github.com/hyperspy/rosettasciio/tree/bc254db14cd7d4d23169b11aeb622a0a7eac1fbe/rsciio/tests/data) | DigitalMicrograph sample types, HyperSpy generations, spectral maps, Merlin hot pixels and detector companions |
| [GDAL](https://github.com/OSGeo/gdal/tree/37d8fb785f6ca88b78460462942f328f1f60aeab/autotest/gdrivers/data) | Interleaved ENVI, GeoTIFF compression, elevation, no-data values, point registration and sparse columns |
| [OME Bio-Formats](https://downloads.openmicroscopy.org/images/), [ZEISS](https://github.com/zeiss-microscopy/OAD) and [OpenSlide](https://openslide.cs.cmu.edu/download/openslide-testdata/) | Vendor microscopy, multi-scene acquisitions, channel order, sparse slides and large offsets |
| [Gwyddion](https://gwyddion.net/download/data-samples/) and [SurfaceTopography](https://github.com/ContactEngineering/SurfaceTopography) | Surface heights, industrial profilometers, scanning probes and uncommon manufacturer formats |
| [FabIO](https://www.silx.org/pub/), [NiBabel](https://github.com/nipy/nibabel) and [Astropy](https://github.com/astropy/astropy-data) | Compressed detector frames, calibrated brain volumes, floating FITS images and cubes |
| [NASA Mars 2020](https://pds-imaging.jpl.nasa.gov/data/mars2020/) and [LRO LOLA](https://pds-geosciences.wustl.edu/lro/lro-l-lola-3-rdr-v1/) | PDS4 navigation camera and scaled PDS3 lunar elevation with detached labels |
| [NGL](https://github.com/nglviewer/ngl), [N5](https://github.com/saalfeldlab/n5) and [Zarr](https://github.com/google/neuroglancer) | Molecular density, edge chunks, compressed arrays and Fortran ordering |

For a scoped sync, run `npm run corpus -- sync --case scientific/lif/project007-lif`.
All archive cases pin both the download and the selected file. Seven transport
archives reproduced 31 selected files in an empty member cache. The EIGER
case intentionally reads segment one only. It includes its master and first
data file. Other segments are outside that contract.

## LabViewer candidates

These are proposed workflows for the
[LabViewer example system](https://github.com/PureJsImage/PureJsImage-LabViewer/blob/71ee449f15f0a007ed925fb16807ce799d6bfcd2/docs/EXAMPLE_LIBRARY_AND_CORPUS.md).
Gallery admission still needs its own metadata review, integrity checks and
workflow replay. Indices are zero-based.

| Case and credit | Interaction and expected observation |
| --- | --- |
| `scientific/lif/project007-lif` · [Peter Zentis, University of Cologne, Zenodo](https://zenodo.org/records/6606445), CC BY 4.0, unmodified | Switch from the 512 × 512 stack to the 981 × 975 stitched image. In MemBlock_2642 at Z 3, channel 1, read four values from (256, 256) and expect 85, 57, 98, 117. In MemBlock_2647 at Z 6, channel 2, start at (488, 486) and expect 148, 102, 131, 176. Preserve the DOI and attribution, and offer the 111,643,445-byte file on demand. |
| `scientific/nrrd/float32-gzip-be` · corpus CC0 | Display the middle slice with 0.25 × 1.5 mm spacing and advance in 4 mm steps. The first five values rise from 5.25 to 5.75 in steps of 0.125. |
| `scientific/ebsd-text/two-phase-ang` · corpus CC0 | Color by phase, then switch to image quality. Six positions belong to each phase. Quality rises from 100 to 111 in scan order. |
| `scientific/npy/uint32-fortran-be` · corpus CC0 | Fix axis2 at index 3. Probe the first row for 2147483651, 2147483751 and 2147483851 to expose signed conversion and axis mistakes. |

Keep privacy-pending slides and clinical data out of the gallery, even when a
license permits redistribution. Never publish local compatibility logs containing
document metadata.

## Pinned compatibility results

### Matched runs for [PureJsImage PR 98](https://github.com/a-r-d/PureJsImage/pull/98)

Both runs use the same 682 case revisions, two workers and Node 26.15.0 on
Linux x64. Each case runs in a fresh process. Both builds came from clean
checkouts. The JSON reports include the build hashes, operations, verdicts,
elapsed times and peak worker RSS.

| Build | Pass | Failed contract | Unsupported | Report |
| --- | ---: | ---: | ---: | --- |
| [Main c155168a](https://github.com/a-r-d/PureJsImage/commit/c155168a0dd82e3e5ed0d14ee1d215b45450a589) | 425 | 60 | 197 | [Main JSON](../expectations/purejsimage/c155168-geo-compatibility.json) |
| [PR 56e42a92](https://github.com/a-r-d/PureJsImage/commit/56e42a92a92e45e114f4e82d3ac6d3872d89c3e6) | 485 | 0 | 197 | [PR JSON](../expectations/purejsimage/56e42a9-geo-compatibility.json) |

All 425 passes on main still pass. The same 197 cases remain unsupported.
Neither run had crashes, timeouts or unavailable inputs. The PR passes
368 scientific and 39 geo comparisons, including all 14 Delmic cases.
Of these 407 comparisons, 163 also require a full decode. All 63 ordinary
images and 15 rejection cases pass. Under competing CPU load, a separate
four-worker run timed out on three HEIC and two NeXus cases. The two-worker
runs used the same per-case limits.

The previous PR build had six failures on the earlier catalog. Four
[revised cases](ORACLES.md#scientific-regions) retain independent region checks.
The ASCII Grid recipe now uses one precision for all inputs and the generated
OME-Zarr example has a versioned group and calibrated axes. Both pass on
the main build too. GeoTIFF control points and uneven NetCDF coordinates
now have explicit pixel-space tests. Neither implies support for a warp.
The other two cases still require `INVALID_INPUT` at probe time. The harness
now calls the tagged GeoZarr or SRTM reader and checks its own error.

### Historical main run on [corpus 1b0974c](https://github.com/PureJsImage/PureJsImage-corpus/tree/1b0974ca1ef3dbff4c47ced6fb2e8c1fba71026d)

[The machine-readable observation](../expectations/purejsimage/c155168-stage-coordinates.json)
records the clean [PureJsImage main revision](https://github.com/a-r-d/PureJsImage/commit/c155168a0dd82e3e5ed0d14ee1d215b45450a589),
the complete build hash, worker RSS, elapsed times, operations, error codes and
actual reader IDs on success. The run used Node 26.15.0 on Linux x64, four
workers and one child process per case. No case crashed, timed out or lacked
input. The rows below overlap.

| Selection | Cases | Pass | Failed contract | Unsupported |
| --- | ---: | ---: | ---: | ---: |
| All | 682 | 423 | 62 | 197 |
| Scientific and geospatial | 604 | 347 | 60 | 197 |
| New numerical comparisons | 293 | 118 | 45 | 130 |
| Local oracle replay cases | 529 | 272 | 60 | 197 |
| Published references | 75 | 75 | 0 | 0 |
| One-dimensional series | 52 | 9 | 16 | 27 |
| Structural and rejection contracts | 78 | 76 | 2 | 0 |

The [previous numerical run](../expectations/purejsimage/c155168-numerical.json)
had 421 passes and 64 failures. The only verdict changes on this same build
are the [two revised references](ORACLES.md). The Renishaw StreamLine crop
now follows stage coordinates. The StackBuilder DM3 checks an uncalibrated
slice index. Both cases retain their original input bytes.

Compared with the [earlier run](../expectations/purejsimage/c155168.json)
of the same build, 18 prior passes now fail. Thirteen DigitalMicrograph files
expose a thumbnail without the requested scientific image. Three ENVI layouts
differ by half a pixel from Rasterio. Two BLO diffraction arrays differ in
row order. For `scientific/blockfile/blockfile-test2-blo`, RosettaSciIO gives
25 at (0, 0) with scan X and Y both 1. The pinned reader returns 21. The stored detector
rows agree with RosettaSciIO.

Four earlier failures now pass. Two come from the reference corrections
above. Point registration resolves the GeoTIFF origin and the harness now
exercises HyperSpy's series reader when it accepts any axis. The library revision is unchanged. In the new batch, 195 cases carry a
reader tag, with 113 passes, 30 failed contracts and 52 unsupported cases.
Across the whole catalog, 99 distinct scientific reader IDs passed at least
one case. BLO has no passing case. PNG, JPEG, WebP, BMP and JP2 ran through
the ordinary codec adapter. A failed contract can reflect an unsupported
variant, a convention, the harness or incorrect samples. All verdicts are
included in the table.

### Reproducing a run

Check out the matching corpus revision. Build the cited library revision
in a clean checkout with its locked dependencies and `npm run build`.
From the corpus repository, run the commands below. The historical run
used four workers. The matched comparison uses two.
Full materialization can use more than 20 GB during staging. Keep sensitive
metadata and detailed reports local. The full compatibility command exits
nonzero for mismatches. `--allow-failures` retains every recorded verdict and
still exits nonzero for crashes, timeouts and unavailable files.

```sh
npm run corpus -- sync --collection extended-science
npm run corpus -- sync --collection ordinary-conformance
npm run corpus -- sync --collection negative
npm run report:purejsimage -- --library ../PureJsImage --offline --jobs 2 --output .cache/pinned
```

## Large-file and browser checks

All 15 cases in `large-range` passed. These independently measured cases
are also in `science-benchmarks`. The [Hamamatsu slide](https://openslide.cs.cmu.edu/download/openslide-testdata/Hamamatsu/)
has 6,901,027,524 input bytes and 188,160 × 101,376 pixels. A full RGB8
plane would require 57,224,724,480 bytes. The worker read three pixels at
(3841, 101370) with a 512 MiB V8 old-space limit and 122,912 KiB peak
process RSS. It matched OpenSlide within two code values per JPEG channel.
This demonstrates a bounded crop. The run did not decode a full slide or
constrain total system RAM.

The slowest end-to-end cases included that slide at 21,280 ms and the
50 × 50 Bruker BCF v2 map at 4,390 ms. Times include local hash checks,
layout copies, worker startup and contention. Worker RSS excludes the
parent's staging costs. Profile staging separately from per-reader CPU and
memory before treating these observations as performance regressions.

```sh
npm run corpus -- sync --collection large-range
npm run corpus -- serve --collection large-range --offline --port 8787
```

Open [the local range check](http://127.0.0.1:8787/range-check) in a trusted
browser session. The loopback server supports cross-origin reads. Close it
after use and never proxy it to a public origin. Chrome 159.0.8154.58 checked
64 HTTP 206 responses totaling 262,144 bytes. The page compares Content-Range,
length and Web Crypto SHA-256 with direct file reads at the beginning, middle,
end and across 4 GiB when applicable. This exercises browser transport.
The consumer measurements above use local paths. Browser reader range budgets,
cross-origin remote servers and other engines require separate runs.

## Priorities

1. **Expand unsupported coverage.** Start with 12 GRIB2 cases and nine
   each in Jobin Yvon, SEMPER, TriVista and WDF. Break down the remaining
   cases by reader and storage variant, including six NCEM EMD and five
   NetCDF4 files. Keep the existing numerical checks when adding support.
2. **Extend spatial checks.** Verify ground control points independently.
   Add nonuniform grids with known sample locations, masked data and
   nonconstant values across time. Test world-coordinate operations only
   when an independent reference defines the transform or interpolation.
3. **Deepen the evidence.** Add second implementations for point and area
   transforms, masks, quantitative microscopy and patient-space ordering.
   Prioritize nonconstant acquisitions for the flat selections, additional
   time and focal planes, cropped reads at tile seams and independent
   reproduction of the 75 published-reference cases. Keep raw and calibrated
   values separate and preserve wide integers as canonical digests.
4. **Recover missing acquisitions.** The [ITK testing store](https://github.com/InsightSoftwareConsortium/ITKTestingData)
   needs a mapping from content links to the tests that name each dataset.
   [EMPIAR-10973](https://www.ebi.ac.uk/empiar/EMPIAR-10973/) could not be
   fetched here. A Neuroglancer reference lacked a retrievable chunk.
   A GDAL ISG input stalled in Rasterio, and questionable DOQ and NITF
   candidates failed inspection. Keep these out until a complete layout and
   bounded independent read are available. Seek camera-produced Direct
   Electron DE5 with verified scan order and a second multi-gigabyte source
   free of clinical data. Follow the [preservation plan](PRESERVATION.md)
   before mirroring at-risk files.

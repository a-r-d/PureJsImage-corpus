# Scientific coverage and next measurements

The catalog has 604 scientific and geospatial datasets in 166 format families.
Start with the 33 offline cases in `numeric-smoke`. For real acquisitions, pick a
discipline from the [collection list](../README.md#scientific-collections).
Review [privacy and rights](LICENSING.md) before downloading medical or slide
collections. The [preservation plan](PRESERVATION.md) prioritizes rare examples.

## What changed

| Measure | Before, a4ef57b | After |
| --- | ---: | ---: |
| Logical datasets, all domains | 117 | 682 |
| Format families, all domains | 53 | 185 |
| Scientific and geospatial datasets | 39 | 604 |
| Scientific and geospatial families | 34 | 166 |
| Sources | 37 | 91 |
| Scientific registry IDs with a case tag | 30 | 105 |
| Single-oracle cases | 0 | 311 |
| Generator-reviewed only | 51 | 51 |
| Uncertified | 66 | 320 |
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

The [oracle instructions](ORACLES.md) separate 236 local replays from 75
published-reference cases. Across 106 families there are 324 selections,
including 61 with linear calibration, 69 affine transforms, 30 validity masks
and five spectral reductions. Nine masks contain invalid pixels. The local
script and the compatibility worker check different things. The former
recreates the independent expectation. The latter measures a consumer against it.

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
[LabViewer example system](https://github.com/a-r-d/PureJsImage-LabViewer/blob/71ee449f15f0a007ed925fb16807ce799d6bfcd2/docs/EXAMPLE_LIBRARY_AND_CORPUS.md).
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

[The machine-readable observation](../expectations/purejsimage/c155168.json)
records the clean [PureJsImage main revision](https://github.com/a-r-d/PureJsImage/commit/c155168a0dd82e3e5ed0d14ee1d215b45450a589),
the complete build hash, worker RSS, elapsed times, operations, error codes and
actual reader IDs on success. The run used Node 26.15.0 on Linux x64, four
workers and one child process per case. No case crashed, timed out or lacked
input. The rows below overlap.

| Selection | Cases | Pass | Failed contract | Unsupported |
| --- | ---: | ---: | ---: | ---: |
| All | 682 | 437 | 48 | 197 |
| Scientific and geospatial | 604 | 361 | 46 | 197 |
| Independent comparisons | 311 | 226 | 18 | 67 |
| Local oracle replay cases | 236 | 151 | 18 | 67 |
| Published references | 75 | 75 | 0 | 0 |
| Structural and rejection contracts | 371 | 211 | 30 | 130 |

100 distinct scientific reader IDs passed at least one case. The remaining
five registrations cover PNG, JPEG, WebP, BMP and JP2, which used the ordinary
codec adapter. A structural pass can include a generic container opening an
untagged dataset. Check the actual implementation in the observation. A failed
contract may reflect an unsupported variant, an ambiguous convention, the
harness, or incorrect samples. There are no global failure exemptions.

For reproduction, build a clean checkout of the cited revision with its locked
dependencies and `npm run build`. From this repository run the commands below.
Full materialization can use more than 20 GB during staging. Keep sensitive
metadata and detailed reports local. The full compatibility command exits
nonzero for mismatches. `--allow-failures` retains every recorded verdict and
still exits nonzero for crashes, timeouts and unavailable files.

```sh
npm run corpus -- sync --collection extended-science
npm run corpus -- sync --collection ordinary-conformance
npm run corpus -- sync --collection negative
npm run report:purejsimage -- --library ../PureJsImage --offline --jobs 4 --output .cache/pinned
```

## Large-file and browser checks

All 15 cases in `large-range` passed. The 14 independently measured cases
are also in `science-benchmarks`. The [Hamamatsu slide](https://openslide.cs.cmu.edu/download/openslide-testdata/Hamamatsu/)
has 6,901,027,524 input bytes and 188,160 × 101,376 pixels. A full RGB8
plane would require 57,224,724,480 bytes. The worker read three pixels at
(3841, 101370) with a 512 MiB V8 old-space limit and 124,448 KiB peak
process RSS. It matched OpenSlide within two code values per JPEG channel.
This demonstrates a bounded crop. The run did not decode a full slide or
constrain total system RAM.

The slowest end-to-end cases included that slide at 21,485 ms and the
50 × 50 Bruker BCF v2 map at 4,095 ms. Times include local hash checks,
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

1. **Resolve numerical differences.** In the Renishaw StreamLine WDF, the
   5 × 3 selection at (16, 19), shift 197 starts at 583.4625854492188 in
   RosettaSciIO and 1606.1759033203125 in the consumer. Verify scan order with
   a second reader or vendor export. Check pixel corners and centers on five
   ENVI rasters and the point-registered GeoTIFF. Investigate the missing DM3
   Z calibration, integer ASCII grid promotion and FITS BLANK handling. Record
   separate raw and physical profiles when their units or types differ.
2. **Separate recognition from interpretation.** Fourteen Delmic files hit
   HDF5 dataspace errors. Five historical HyperSpy cases failed format
   recognition with the named reader. Review NCEM groups and OME-Zarr store
   versions before claiming container support. The unsupported set includes
   12 GRIB2 cases and nine each in Jobin Yvon, SEMPER, TriVista and WDF.
   Keep the two negative geo recognition failures and the BCF frame-limit
   failure visible. Add bounded band or spectral checks before raising limits.
3. **Close the evidence gap.** Of the 604 research cases, 268 are uncertified
   and 25 have generator review only. Prioritize CZI scenes, ND2, OME-TIFF,
   OME-Zarr, NetCDF and rare metrology sources. Add a second oracle for
   transforms, masks, quantitative microscopy and patient-space ordering.
   Preserve signed and unsigned 64-bit values as canonical digests.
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

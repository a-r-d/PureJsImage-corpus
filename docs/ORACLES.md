# Oracles and comparisons

PureJsImage is a consumer of this corpus, not its sole oracle. Cases use specifications,
independent implementations, transparent writers, upstream registries, and canonical decoded
representations.

Every case records a certification status. `uncertified` means the bytes and provenance may be
valid but the expectation has no reviewed certification claim. `generator-reviewed` means a
transparent fixture or mutation recipe was reviewed; it is suitable for regression testing but is
not independent implementation evidence. `single-oracle`, `multi-oracle`,
`upstream-conformance-vector`, and `spec-derived` require recorded evidence. Exact comparison
hashes must be backed by evidence carrying the same canonical-output SHA-256.

## Verified scientific measurements

To check a library change, start with the [eight offline controls and
browser exports](measurement-checks.md). This also runs the Python
regressions and all three library evaluation tests. The larger comparison
below requires external acquisitions.

Sync the [collection](../catalog/collections/verified-measurements.json) once.
Use the [pinned Python environment](../oracles/environment.txt) to replay the
numerical reference. The comparison command reads a separate library build.

```sh
npm run corpus -- sync --collection verified-measurements
npm run corpus -- verify --collection verified-measurements --offline
.cache/oracles/bin/python -B oracles/regions.py --collection verified-measurements
npm run report:purejsimage -- --library ../PureJsImage --offline --collection verified-measurements --output .cache/measurements/report
```

The collection uses 105 paths backed by 104 distinct blobs. Two ENVI
headers refer to the same BIP binary. Keep [case records](../catalog/cases)
with the results. They identify the exact companion paths, source and
case revisions, sizes, SHA-256 digests, rights, attribution, privacy
review and the reference software used for each selection. Keep the
17 cases with unknown redistribution rights external. The [offline
subset](../catalog/collections/verified-measurements-smoke.json) covers
all eight self-contained cases. Keep comparison reports private.

The Python collection option requires explicit case IDs. It rejects unknown
cases and missing recipes. A replay checks the input sizes and hashes before
reading samples. The [instrument recipe](../oracles/instrument_maps.py) uses
NumPy 2.5.5 and h5py 3.16.0. All five new regions below use exact values or
an exact digest. Linear coordinates use the runner's relative tolerance of
1e-9. The selected datasets have no extra companions.

* **Wood Raman map.** [Sultan et al.](https://doi.org/10.5281/zenodo.20675391)
  provide the original map under CC BY 4.0. Their ZIP is 1,692,669,679 bytes.
  Reading the last 65,568 bytes gave the central directory. The local record
  at 257,768,704 has a 139-byte header and 59,874,248 compressed bytes.
  The directory, local path, decoded size and CRC32 agreed. Sync pins the
  [record and complete map](../catalog/cases/scientific/scientific-wdf-wood-delignified-se-acetylated.json)
  separately. Its 92,799,313 bytes stay external. The recipe places each
  spectrum by its two ORGN coordinates before checking WMAP. It reads the
  last seven values at (149, 31), then sums channels 100 to 163 in storage
  order and hashes all 22,500 big-endian float64 results in row order.
* **UltraX event stream.** The fractional scan area on the 128 × 128 grid
  covers 20 × 16 positions. Each detector has 319 pixel separators in its
  one frame. Count events by pixel and bin. Match the full 4,096-bin
  histogram to the stored spectrum for each of six named detectors. The
  comparison checks the UltraX2 point at (17, 13) and a 6 × 3 crop at (4, 6)
  summed from 0 through 30 eV inclusive. This near-zero signal tests bin
  selection. It cannot identify an element. The recipe uses the sparse
  events directly. RosettaSciIO's optional spectrum image reader requires
  the extra `sparse` package.
* **SuperX aggregate.** The aggregate detector name has no exact detector
  match or index. The acquisition remains readable at raw indices 96
  through 107. Its stored spectrum matches the complete event histogram.
  The recipe does not borrow a calibration from one of the four detectors.

Both EMDs are complete members of archives in the pinned
[RosettaSciIO test data](../catalog/sources/rosettasciio.json). Asset
redistribution rights remain unknown. The case records preserve the archive
and member identities. No instrument file or raw metadata is stored in Git.

### Calibrated peak ratios

The [measurement recipe](../oracles/measurements.py) appends checks to
existing evidence. It selects inclusive physical bounds and records the
contributing indices and centers in native index order. Each `peakRatio`
region stores seven consecutive float64 results per pixel, first across
columns, then down rows. The order is peak A sum, background A arithmetic
mean, peak B sum, background B mean, corrected A, corrected B and A/B.
For each corrected sum subtract one background mean per peak channel.
Overlapping windows share samples. Invalid inputs propagate to the
dependent products. A zero denominator invalidates the ratio. JSON null
represents NaN. Each value has a validity flag. The comparison checks
the planned crop, display axes, fixed indices, resolution level, source
type and invalid-sample policy even when the measured values agree.
It checks centers, units, all results and every mask entry separately. These checks
use exact binary64 values unless the case declares an absolute tolerance.
Each result counts against both frame and pixel limits.

### Replay an exported WDF, BCF or ENVI subset

Run the [standalone NumPy check](../oracles/verify_measurement.py) on a
measurement directory saved with `--embed-subset`. It reads the NumPy files
directly. The subset has shape Y, X, channel. Values and masks have shape
product, Y, X. The check verifies file sizes and SHA-256, reads only the
expected NPY v1 shapes and types and compares values and masks with zero
tolerance. For spectroscopy it selects the inclusive windows again and
checks all seven products. The saved reduction, unit, correction factors,
ratio operands and missing-sample policy must also agree with the recipe.

```sh
.cache/oracles/bin/python -B oracles/verify_measurement.py /path/to/result
.cache/oracles/bin/python -B oracles/verify_measurement.py /path/to/result --source /path/to/renishaw_test_streamline.wdf
.cache/oracles/bin/python -B oracles/verify_measurement.py /path/to/eds --source /path/to/16x16_12bit_packed_8bit.bcf
.cache/oracles/bin/python -B oracles/verify_measurement.py /path/to/envi --source .cache/materialized/scientific/envi/signal-bip/signal.hdr
.cache/oracles/bin/python -B oracles/verify_measurement.py /path/to/ndvi --source .cache/materialized/geo/sentinel2/t10seg-20240625/MTD_MSIL2A.xml
```

Without the original file this establishes consistency with the saved
samples. The optional second command checks the SHA-256 of a local WDF up to
128 MiB. It uses ORGN to reconstruct the grid, checks WMAP and reselects
the channels from the full XLST before comparing the native samples. Use
only for the regular monotone Raman maps covered by the WDF recipe.

For BCF, the script reconstructs every energy center from the saved origin,
step and full length before selecting the required channels. This detects a
missing channel even if other centers fall inside the same window. It reads
big-endian uint32 counts and does subtraction in float64. To check the
source, supply the 16 × 16, 30 × 30 or 50 × 50 file from the
[BCF cases](#bruker-spectrum-and-map-counts). The script matches the
content hash to the catalog before RosettaSciIO opens the map. It checks
the spatial and energy axes and the native counts at every selected pixel.

For [ENVI](../oracles/envi_measurement.py), use an uncompressed Standard
cube with int16 or uint16 samples and wavelengths in nm. Pass the local
`.hdr` file and keep exactly one matching binary beside it, extensionless
or ending in `.bin`, `.raw`, `.img` or `.dat`. The check hashes both files
and gives Rasterio those same bytes, up to 1 MiB for the header and 128 MiB
for the data. It reselects the channels from the full wavelength table and
checks the missing marker and each native sample. The [offline controls](#small-offline-signal-controls)
exercise BIP, BIL, BSQ and a matching header without units.

### WDF measurement selection

For a WDF map with N channels, the four windows start at the integer
parts of N/8, N/4, N/2 and 3N/4. Their lengths are 5, 3, 7 and 4.
The recipe takes the actual endpoints, sorts each pair, then selects by
physical coordinate. Map and map2 store wavelengths in nanometers.
Their Raman shift in inverse centimeters equals the WDF1 incident
wavenumber minus 10⁷ divided by wavelength. StreamLine and wood store
shifts directly. Each scan's DATA positions come from ORGN and must agree
with WMAP. The recipe checks the rightmost spectrum on the first row of
all three Renishaw maps. For StreamLine it also checks a digest of the
complete sum map for channels 100 through 163 in spatial row order.
These eight additional selections leave the earlier evidence intact.

### WDF range benchmark

After syncing `verified-measurements`, run
`.cache/oracles/bin/python -B oracles/remote_windows.py`. This offline
[control](../oracles/remote_windows.py) hashes the two input files. It
uses NumPy 2.5.5 to check the same four physical selections on StreamLine
and wood. It also checks the selected centers and indices against each
catalog entry.

Start at (2, 3) with a 16 × 19 crop, repeat it, move to (11, 12), then
to the last 16 columns and 19 rows. Sample the point (4, 5) and return
to the first crop. Repeats must match the first digest. The point has
one pixel. The three rectangles have 304 each. The eight digests are
benchmark controls outside the count of catalog regions.

For each pixel in spatial row order, write peak A, background A, peak B,
background B, both corrected peaks and their ratio. Each result occupies
nine bytes. Pack a big-endian float64 followed by its validity byte.
Use zero and 0 for an invalid result. A measured zero has validity 1.

### Packed BCF window benchmarks

After syncing the collection, run this offline from the corpus root.

```sh
.cache/oracles/bin/python -B oracles/bcf_measurements.py
```

The three complete maps have 2,048 channels. Check the asset digest,
pixel occupancy and differences from the stored spectrum before using
RosettaSciIO 0.16.0 to compute the controls. The sparse map cannot
serve as a complete acquisition.

* Sum channel 100, then channels 100 and 101 inclusive. For two distant
  windows, return counts at 100 and 2,047 as separate products.
* Resolve all four physical windows in `WINDOWS` against each embedded
  keV axis. Check all seven products on the whole XY map, the existing
  3 × 2 selection at (1, 2) and the bottom-right pixel. Hash big-endian
  float64 values and mask bytes in pixel order as above.
* For the whole map, hash the union of 82 selected channels as
  big-endian uint32 counts in Y, X, increasing channel order. A valid
  zero is distinct from an invalid ratio.

These timing controls use the cataloged acquisitions. They do not add
cases, vendored bytes or catalog regions.

### Offline measurement task scoring

The library's `benchmark/scientific/agent-eval.ts` creates six local
tasks using small fixtures already in that checkout. Install the
pinned oracle environment here first. During a trial give the candidate
only its work directory, a built library and its public examples and
documentation. Keep these grading scripts and earlier submissions
separate. No model client is needed.

From this checkout, check an existing work directory without changing
the operator's trial records. Replace `WORK` with the path printed by
the harness for this attempt.

```sh
.cache/oracles/bin/python -B oracles/score_measurement_task.py raman WORK
```

The [scorer](../oracles/score_measurement_task.py) returns JSON.
Inspect `passed`. Both an incorrect answer and a correct answer
produce a score. A missing Python package or a failed process prevents
grading. This program reads local files only. It rejects symlinks,
caps file sizes and never runs candidate code. Run the scorer in a
separate workspace when the candidate may still be editing files.

To compare a result from another tool, use `--neutral` when starting
an attempt with the library harness. This asks for values and missing
cells in `answer/outcome.json`, an explicit reason for refusing an
unusable map, or an OME-NGFF 0.4 store in `answer/stack.zarr`.
Use the same prompt and input for every tool. The operator can also run
the [outcome check](../oracles/score_measurement_outcome.py) directly.

```sh
.cache/oracles/bin/python -B oracles/score_measurement_outcome.py raman WORK
```

The outcome check reads the original input and tests all products and
masks, including intermediate sums. A correct ratio can hide a reordered
map. The stack check reads 24 uncompressed chunks, compares 36 native
samples and checks the channel labels, colors and physical positions.
It accepts either byte order. This check also accepts the corresponding
arrays and decisions from the library format. It makes no claim about a
saved plan, source receipt or reproducibility. Use the full scorer above
for those checks. Keep both results when a correct calculation fails the
file requirements.

* The WDF check obtains the mapping and original samples from ORGN
  and DATA. The input hash and four native shift coordinates are fixed.
* Three EDS tasks use the same physical request. One map has two
  spectra in a three-pixel row. A second can provide spatial values.
  The third lacks both calibration coefficients. The two refusals
  require an inspection, the attempted request, the planning diagnostic
  and a decision identifying the remaining raw datasets.
* RosettaSciIO 0.16.0 could not open the synthetic SFS file. For the
  complete map the scorer uses a fixed transcription of records at
  offsets 420, 503, 581 and 614 in the map stream. These include a
  nibble pair, extra events and a four-byte count of 70,000. The pinned
  original and the XML calibration fix the expected subset and units.
* Rasterio reads a 7 × 5 rectangle on each of the B04 and B08 grids
  and twelve SCL cells. The grid and radiometry come from the pinned
  SAFE XML. The small JP2 files have no geotransform.
* For the LIF task, the [CZYX check](../oracles/verify_ome_export.py)
  reconstructs the original channel table and calibrated axes, reads
  all 36 float32 samples with Zarr Python and checks the stored chunks.
  The scorer also checks all 19 field decisions and the receipt digest
  over the three saved metadata objects.

All three numeric tasks check source bindings and the plan, verify
the saved original-check receipt against the result summary, replay
the subset and compare every output and mask at zero tolerance.
For these fixed tasks the scorer independently computes the hashes of
the rectangle, selection, graph, bindings and invocation. The JSON
encoding applies to the decimal numbers and ASCII keys in these tasks.
Use the library's verifier for other projects.

The logical I/O comes from the saved result or inspection. A measured
answer must account for both complete identity reads, respect the
declared read and memory limits and release the recorded kernel leases.
The scorer checks these totals against the input sizes and selected
samples. It cannot observe separate tools the candidate might have used.
The operator records time, interventions and token counts separately.
These tasks add no assets or catalog regions.

### Small offline signal controls

The [offline collection](../catalog/collections/verified-measurements-smoke.json)
can run in a fresh checkout without instrument downloads. Use the commands
above with `--collection verified-measurements-smoke` and add `--offline` to
the sync command. The four ENVI cases share one logical 7 × 5 × 11 control.
The original 3 × 2 `scientific/envi/bsq-int16` and the three georeferenced
`geo/envi` cases have two bands and no wavelength selection.

The [generator](../src/generators/fixtures.ts) writes int16 samples and a
three-byte prefix. BIL is big-endian. BSQ and BIP are little-endian.
Rasterio 1.5.2 reads all bands and identifies the eleven irregular centers,
header offset and missing marker. NumPy 2.5.5 checks the corrected ratio
in the 4 × 3 rectangle at (2, 1). The four intervals in nm are
[410.25, 414], [419, 427.5], [470, 490.25] and [505, 540]. A common
background of `11x + 79y − 300` cancels. The ratio is
`(34 + 4x) / (6 + 3y)` except at (4, 2) where the corrected denominator
is zero and at (3, 3) and (5, 2) where a sample is missing. The three
layouts must have identical results and masks.

The unitless control reuses the entire BIP binary. Its header omits only
the unit line. The final raw channel remains readable at (4, 3) over 3 × 2
pixels. The `unavailableWindow` field records the physical request that
cannot be justified. A missing API is reported as unsupported. The test
requires a specific calibration refusal after the raw sample check.

### ENVI sensor data

Use the extensionless payload as the entry point. Its only companion
is the same name with `.hdr` appended. Both pairs stay external.
[Rasterio](../oracles/containers.py) reads the middle band and
[NumPy](../oracles/measurements.py) decodes the entire binary according
to the inspected layout. The recipe checks every native value against
Rasterio and compares the regions below exactly.

* The [apple sample](https://doi.org/10.5281/zenodo.20719557) has a
  1,966,080-byte float32 BSQ payload and a 991-byte header. The record
  describes 400 to 1,000 nm. The header contains 120 coordinates and
  no unit. Check the header on its own. Decline 500 through 550 nm.
  Preserve the negative sample at (51, 19) on band zero and the last
  4 × 3 block of band 119. All pixel and band indices start at zero.
  The [case](../catalog/cases/scientific/scientific-envi-apple-skin-flesh.json)
  cites Jurewicz and colleagues and the CC BY 4.0 license for the
  published sample. The remaining study data are outside this case.
* The [PlantCV Headwall reference](../catalog/cases/scientific/scientific-envi-headwall-dark.json)
  has a 3,129,600-byte uint16 BIL payload and a 9,416-byte header.
  One line spans 1,600 detector positions and 978 channels. The
  [pinned header](https://github.com/danforthcenter/plantcv/blob/76b9ecd4c8062b16e2e0ced253ec613bb22ed210/tests/testdata/darkReference.hdr)
  gives nm. Use channels 100–103, 175–177, 476–481 and 970–977 in
  the four-window formula at positions 1444 through 1452. At 1446
  the denominator is exactly `84 − 6 × 14 = 0`. Only the ratio is
  missing. Check the final raw channel and independently sum every
  channel at the last three positions in uint64. The sums are 13,901,
  15,345 and 14,368. This file measures the dark baseline. No sample
  reflectance is inferred. Rights to the sensor data remain unconfirmed.

### HDF5 chunk boundaries

The [HDF5 replay](../oracles/hdf5_windows.py) checks the native shape, type,
chunk dimensions and ordered filter IDs before reading the samples. The
original cases retain their earlier checks and full decode limits.

* Two 5 × 3 patches in `deflate.h5` start at (11, 16) and (15, 17).
  They share two of the sixteen distinct 1 × 2 chunks.
* `example2_v3.1.hspy` contains a single 16 × 16 diffraction chunk.
  The second patch ends at its lower right corner.
* Delmic `test_hyperspectral.h5` has 512 wavelengths in acquisition 2.
  Two gzip chunks each span 256 channels and the entire 4 × 4 field.
  The embedded wavelength centers in metres at indices 252–259, 250–253,
  504–511 and 300–303 define the inclusive intervals. The 3 × 3 result
  starts at (0, 1). A separate 3 × 2 plane at wavelength 511 starts at (1, 0).
  A reader that exposes wavelength against X alone cannot read these planes.

The offline collection also includes a [generated HSpy scan](../catalog/cases/scientific/scientific-hspy-signal.json).
The [Python recipe](../recipes/independent/scientific-hspy-signal.json) uses
h5py 3.16.0 with HDF5 2.0.0. The collection replay regenerates and compares
all 16,489 bytes before opening the file. The Node checks use the pinned blob.
One experiment is contiguous. The second uses 3 × 4 × 4 chunks, shuffle,
Deflate and Fletcher32. Both store 5 rows, 7 columns and 11 channels with
centers from 10 to 12.5 eV in 0.25 eV steps. The signed big-endian count at
(x, y, k) is `100y + 10x − 7 + k²(x + 1) + yk`, except for y ≥ 3, x ≥ 4 and
4 ≤ k ≤ 7. That unallocated chunk has storage fill −23. It contributes to
the sums as a valid number. Replay compares both complete arrays and the
same 4 × 3 measurement on both layouts. It also checks raw planes at k = 5
and the last partial chunk at k = 10.

### EIGER detector frames

For [the EIGER case](../catalog/cases/scientific/scientific-eiger-200hz-0-1dpf-1-master-h5.json) load the master
and only the first numbered companion. The master lists 900 links.
The [h5py recipe](../oracles/hdf5_windows.py) checks the name and
target of that first link before opening the pinned companion by name.
It verifies images 1 through 50 and the pitch of each spatial axis from
the master. The nominal pitch is 75 µm. The stored float32 value in
metres is used for both axes with zero as the first pixel index.

In h5py 3.16.0 with hdf5plugin 7.1.0, filter 32008 uses Bitshuffle
with LZ4. Each 1 × 3269 × 3110 chunk contains 20,333,180 decoded
bytes. Verify that neither selected frame skips the filter. Frame
numbers in selections start at zero. The first region retains the
published 5 × 3 selection. The second overlaps it. Check the same
position on frame zero and the boundary at X = 1030, keeping every
stored 65535. Finally return to frame 49 and read the last corner.
The 87 counts in that order, packed as big-endian uint16 in row order,
give SHA-256 `b029691399344cc1736cf566681d94df811de2cf9ccd698e55dbfe48001209d3`.
No detector correction or mask is applied.

### Bruker spectrum and map counts

The [BCF replay](../oracles/bcf_measurements.py) uses RosettaSciIO 0.16.0.
Each pinned file has one hypermap index, one mapping and one detector
spectrum. We check the map dimensions against the reference image and
the channel count against the 2,048 stored bins. The map and XML spectrum
share index 0. This links the records but does not establish equal exposure
or counts. The first two files have header and spectrum times one second
apart. The 50 × 50 spectrum lacks its own date and time.

| File | Sum over pixels | XML sum | Bins that differ |
| --- | ---: | ---: | ---: |
| 16 × 16 packed | 20,194 | 20,198 | 4 |
| 30 × 30 compressed | 18,621,362 | 18,621,587 | 188 |
| 50 × 50 v2 | 949,769 | 949,769 | 0 |

At 16 × 16 the XML has one extra count at each zero-based index 953, 1293,
1519 and 1750. The reason is unknown. We retain both totals. Hash the
XML counts as big-endian uint32. Separately, sum the decoded pixels over
0.42–0.69 and 1.60–1.85 keV at each location. Hash each entire map in
row order as big-endian float64. At (1, 2) check a 3 × 2 ratio with those
peaks and backgrounds 0.80–1.00 and 1.90–2.00 keV. Include both endpoints
and use the embedded linear calibration. All three checks are exact.

For `test_TEM.bcf` inspect pixel addresses in the stored rows before
interpreting RosettaSciIO's dense array. Ten rows omit 13 positions in
total. Both sums are 26,005 but that does not establish that the missing
pixels were observed. Check the image and stored spectrum. Do not derive
spatial measurements from that array.

### Calibrated CZYX control

The [NGFF 0.4 control](../catalog/cases/scientific/scientific-ome-zarr-calibrated-czyx.json)
is a three-channel Zarr v2 directory. The [Python recipe](../oracles/ome_stack.py)
regenerates every byte using Zarr 3.4.2 and NumPy 2.5.5. It sorts the JSON
keys and uses a single newline after each metadata object. The 36 chunks
retain the exact little-endian int16 bytes written by Zarr. The 40 objects
total 2,637 bytes. The values and channel labels are synthetic.

The native order is C, Z, Y, X. The shape is 3 × 3 × 7 × 11 and the chunks
are 1 × 1 × 4 × 6. At zero-based indices the value is
`10000*c + 2000*z + 37*y + 7*x - 12000`. The first XY cell at channel 1
and depth 1 is a valid zero. The high corner is 12,292. The X, Y and Z
origins are −0.25, 12.125 and −7.5 µm with steps 0.25, 0.75 and 2.5 µm.
Read all 693 values with Zarr Python, then inspect every physical chunk
separately to distinguish edge padding from real zeros. The six region
checks include both seams. The runner compares channel labels, RGB colors,
axis order, units, origins and spacing as well as the requested samples.

Use the existing Ajv installation for a separate check of the root image
attributes against the [upstream schema](https://github.com/ome/ngff-spec/blob/c38936e37020815c56e1f8dd520958f305f24be3/schemas/image.schema).
The [validator](../src/validation/ngff-image.ts) checks the SHA-256 before
compilation. Keep this schema in the local cache. Reuse it for output
directories by adding their paths to the final command.

```sh
spec=c38936e37020815c56e1f8dd520958f305f24be3
curl -fsSL "https://raw.githubusercontent.com/ome/ngff-spec/$spec/schemas/image.schema" -o .cache/image-0.4.schema
node --import tsx src/validation/ngff-image.ts .cache/image-0.4.schema \
  .cache/materialized/scientific/ome-zarr/calibrated-czyx
```

Zarr checks array decoding. The Python recipe interprets the axes and
transforms for this specific profile using the
[0.4 specification](https://ngff.openmicroscopy.org/0.4/). The schema
checks attribute structure. These checks establish neither generic NGFF
conformance nor compatibility with a particular viewer.

### Verify the calibrated stack writer

The [export verifier](../oracles/verify_ome_export.py) cross-checks the
provisional writer in the library at `390d3799`. Run `npm run build` in
the library first. Use the synced `verified-measurements` collection and
the schema from the preceding section. Keep converted instrument data
in a private temporary directory. The original acquisition remains external.

```sh
library=../PureJsImage
example="$library/examples/verified-measurements/export-stack.ts"
input=.cache/materialized/scientific
project="$input/lif/project007-lif/Project007.lif"
small="$library/tests/fixtures/scientific-containers/channels.lif"
control="$input/ome-zarr/calibrated-czyx/.zgroup"
out=$(mktemp -d)
node "$example" create lif "$project" MemBlock_2642 "$out/project" --report
node "$example" create lif "$small" Scan "$out/small" --report --tile-width 2 --tile-height 2
node "$example" create ome-zarr "$control" image "$out/control" --report --tile-width 6 --tile-height 4
node --import tsx src/validation/ngff-image.ts .cache/image-0.4.schema "$out/project" "$out/small" "$out/control"
.cache/oracles/bin/python -B oracles/verify_ome_export.py "$out/project" --lif "$project"
.cache/oracles/bin/python -B oracles/verify_ome_export.py "$out/small" --lif "$small"
.cache/oracles/bin/python -B oracles/verify_ome_export.py "$out/control" --control
```

For Leica, verify the source size and SHA-256 against the
[Project007](../catalog/cases/scientific/scientific-lif-project007-lif.json)
or [channels](../catalog/cases/scientific/scientific-lif-channels-lif.json)
case. Use the [Leica recipe](../oracles/microscopy.py) to interpret the
first image using its XML channel offsets, dimension strides and physical
extents. The smaller file has descending depth and non-monotone channel
offsets. Reverse its Z planes and move the origin to the opposite end.
For the control, regenerate values and coordinates from the formula above.

The independent profile check compares CZYX axis types, physical units,
positive scale followed by translation, dye labels, RGB colors, display
limits and storage descriptors. Check every physical chunk against native
samples in output byte order, including zero padding. Read the entire array
and selected rectangles with Zarr 3.4.2. Compare exact bytes with NumPy
2.5.5 and separately recompute the SHA-256 of the ordered chunk digests.
Consult the receipt last. The verifier never takes reference pixels or
coordinates from the output. For these five report-mode examples, it
checks the claimed native type, shape, chunk sizes, padding cost and
channel identities against the stored array and the source. It also
checks the original axis order, signed depth step, units, origin and
field decisions. Each decision needs a nonempty reason. These checks
apply to this writer profile and the pinned examples only. Zarr and
NGFF readers do not need to understand the extra receipt.

`querySha256` pins a separate timing workload using only the reference
array. Concatenate the six native C-order squares in the order returned
by the recipe, then hash their bytes. Use 32 × 32 for Project007 and
2 × 2 for the smaller stacks. Keep those coordinates unchanged when
comparing 256-pixel and 512-pixel tiles. `chunkTableSha256` depends on
chunk dimensions and padding. The query digest is independent of both.

| Input | dtype | Native samples | Physical chunks | Additional rectangle reads |
| --- | --- | ---: | ---: | ---: |
| Project007, MemBlock_2642 | uint8 | 7,340,032 | 112 | 6 |
| channels, Scan | big-endian float32 | 36 | 12 | 4 |
| Generated calibrated control | big-endian int16 | 693 | 36 | 6 |
| Generated unsigned words | big-endian uint16 | 72 | 24 | 6 |
| Generated float words | big-endian float32 | 72 | 24 | 6 |

These local comparisons passed. They reuse existing sources and contribute
no additional catalog cases, region counts or vendored bytes. The
[negative tests](../oracles/test_regions.py) change the transform order,
channel order, byte order, stored samples, edge padding and digest. They
also remove a chunk that a reader might otherwise replace with fill.

The two native word checks need no instrument files. Use the library
branch with `scripts/generate-ome-zarr-native.ts`. After installing the
oracle environment and preparing the pinned schema above, run from
the corpus root.

```sh
out=$(mktemp -d)
node ../PureJsImage/scripts/generate-ome-zarr-native.ts "$out/native"
node --import tsx src/validation/ngff-image.ts .cache/image-0.4.schema "$out/native/uint16" "$out/native/float32"
.cache/oracles/bin/python -B oracles/verify_ome_export.py "$out/native/uint16" --native uint16
.cache/oracles/bin/python -B oracles/verify_ome_export.py "$out/native/float32" --native float32
```

The TypeScript source stores six 4 × 3 planes in little-endian order.
The NumPy reference reconstructs each plane from its word indices,
reverses depth and checks the big-endian bytes without converting any
NaN to a Python float. This distinguishes two zero signs, subnormals,
infinities and different NaN payloads. The original markers are 65,535
and negative zero. They stay in the sidecar. The storage fill is zero
for both stacks. Two original color values outside 24-bit RGB also
stay in the sidecar. Standard channels A and C use white for display
and B keeps its blue. The generated arrays have no instrument identity.

## Satellite acquisitions

The [collection](../catalog/collections/satellite-acquisitions.json) has 80
external files in 79 downloads totaling 2,595,087,272 bytes. Use the pinned
[Python tools](../oracles/environment.txt) and a built library checkout.
The first command needs the network. The rest work from the verified cache.

```sh
npm run corpus -- sync --collection satellite-acquisitions
.cache/oracles/bin/python -B oracles/regions.py --case geo/sentinel2/t10seg-20240625
.cache/oracles/bin/python -B oracles/regions.py --case geo/landsat/lc09-044034-20240625
.cache/oracles/bin/python -B oracles/regions.py --case scientific/sentinel1/rosamond-iw2-vv-20221016
npm run report:purejsimage -- --library ../PureJsImage --offline --collection satellite-acquisitions
```

[The replay script](../oracles/satellites.py) checks 131 windows of 5 by 3
pixels. It reads 2,070 scalar components, counting both parts of a complex
sample. These checks cover the selected windows and metadata. They do not
establish whole-scene fidelity. Each example below uses zero-based (x, y).

### Calibrated optical analysis

Revision 2 of the two optical cases keeps the original 64 native windows
and adds a `satellite-analysis` operation. The commands above replay it.
The [NumPy calculation](../oracles/optical_analysis.py) uses Rasterio for
input and coordinates. These cases remain single-oracle because the
calculations share the same decoder.

| Scene | 7 × 3 crops | 9 × 5 crops | 600 × 420 crops | Layer results | Numerical components |
| --- | ---: | ---: | ---: | ---: | ---: |
| Sentinel-2A | 4 | 3 | 1 | 40 | 2,269,971 |
| Landsat 4, 5 or 7 (each) | 5 | 0 | 2 | 42 | 5,041,050 |
| Landsat 9 | 5 | 0 | 2 | 42 | 5,041,050 |

Revision 3 of [T10SEG](../catalog/cases/geo/geo-sentinel2-t10seg-20240625.json)
adds a cirrus boundary and a separate data edge. The 9 × 5 crop at
(2061, 233) has 45 valid NDVI values. Class 10 excludes 36 with cloud
screening. The first pixel has red DN 2,096 and near-infrared DN 1,857.
Subtract 1,000 from each and divide by 10,000 to get reflectances 0.1096
and 0.0857. NDVI is −239 / 1,953 before rounding to float32. At
(2499, 5117), another 9 × 5 crop spans the row 5120 tile boundary.
Twenty positions have no data, leaving 25 valid ratios without screening.

The [NDVI subset check](../oracles/ndvi_measurement.py) uses the raw
uint16 red and near-infrared pairs. The common quantification factor
10,000 cancels in the ratio. Add each band's signed integer offset before
dividing and round once to float32. For cloud screening the artifact also
holds the unique 20 m SCL cells. Locate them from the 10 m pixel centers
with Rasterio and check the exact crop and mask. With `--source`, verify
each selected resource against the pinned catalog hash and the project,
then reopen the original JP2 files independently. The original-source
check supports this T10SEG acquisition only. The generated STAC page
below tests a separate input convention.

For an exhaustive NDVI input check, hash each native tile with
[Rasterio](../oracles/sentinel_tiles.py). Use the full resolution of
each grid. A reduced JPEG 2000 overview produced SCL codes 12 and 13
that do not occur in the 30,140,100 native cells. This separate replay
keeps all 32 catalog regions and eight optical windows in revision 3.

```sh
scene=.cache/materialized/geo/sentinel2/t10seg-20240625/MTD_MSIL2A.xml
.cache/oracles/bin/python -B oracles/sentinel_tiles.py "$scene" > .cache/t10seg.tsv
sha256sum .cache/t10seg.tsv
```

The 323 tab-separated rows give the band, x, y, width, height and SHA-256
of one tile's row-major samples. B04 and B08 each have 121 tiles of
little-endian uint16. SCL has 81 tiles of uint8. The table digest with
LF endings is `d75027977268f84073ee7dd314296d7c46d4fb5b2fb29982554697f4ece02eb6`.
B08 tile 44 (zero-based, x = 0, y = 4096) exposes a packet header
ending in FF. A screened 9 × 5 crop at (725, 4217) yields 25 valid
water pixels and 20 excluded cloud pixels. The first two DNs are
2,242 and 2,062. With the two offsets applied, NDVI is −180 / 2,304.
Check the saved crop with `verify_measurement.py` and `--source "$scene"`.

The [generated STAC case](../catalog/cases/geo/geo-sentinel2-stac-offset-applied.json)
uses the older `sentinel-2-l2a` collection convention. Its page declares
`earthsearch:boa_offset_applied` as true. The original −0.1 offset is
still present in each reflectance band's metadata. The stored values
already include that adjustment. Apply the scale 0.0001 only.
At (14, 13) the NDVI is (2924 − 1307) / (2924 + 1307). Cloud screening
rejects that pixel. In the 5 × 5 region starting at (13, 13), two pixels
are missing a band. The 23 remaining ratios become 11 with screening.
The [recipe](../oracles/stac_control.py) regenerates all 6,436 bytes.
The [local transport](../src/purejsimage/stac.ts) serves only the page
and pinned files. Run the offline collection to check the STAC search,
tile ranges, native samples and both NDVI windows without a network.

The reference computes reflectance from the declared coefficients. For
these files it can use exact integer numerators before division. Sentinel-2
uses `(DN + band offset) / 10000`. Landsat uses `(11 * DN - 80000) / 400000`.
The common denominator cancels in [NDVI](https://www.usgs.gov/landsat-missions/landsat-normalized-difference-vegetation-index)
and [green and near-infrared NDWI](https://custom-scripts.sentinel-hub.com/custom-scripts/sentinel-2/ndwi/).
Both use difference divided by sum. NDVI takes near infrared first and red
second. NDWI takes green first and near infrared second. A zero sum is
missing. True color uses red, green and blue. False color uses near infrared,
red and green. A missing channel invalidates the whole RGB sample. Temperature
uses the ST_B6 (TM/ETM+) or ST_B10 (OLI/TIRS) scale and offset in kelvin.

The oracle maps each spectral pixel center through world coordinates into
the quality grid. The mask codes are 0 unflagged, 1 cloud or shadow and 255
unavailable. Sentinel-2 [classes](https://custom-scripts.sentinel-hub.com/custom-scripts/sentinel-2/scene-classification/)
3, 8, 9 and 10 give 1. Classes 0 and 1 give 255. Landsat QA_PIXEL bits
1, 3 and 4 give 1. OLI also checks bit 2. Fill bit 0 takes precedence. If `maskClouds` is
true, both 1 and 255 exclude the pixel from the numerical outputs. The
Sentinel-2 crop at (13, 21) runs both ways to test odd origins and screening.

The small crops store every value, with JSON null for missing float samples.
Two SHA-256 digests cover **all** crops, concatenated in window order, then
layer order, then row-major pixel order. Each digest has its own evidence.

- `samplesSha256` covers uint8 masks and little-endian float32 measurements,
  with interleaved RGB channels. Canonicalize negative zero to positive zero
  and every NaN to the bits `0x7fc00000`.
- `rgbaSha256` covers RGBA8 pixels rendered from the float32 arrays and mask
  codes. Missing pixels are transparent black. Unflagged mask pixels are
  black and flagged pixels are white. Map RGB linearly from 0 to 0.3.
  Interpolate the reference's equally spaced display colors over −1 to 1
  for indices and 270 to 330 K for temperature. Clip to the display range
  and round halves up. These colors are display choices.

The runner also checks units, dimensions, crop origin, pixel registration,
affine and EPSG code. Each output layer counts toward the frame and pixel
limits. No large image bytes or rendered derivatives are stored in Git.

### Sentinel-2A over California

For [T10SEG](../catalog/cases/geo/geo-sentinel2-t10seg-20240625.json), the
Google Cloud generation pins each object. Rasterio compares GDAL's SAFE
subdatasets with direct JPEG 2000 reads, including the grid and native type.
Both paths use GDAL and count as one oracle. The 24 layers include the twelve
native spectral bands, aerosol optical thickness and water vapor on three
grids, and classes and cloud and snow probabilities on two grids. The
[product XML](https://sentiwiki.copernicus.eu/web/s2-products) supplies the
class labels and quantification values. Keep probability zero valid and use
the class layer to screen for coverage.

At (13, 21) on the 10 m grid, red and near infrared have raw values 2464 and
2246. After the offsets and scale, the reflectances are 0.1464 and 0.1246.
Their normalized difference `(NIR - red) / (NIR + red)` is about -0.08044.
That is a calibration example without quality screening. The real JP2 files
use one part per tile. They do not exercise split tile parts.

### Packed vegetation and thermal products

The [packed product oracle](../oracles/mission_products.py) checks five
files in four cases. Each array has three 7 × 3 selections, including a
validity transition and the bottom right edge. Each selection checks raw
int16, unpacked Float32, validity and dimensions. Pass the case ID to
`oracles/regions.py --case` after sync. These cases complement the
131 optical and radar windows above.

| Case | Reference |
| --- | --- |
| `geo/geotiff/mod13q1-2024177-h08v05` | Rasterio reads both NDVI and EVI grids. The [MOD13Q1 product](https://doi.org/10.5067/MODIS/MOD13Q1.061) uses a divisor of 10000. Check the full affine and retain negative indices down to −0.2. |
| `geo/netcdf-4/slstr-s3b-20240630` | Sentinel-3B SLSTR nadir land surface temperature from LST_in.nc. |
| `geo/netcdf-4/noaa20-viirs-20260918` | NOAA-20 VIIRS land surface temperature from JPSSRR_LST, including valid_range exclusions. |
| `geo/netcdf-4/goes16-c13-2024177` | GOES-16 ABI CONUS channel 13 top-of-atmosphere brightness temperature. Signed storage retains −1 for the unsigned fill code. |

The thermal cases use netCDF4's automatic masks and compare its unpacked
values with the file's scale and offset evaluated in double precision.
Physical samples round once to Float32. The adapter uses the library's
explicit measurement functions. No navigation, cloud filtering or
affine grid is assumed for these three products. All four cases remain
upstream-only pending asset rights review. Planetary Computer access
signatures are temporary and never form part of a pinned URL.

### Landsat 4, 5 and 7 over California

The three path 044 row 034 scenes use the TM or ETM+ layouts. The
selection includes the MTL, six reflectance bands, QA_PIXEL and ST_B6.
The reference checks all four pixel centers, six reflectance masks
against QA fill, and the Level-2 coefficients. Bit 2 carries no cirrus
flag here. The local cache keys use the SHA-256 of each original file.
Signing follows the same rules as Landsat 9.

### Landsat 9 over California

For [path 044, row 034](../catalog/cases/geo/geo-landsat-lc09-044034-20240625.json),
the initial sync obtains temporary access to public files through the
[Planetary Computer signing service](https://planetarycomputer.microsoft.com/docs/concepts/sas/).
The catalog stores unsigned addresses. Rasterio reads all 19 GeoTIFFs and
compares each corner center with the MTL. Reflectance and temperature use
the Level-2 parameter groups. See the [Collection 2 band scales](https://developers.google.com/earth-engine/datasets/catalog/LANDSAT_LC09_C02_T1_L2)
and [USGS quality flags](https://www.usgs.gov/landsat-missions/landsat-collection-2-quality-assessment-bands).

At (3500, 3200), ST_B10 is 42499, or 294.26243198 K. At (6602, 1199),
SR_B4 is 10919 while ST_B10 is zero and ST_QA is -9999. The red pixel is
valid. Both thermal samples are missing. Each thermal layer uses its own mask.
The two optical acquisitions share a date, June 25, 2024, but use different
grids. Matching pixel indices across sensors does not identify a location.

### Sentinel-1 IW swath seams

An extra [Rasterio and NumPy check](../oracles/sentinel1_iw.py) uses
[the German SLC archive](https://registry.opendata.aws/sentinel1-slc/).
The acquisition is
`2021/06/01/S1A_IW_SLC__1SDV_20210601T051639_20210601T051706_038142_048071_006F.SAFE`
in `sentinel1-slc.s3.eu-west-1.amazonaws.com`. Contains modified Copernicus
Sentinel data 2021. Keep the original manifest, product and calibration
XML files and six signed complex TIFFs in their SAFE paths. Run
`.cache/oracles/bin/python oracles/sentinel1_iw.py path/to/product.SAFE > iw.json`.
With the pinned Python tools the JSON SHA-256 is
`b52283b0367b5604984616ef044c984c53b6bd2824e1fcf9f2eb206e3fcdfe23`.

For each of 48 windows, open the named swath and polarization. Compare
`readSentinel1IwRegion(dataset, region)` with all six arrays in `expected`.
JSON null represents missing power. Source lines use the nearest burst
center, with earlier ties. Power uses the squared magnitude of the
complex sample divided by the squared gain, interpolated in range and
azimuth time. The mask uses the original annotation bounds. Only the
required ranges were verified, so this acquisition stays outside the
full-file catalog and its totals.

### Sentinel-1A IW2 VV burst subset

The [Rosamond case](../catalog/cases/scientific/scientific-sentinel1-rosamond-iw2-vv-20221016.json)
uses Liang Yu's [OPERA COMPASS test archive](https://doi.org/10.5281/zenodo.7668411).
The matching XML and nonempty TIFF identify IW2 VV. Keep those two archive
members together. The archive also has empty measurement files. The selected
TIFF contains signal in the sixth burst only. Rasterio reads complex64
windows and tifffile with imagecodecs decodes each corresponding LZW strip
independently. At (12000, 8294), the stored pair is (38, 5) and its squared
magnitude is 1469. This is uncalibrated signal power.

ElementTree reads the nine burst times and 13,572 pairs of line bounds.
The bounds describe the source acquisition. They do not guarantee a nonzero
sample in this derived subset. X is relative slant range and Y is a stored
line index. Overlapping bursts have no single continuous azimuth axis here.
The test makes no claim about stitching, backscatter calibration or geocoding.

## IRIS reflectivity

For the one-byte CAPPI product in `iristest.dat`, `oracles/regions.py` first checks
all 68,120 Rasterio samples and mask bits against the stored south-first bytes.
Rasterio 1.5.2 with GDAL 3.12.2 marks code 255 as invalid and converts 0 to
−32 dBZ. The original 5 × 3 window at (102, 111) contains only code 0.

The [Vaisala IRIS Programming Guide, section 4.4.31](https://ftp.sigmet.vaisala.com/files/manuals/10.3.0/IRIS-Programming-Guide.pdf#page=82)
distinguishes product data from ingest data. Code 0 means missing and 255 means
unscanned. Both become −9999 with a false validity bit. Codes 1 through 254 give
`(code - 64) / 2` dBZ, with 254 indicating at least 95 dBZ. Revision 2 keeps the
original window and adds windows containing the weakest and strongest returns.
The affine comes from the GDAL IRIS driver. The source does not declare point or
area registration. The input hash and redistribution policy are unchanged.

## `rgba8-decoder-v1`

Row-major, top-left-origin RGBA bytes normalized directly from the decoder's pixel blocks. Gray is
replicated into RGB and missing alpha is opaque. Integer and floating-point samples use the
documented decoder display range. File orientation and ICC/NCLX color transforms are not applied.
This is the runner's reproducible raw-decode fingerprint; it must not be mistaken for a
color-managed display result.

The hash envelope begins with the ASCII bytes `rgba8-decoder-v1` followed by a NUL byte. Each frame
then contributes its zero-based index, width, and height as unsigned 32-bit big-endian integers
followed by tightly packed RGBA bytes. Hash these bytes directly, never a PNG or other codec
re-encoding.

## `rgba8-srgb-v1`

Row-major, top-left-origin, unpremultiplied RGBA bytes after an explicitly recorded orientation and
color-management policy converts the result to sRGB. This canonical form is reserved for certified
comparisons and is not currently emitted by the PureJsImage compatibility worker.

## `ndarray-v1`

Record dtype, shape, named axes, byte order, and contiguous row-major bytes. Hash normalized metadata
separately from array bytes.

Expected rejections are contracts, not any-error passes. They record the operation, allowed error
codes, whether the format must have been recognized, and stable message fragments. An unsupported
format only satisfies a rejection when the case explicitly permits non-recognition.
For a negative geo case tagged with a reader, the worker calls only that reader's
probe and preserves its error code. A missing reader or zero confidence cannot
satisfy an `INVALID_INPUT` contract. Automatic discovery still tries other
readers when an unrelated probe fails.

## `metadata-json-v1`

Sort object keys deterministically, normalize numbers and strings, and omit volatile paths and
timestamps before hashing.

Lossless decoders may require an exact canonical SHA-256. Lossy or color-managed paths record
maximum absolute error, RMSE, per-channel tolerance, and alpha exactness, or use structural
comparison when portable pixel identity is not meaningful.

Animation expectations record canvas size, frame rectangles and hashes, delays, disposal, blend,
and loop count. PureJsImage-specific results use `pass`, `known-unsupported`, `known-failure`,
`crash`, or `timeout` under `expectations/purejsimage/`, never in generic validity.

## Scientific regions

A `regions` comparison requires a successful independent measurement and an
explicit region read. Use zero-based pixel indices, an ordered pair of display
axes and one fixed index per remaining axis. For a one-dimensional series use
one display axis, set `x` to the start index and `width` to the length, and
set `y` to zero and `height` to one. The worker requests the original axis
through `readSeries` and checks the absolute positions and lengths of all chunks.
When axes are known, supply every length. The harness checks named axes and lengths, units, linear origins and
steps. It checks display order through the requested samples. Coordinate
comparisons allow a relative error of 1e-9. Zero origins must match exactly.

Use the primary geospatial level and band zero within the selected view.
`pixelToWorld` stores the Rasterio affine coefficients in row order
`[a,b,c,d,e,f]`. The mapping is `(a*x+b*y+c, d*x+e*y+f)` at pixel corners
unless `pixelRegistration` is `pixel-is-point`. For a point grid use the
coordinates of the first sample as the origin. The Rasterio recipes use
`ds.xy(0, 0)` for point grids, including HGT. The netCDF recipe checks that both
coordinate vectors are uniform before deriving a node transform. The adapter
maps the X and Y roles to the dataset's named dimensions, such as lon and lat.
Tolerance is 1e-10 times the larger of one and the absolute coefficient.
A geo `validMask` is row-major with true for valid pixels. Compare both the
no-data marker and the validity inferred from the returned samples with
Rasterio's mask. This checks scalar no-data behavior. Separate bitmap masks
and alpha semantics need their own profiles.

Use `geo.pixel-space` only for an explicit comparison of native arrays without
an affine grid. The worker reads the geo document's `pixelSpace` arrays and
fails if they are missing. It never substitutes a pixel read for a failed
world-coordinate check. This profile requires named axes and excludes
registration and transforms. A scalar array can carry a no-data marker even
if the file lacks a map transform. Check its `noDataValue` and compare every
validity bit to the independent mask. For unregistered RMF files, the first
native array is the stored palette index or the red channel. The GCP-only GeoTIFF
checks the stored pixels without fitting a warp. The irregular NetCDF case
also checks both coordinate vectors against netCDF4. Set `coordinateType`
to `lookup` and record every coordinate in `lookup` in storage order, up to
4,096 numbers per axis. The length and each value must match exactly.

For `geo/geotiff/byte-rpc-tif`, compare the original 5 × 3 window at (6, 7),
the lower right corner and all 400 native bytes against Rasterio and tifffile.
GDAL reports all pixels valid with no no-data marker. Check that the reader
adds no marker. Require `geo.pixel-space` and `geo.rpc-only`. The expected
`rpcTagSha256` hashes the 92 original doubles from TIFF tag 50844 in
big-endian binary64 order. Compare them separately with the decimal fields
from [GDAL's RPC domain](https://gdal.org/en/stable/development/rfc/rfc22_rpc.html)
at relative tolerance 1e-14. The consumer digest must match exactly.
The file has no affine tags or CRS. Treat GDAL's identity as a placeholder.
The check does not evaluate the rational polynomials or verify reprojection.

The historical ID `geo/netcdf/netcdf4-grouped` identifies Unidata's NetCDF-4.0
record test. It contains root variables only. netCDF4 reports two records on
the unlimited `Dr` dimension. The HDF5 placeholder has length zero. Keep the
original `br2` samples, use index coordinates and compare the second record
of the rank-three selections. When a dimension occurs twice, append `#` and
its zero-based storage axis number to both IDs. The seven selections cover
five native numeric types. Obtain masks before disabling automatic netCDF4
masking and compare the raw values with the default fill markers.

The generated `geo/geozarr/int16-2x3` array has no Zarr v3 `dimension_names`
or GeoZarr convention declarations. Its `_ARRAY_DIMENSIONS` labels are
`y`, `x` in storage order. GDAL reports no registration. Keep the original
`geo.crs` and `geo.affine` tags with `geo.unverified-registration` to track
the raw attributes. Require their exact contents in the report and reject
any map grid or spatial reference. The explicit `pixelSpaceOnly` reader
checks the entire array, the last two samples on the bottom row and the last
column against Rasterio and Zarr. Zero is the GDAL no-data marker here.
This comparison makes no claim about coefficient order, pixel registration,
the CRS or draft GeoZarr conformance. Geographic checks never retry as pixels.

The Northwood numeric grid has one measurement per cell. The [GDAL driver](https://gdal.org/en/stable/drivers/raster/nwtgrd.html)
also produces three display bands. Keep the original red selection in
`display` and read band 4 in `grid` at the same coordinates. A second
numeric window at the upper left includes both missing and valid cells.
Compare the float32 samples, band 4 mask, no-data value and grid edges.

For BSB charts, compare the zero-based indices from Rasterio’s default RGB
palette. Check `ds.gcps` and `ds.transform` separately. The two registered
charts have three or four control points and a fitted affine. The fit can
be approximate. `rgbsmall_index.kap` has no control points and Rasterio
returns the identity fallback. Use `geo.pixel-space` for that chart.

For the single-block NITF 2.0 C1 image `U_1050A.NTF`, Rasterio checks the
one-bit metadata, all 1,048,576 mask entries, four crops and the complete
array. Both 0 and 1 are valid. Pillow reads the same compressed bytes in
a temporary in-memory TIFF with Group 3 two-dimensional coding and MSB
first. GDAL and Pillow can share libtiff. As a separate check, the expected
code at zero-based column x and row y is 1 when x + y ≥ 1024 and 0 elsewhere.
The stored SHA-256 covers one byte per code, in row order. The file has no
map registration.

For the two multi-image NITF cases, open each image with Rasterio's
`NITF_IM` selector. The first image is blank. The second checks the JPEG or
JPEG 2000 payload. Dataset IDs start at `image-1` in file order. The SAR
case compares interleaved real and imaginary float32 samples in pixel space.
Its four identical reported corners cannot locate distinct pixels.

For classic NetCDF planes with named `x` and `y` dimensions and no spatial
coordinate variables, the recipe checks `index` coordinates and raw samples.
It transposes an X-first plane into rows and keeps fixed dimensions by name.
The five-dimensional fixture also checks the raw time vector, including its
uninitialized fill values. A single spatial coordinate never qualifies as an
index-only pair.

ASCII Grid stores text. For a consistent sample type, the Rasterio recipe
sets GDAL's `AAIGRID_DATATYPE` to `Float64` for both integer and decimal
tokens. When GDAL defaults to an integer type, replay also compares the
samples, no-data value and validity mask with that default read.

The generated [OME-NGFF 0.5](https://ngff.openmicroscopy.org/0.5/) image
uses a Zarr v3 group with the array at level `0`. The Python recipe uses
Zarr to open the group, follows the multiscale path and checks the array's
dimension names against the image axes. It reads all six signed samples
and checks scale and translation. X starts at −3 µm with a 0.25 µm step.
Y starts at 7 µm with a 0.5 µm step.

For a numeric selection, record the returned sample type and tightly packed
row-major values, interleaved by component. Use JSON null for an expected NaN.
The default absolute tolerance is zero. Record a nonzero tolerance only with a
reason such as JPEG rounding. A digest covers the same layout encoded in
big-endian sample bytes, without padding or headers. Use a digest for 64-bit
integers outside JavaScript's safe range. A digest must occur in the evidence.

The harness reassembles scientific blocks and native-endian geospatial tiles
into a maximum 32 MiB region. It rejects truncated, overlapping, missing or
out-of-window blocks. Optional processing selects a DICOM series, detector
segment, physical or scaled samples, mass window or lifetime gate. An event
window is specific to a region. A spectral reduction uses the stated calibrated
interval and sum or mean. Compare the resulting arrays before color mapping.

For registered grids, `selection.sourceBands` lists zero-based bands in
output order and defaults to `[0]`. Store one value per selected band per
pixel. A scalar validity mask requires a single selected band.

The GDAL files `cint16.tif` and `cfloat32.tif` each contain one complex
sample per pixel. Select `[0, 1]` to check the real component followed by
the imaginary component. Rasterio 1.5.2 reads both files as complex64.
For `cint16.tif`, the stored type in `ds.dtypes[0]` is `complex_int16`.
Revision 3 restores signed 16-bit components after an exact round trip.
For `cfloat32.tif`, keep float32. The replay also checks that all cells
are valid. Both files have zero imaginary values throughout. They cannot
detect a decoder that replaces imaginary components with zero.

For GTX, NTv2 and point-registered BYN grids the affine starts at the first
node. Use Rasterio’s `xy(0, 0)` for its location. These GDAL drivers provide
the outer corner in `transform` and omit the point registration tag. The
[BYN specification](https://webapp.csrs-scrs.nrcan-rncan.gc.ca/geod/tools-outils/sample_doc_files/NRCan_Geoid_GridFormat_EN_2023.pdf)
distinguishes point and mean samples at byte offset 76. Preserve the original
no-data marker for metadata checks. Compare float32 samples to the marker
rounded to float32, with no tolerance for neighboring values.

## Replaying the independent measurements

The [offline script](../oracles/regions.py) reads only materialized files.
It checks input lengths and hashes, the reference implementation version,
all selected samples and recorded axes. It fails on drift and never rewrites
the catalog. The [tested environment](../oracles/environment.txt) records
the optional Python 3.12.13 environment on Linux x86-64. Rasterio 1.5.2 used
GDAL 3.12.2. Shared libraries and platform wheels can affect results.

```sh
python3.12 -m venv .cache/oracles
.cache/oracles/bin/python -m pip install -r oracles/environment.txt
npm run corpus -- sync --collection numeric-smoke --offline
npm run corpus -- sync --collection verified-measurements-smoke --offline
.cache/oracles/bin/python oracles/regions.py --local
.cache/oracles/bin/python oracles/test_regions.py
```

The two offline collections cover 65 distinct cases. The larger run
downloads several gigabytes including medical data under
pending privacy review. Use an isolated, approved environment. After sync
there is no network requirement. Use `--case <id>` to check one measurement.

```sh
npm run corpus -- sync --collection oracle-replay
.cache/oracles/bin/python oracles/regions.py
```

For example, the Leica recipe reads the XML byte increments and the memory
block directory. The first row starts at byte 719965 plus 256 X bytes,
256 times 512 Y bytes, three times 1048576 Z bytes and 262144 channel bytes.
The second image changes the Z increment. FITS values with a scale or offset
use the original Astropy array and header in double precision. NiBabel applies
the NIfTI slope and intercept. The MIB hot pixel uses RosettaSciIO's detector
orientation. The BCF test sums energy channels in the inclusive 1.747 to
1.758 keV interval with a float64 accumulator.

Two revision 2 cases use the instrument metadata to interpret RosettaSciIO 0.16.0 results.

- The Renishaw StreamLine file declares a column-major map in WMAP. The recipe compares
  every spectrum with the native DATA block and maps it using the X and Y stage coordinates
  in ORGN. At X index 16, Y index 19 and Raman index 197 the native value is
  1606.1759033203125. Flattening the displayed array in row order selects a different spectrum.
- The StackBuilder DM3 contains calibration tags for X and Y. Its third dimension is a slice
  index. The recipe checks `coordinateType` so a reader cannot substitute a physical Z scale
  for an uncalibrated axis. The same ten native samples and both XY calibrations still apply.

The separate `published-regions` collection transcribes 87 independently
measured selections on 75 datasets from the
[pinned reference catalog](https://github.com/a-r-d/PureJsImage/blob/c155168a0dd82e3e5ed0d14ee1d215b45450a589/benchmark/scientific-readers/reference-catalog.ts).
The case notes identify the zero-based selection index, original software or
byte-level method and operation. A `reference-` version identifies the record
when the original tool version was unspecified. These values were checked
against the cited input identities and replayed through the consumer. The
original tools for these 75 cases were not rerun here. The EIGER case
also has a new local check of the published selection and four extra
crops. This gives 561 local Python cases, including 560 outside the
published collection. A single measurement covers its stated view and
cannot certify the entire dataset.

## Additional measurement profiles

The [additional recipes](../oracles/additional.py) cover 293 datasets across
88 families. Each case records the implementation, package version and replay
operation. Use `oracles/regions.py --case <id>` with the same Python environment
as above for either replay operation. The script checks every input hash before
calling a reader. It compares all expected fields and the evidence record.
Warnings from upstream tools can include missing optional display plugins,
absent ancillary metadata and date parsing. No display plugin is needed for
the numeric arrays. Keep the logs local.

* [Array selections](../oracles/selection.py) use up to 5 × 3 pixels or 17
  consecutive samples. The default window starts two fifths of the way
  across and three sevenths down the available range. The remaining axes
  use their midpoint. On a flat window, small planes can use a peak or
  a mask boundary. Nineteen new selections contain a single distinct
  scalar, including fill-only fields, Boolean arrays and singletons.
  They check the value, shape and type but have little power to detect
  reordering. Complex numbers use real then imaginary components.
* [Instrument signals](../oracles/signals.py) use RosettaSciIO's scientific
  image for DM3 and DM4, the first EDS spectrum for Phenom and native
  diffraction rows for BLO. Spectral axes with explicit linear calibration
  can carry the unit, step and origin. SurfaceTopography reports physical
  heights in the unit recorded in the evidence. The JPK selection uses the
  measured retrace page in stored TIFF order. Two binary64 units in the last
  place at the largest absolute selected height allow for rounding when
  scaling and offsetting. The SXM instrument captures use forward current.
* [Containers](../oracles/containers.py) select named HDF5 arrays and groups
  with h5py, including raw MINC samples and the time axis of the 4D volume.
  netCDF4 reads stored samples with automatic masking and scaling disabled.
  Rasterio reads validity separately from sample values. ecCodes unpacks
  the first rectangular GRIB field. These checks do not validate every
  acquisition or the full scientific metadata hierarchy.
* [Microscope profiles](../oracles/microscopy.py) include aicspylibczi,
  nd2, tifffile, OpenSlide and imagecodecs. The mosaic CZI uses the single
  tile of its second scene. The JPEG slide selections allow two code values
  for decoder rounding. The tiled DICOM profile reconstructs the full tile
  lattice with pydicom and drops padding beyond the declared matrix.
* For narrow profiles such as the small LIF stacks, detached MetaImage,
  forward SXM, X3P, short-delta CBF and the minimal ND2 position loop, the
  independent implementation is a byte-level calculation using NumPy and
  the file's own header. These recipes only handle the pinned layouts.
  NumPy supplies array and arithmetic operations. It does not provide a
  general vendor format reader. No expected sample comes from PureJsImage.

## Positioning and the antimeridian

Run the full corpus or select `--collection geo-positioning` to cache the files.
Then run these offline checks from the corpus root with the built library checkout.

```sh
.cache/oracles/bin/python oracles/geolocation.py > /tmp/geolocation.json
.cache/oracles/bin/python -c "import json; assert json.load(open('/tmp/geolocation.json')) == json.load(open('expectations/geolocation.json'))"
node --import tsx src/purejsimage/geolocation.ts ../PureJsImage
```

[Coordinate expectations](../expectations/geolocation.json) bind five TIFFs to
SHA-256 identities. GDAL supplies RPC transforms for both [s2p stereo images](https://github.com/centreborelli/s2p/tree/75ea354dc7de658bf696eabf11944e92c65412c5/tests/data/input_pair).
Four heights and four pixel locations per image check both directions. Coordinates
use the top left corner as (0, 0). Each Sentinel-1 GRDM polarization has 147 control
points. NumPy fits each direction independently at orders 1, 2 and 3. Rasterio's
GDAL transformer also checks order 2. Compare maximum residuals and four
locations at each order within 1e-9 degrees and 1e-6 pixels. These tolerances
measure agreement with the reference implementations, not ground accuracy.

The [WorldClim elevation grid](https://www.worldclim.org/data/worldclim21.html)
covers the globe at ten arc minutes. At Fiji the last six columns precede the
first six columns. The reference selects centers on each side separately and
reads the GDAL mask. The library has a 72-pixel source limit for this 12 by 6
window. A read spanning all 2160 columns would exceed that limit.

### Climate grids

Materialize the `climate-windows` collection using the compatibility command.
Run `oracles/regions.py` in the oracle environment to replay the checks.
`oracles/weather.py` uses netCDF4 with automatic scaling and masking disabled.
It compares raw coastal fill values and masks at three dates plus the last
corner. RASM also checks the two-dimensional longitude and latitude planes
and all 36 time values. NOAA OISST retains ascending rows and 122 daily
records. Its origin locates the center of the first sample. These checks
cover native windows without a whole-variable decode in the consumer.

The GRIB2 minimum temperature case uses ecCodes for the full 177 by 129
field digest, two windows, missing cells and the end of the statistical
interval. Hash the samples in native scan order as big-endian binary64.
The file contains a 1970 reference timestamp and an explicit 2008 interval
end. Preserve both fields. The end time comes directly from template 4.8.

## Cloud Zarr windows

The [cloud-zarr collection](../catalog/collections/cloud-zarr.json) pins 95
object paths with 88 distinct SHA-256 hashes (28,454,105 bytes). The files
stay external. Each tree contains the original metadata and the chunks needed
to reproduce the selections. A missing chunk elsewhere in these sparse trees
can read as fill. Do not use these subsets for other dates or bands.

[Zarr Python](../oracles/cloud_zarr.py) reads 52 windows of five by three
float32 samples. The comparison checks each value exactly, including NaNs,
validity masks, array dimensions, grid registration, physical units and time
coordinates. The reference derives the grid from the coordinate vectors and
checks all nodes. Resolution indices start at zero in the selected level list.

- The Sentinel-1 ascending RTC tree supplies VV and VH on three dates.
  Keep the nanoseconds as decimal strings. Some windows cross missing data.
- The Sentinel-2 reflectance tree supplies B04 and B08. Both satellite trees
  cover 120, 360 and 720 metre levels. Check the per-level transforms and
  EPSG codes. The spatial bounds of the optical product differ from the
  grid edges. Matching the declared transform does not establish the absolute
  positioning accuracy of the product.
- ARCO-ERA5 uses Zarr v2 with CF-style coordinates. Check hours 701280
  and 701304 since 1900, descending latitude, 0 to 359.75 degree longitude
  and two metre temperature in kelvin. No datum is inferred. Google object
  generation numbers pin each download. If a generation expires, keep the
  original hashes and review a new revision separately.

Sync once, then use the pinned Python environment and a built library.

```sh
npm run corpus -- sync --collection cloud-zarr
.cache/oracles/bin/python -B oracles/regions.py --case geo/geozarr/sentinel-1-rtc-32upb
.cache/oracles/bin/python -B oracles/regions.py --case geo/geozarr/sentinel-2-reflectance-26smj
.cache/oracles/bin/python -B oracles/regions.py --case geo/geozarr/arco-era5-temperature
npm run report:purejsimage -- --library ../PureJsImage --collection cloud-zarr --offline
```

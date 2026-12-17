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
axes and one fixed index per remaining axis. When axes are known, supply every
length. The harness checks named axes and lengths, units, linear origins and
steps. It checks display order through the requested samples. Coordinate
comparisons allow a relative error of 1e-9. Zero origins must match exactly.

Use the primary geospatial level and band zero within the selected view.
`pixelToWorld` stores the Rasterio affine coefficients in row order
`[a,b,c,d,e,f]`. The mapping is `(a*x+b*y+c, d*x+e*y+f)` at pixel corners.
Tolerance is 1e-10 times the larger of one and the absolute coefficient.
A geo `validMask` is row-major with true for valid pixels. Compare both the
no-data marker and the validity inferred from the returned samples with
Rasterio's mask. This checks scalar no-data behavior. Separate bitmap masks
and alpha semantics need their own profiles.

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
.cache/oracles/bin/python oracles/regions.py --local
```

The larger run downloads several gigabytes including medical data under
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

The separate `published-regions` collection transcribes 87 independently
measured selections on 75 datasets from the
[pinned reference catalog](https://github.com/a-r-d/PureJsImage/blob/c155168a0dd82e3e5ed0d14ee1d215b45450a589/benchmark/scientific-readers/reference-catalog.ts).
The case notes identify the zero-based selection index, original software or
byte-level method and operation. A `reference-` version identifies the record
when the original tool version was unspecified. These values were checked
against the cited input identities and replayed through the consumer. The
original tools for these 75 cases were not rerun here. Only the other 236
cases have local Python replay. A single measurement covers its stated view
and cannot certify the entire dataset.

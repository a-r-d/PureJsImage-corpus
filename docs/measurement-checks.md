# Check a PureJsImage build against the measurement corpus

The [measurement workflow](../.github/workflows/measurements.yml) checks an
unreleased library revision on a separate runner. Pull requests and pushes
to main use eight generated cases. The weekly and manual runs select all 29
cases. The existing [0.17 comparison](../.github/workflows/ci.yml) still
checks the published package against its original baseline. Its 45 cases
include 42 passes and three expected failures on the ENVI int16 inputs
in BIP, BIL and BSQ order. The companion revision passes all three.

## Run the offline comparison

Use Bash on Linux, Node 26 and Python 3.12.13. Start in this repository
with a clean sibling checkout of [PureJsImage](https://github.com/PureJsImage/PureJsImage).
Read the exact revision from the workflow. Switch only a disposable
checkout. Dependency setup needs the network.

```sh
set -eu
pin=$(sed -n 's/^  COMPANION_REVISION: //p' .github/workflows/measurements.yml)
library=$(cd ../PureJsImage && pwd)
git -C "$library" fetch origin "$pin"
git -C "$library" switch --detach "$pin"
npm ci
python3.12 -m venv .cache/oracles
.cache/oracles/bin/python -m pip install --no-deps -r oracles/environment.txt
.cache/oracles/bin/python -m pip check
(
  cd "$library"
  npm ci --workspaces=false
  npx --no-install playwright install --with-deps chromium firefox webkit
  npm run build
)
```

After setup run the following offline. When testing a local edit, rebuild
the library and omit `--revision "$pin"`. The report records the Git
revision when available, working tree status and the compiled tree digest.

```sh
npm run check:measurements -- --library "$library" --revision "$pin"
```

Expect eight passes each from the library and Python. The [controls](../catalog/collections/verified-measurements-smoke.json)
cover ENVI scan orders and missing units, HSpy storage, two OME-Zarr inputs
and Sentinel-2 offsets. The command also validates the catalog and generated
index, checks the [Python pins](../oracles/environment.txt), prepares the
GSF regression input and runs the independent Python tests. It requires
at least 49 tests with no skips, including the ENVI and outcome checks.
It sets
`PUREJSIMAGE_EVAL_CORPUS` to this checkout for the library's
`tests/measurement-eval.test.ts`. Only the staging test runs without
that setting. Fewer than three passing tests, a skip or an absent checkout
fails the comparison. These tests exercise the scorer with scripted
answers. Agent trials are a [separate experiment](ORACLES.md#offline-measurement-task-scoring).

## Check files downloaded by three browsers

Run from the same shell. The site tests save the extracted files under
the temporary directory. Each browser must supply both complete directories.

```sh
export PUREJSIMAGE_EVAL_CORPUS="$PWD"
export PUREJSIMAGE_MEASUREMENT_EXPORTS=$(mktemp -d)
(cd "$library" && npm run docs:build && CI=true npm run test:measurement-site)
fixtures="$library/tests/fixtures/scientific-containers"
for browser in chromium firefox webkit; do
  out="$PUREJSIMAGE_MEASUREMENT_EXPORTS/$browser"
  .cache/oracles/bin/python -B oracles/verify_measurement.py "$out/raman" --source "$fixtures/raman.wdf"
  .cache/oracles/bin/python -B oracles/verify_ome_export.py "$out/stack" --lif "$fixtures/channels.lif"
done
```

The [Raman check](../oracles/verify_measurement.py) compares embedded
samples, values and masks with the WDF. The [Leica check](../oracles/verify_ome_export.py)
reopens the Zarr directory and compares the sample values, calibrated
positions, channels and receipt against the LIF.

## Compare 29 cases

Review [acquisition rights and the independent recipes](ORACLES.md#verified-scientific-measurements)
before downloading. Use `--full` with a prepared cache. Add `--sync`
to allow fetching missing external inputs.

```sh
npm run check:measurements -- --library "$library" --revision "$pin" --full --sync
```

The [full collection](../catalog/collections/verified-measurements.json)
pins 105 paths and 104 distinct blobs. Seventeen cases have unknown
redistribution rights and stay external. The workflow caches npm and pip
dependencies across runs. It keeps acquisitions in a runner-local
content-addressed cache. No input files or detailed reports are uploaded.
The scheduled job allows 35 minutes for comparison. The declared transport
sizes have a combined 512 MiB ceiling before retries. The downloader permits
up to three attempts per object. The materialized paths have a combined
768 MiB ceiling. The archive and member hashes are checked separately
when unpacking. Python rechecks the sizes and SHA-256 of materialized files.

Each library case runs in its own process under the catalog limits.
Unavailable inputs cause a skipped Python replay for that case. Other cases
still run. The job summary separates failed comparisons, unsupported
operations, unavailable inputs, timeouts, crashes and skips. Every selected
case must pass both checks. On a local run the command prints the private
report directory under `.cache/`. Retain it locally for diagnosis.

## Historical comparison and pin changes

On 2026-12-19 the [library build](https://github.com/PureJsImage/PureJsImage/commit/3a1f7676a4b061fa7e93e156246790685924bcf9)
passed 712 of 713 cases at [corpus d175ac8](https://github.com/PureJsImage/PureJsImage-corpus/commit/d175ac8f7e93a76d24ff4476be9a0125b7906672).
Only `geo/gsc/gsc-fakegsc-gsc` remained unsupported. That was a full-catalog
comparison. The 29-case workflow runs a smaller selection.

On the same date [library ad5df7a8](https://github.com/PureJsImage/PureJsImage/commit/ad5df7a8425a338bc84cb16f7ebe088b4de93c12)
and [corpus 509015b](https://github.com/PureJsImage/PureJsImage-corpus/commit/509015b24421869c43593e0fb21449ff23718c5a)
reproduced all 713 records. Rerunning the original 701 case definitions
also matched the pre-change results, including 362 ordinary output hashes.
Both comparisons exclude elapsed time and peak RSS. The full local
measurement command with `--full --sync` passed 29 cases with each
implementation. It used cached inputs. This does not test remote availability
on the next scheduled run.

Relative to [the earlier 701 cases](https://github.com/PureJsImage/PureJsImage-corpus/commit/ed9956d09da3fb820195508898a290f1ee805313),
the focused group contains 12 new cases, 12 revised cases and five
unchanged controls. The 63 added region records include five repeats
across ENVI layouts and one across HSpy storage variants. Counting each
once gives 57 distinct regions plus five optical windows across 21 logical
datasets. Nine of the datasets are new.

To update the pair, push and verify the library commit first. Change only
`COMPANION_REVISION` in the corpus workflow and rerun these checks.
After merge, pin a compatible commit on the library main branch. For a
released build, pin the corresponding source commit so the site, examples
and evaluation tests remain available. Keep this independent of the
published 0.17 baseline. No reciprocal corpus commit pin is required.

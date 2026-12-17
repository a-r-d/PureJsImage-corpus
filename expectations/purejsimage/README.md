# PureJsImage expectations

Project-specific results belong here and may use `pass`, `known-unsupported`, `known-failure`,
`crash`, or `timeout`. They do not change generic format validity. No baseline result is committed
until it has been measured against an exact PureJsImage revision.

Run `npm run report:purejsimage` to produce a measured JSON and Markdown report. Runtime reports
record the Git state and fingerprint the exact built `dist/` tree; they are observations, not
accepted baselines. Promote a reviewed result here only when its build identity and expectations
are intentional.

The [c155168 observation](c155168.json) records an offline run of the full
catalog with four workers. It is a measured comparison, with no exemptions for
known failures. The [scientific report](../../docs/SCIENTIFIC.md) documents the
inputs and limits. To reproduce the compact file, run the harness with
`--output .cache/pinned` and copy `.cache/pinned.summary.json` here after review.
Expect new timestamps and runtime measurements.

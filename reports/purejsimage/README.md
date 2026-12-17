# Local compatibility reports

From the corpus root, run the [reader harness](../../README.md#test-purejsimage)
against a built PureJsImage checkout. The default output includes three files.

| File | Contents |
| --- | --- |
| `latest.md` | Human-readable verdicts and diagnostics |
| `latest.json` | Detailed results, reader metadata and errors |
| `latest.summary.json` | Build identity, counts, per-case outcomes and timings without raw metadata or messages |

Keep local reports out of Git. Detailed reports can include source metadata
and paths. CI uploads reports for the pinned, offline 0.17.0 collection.
The [reviewed snapshots](../../expectations/purejsimage/README.md) explain the
exact CI baseline and the separate full-catalog runs.

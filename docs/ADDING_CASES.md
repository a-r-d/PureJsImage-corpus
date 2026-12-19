# Adding cases

1. Add or reuse a pinned source record.
2. Measure every asset byte size and SHA-256. Never copy a registry hash without verifying bytes.
3. Decide storage from asset-level rights, privacy, and size. Unknown means external.
4. Add a stable slash-separated case ID, exact logical layout, bounded expected behavior, and a
   nonempty coverage reason.
5. Use only taxonomy feature claims. Add new claims deliberately.
6. For generated or mutated data, add a deterministic recipe and regenerate the content blob.
7. Run `npm run corpus -- validate`, `npm run corpus -- build-index`, and `npm run check`.
8. Report the coverage delta and vendored-byte delta in the change description.

Do not add redundant bytes solely to increase counts. Relate intentional shared blobs explicitly.

## Scientific acquisitions

Pick the smallest complete logical acquisition that exercises the intended
operation. Record the exact entrypoint and every required companion. For a
segmented detector acquisition, specify the selected segment and its limits.
For a directory store, list the metadata and every required chunk. Store explicit
URLs for each object. Check the downloaded bytes independently before admission.

An external file extracted during sync has two identities. Put the opened
file's size and SHA-256 on the asset and the upstream transport's size, SHA-256
and kind in `asset.archive`. The resolved URL and all mirrors serve the transport.
For ZIP add `member` with its exact safe relative path. Gzip and bzip2 select
one stream. Bound both input and output to 128 MiB for streamed ZIP, 32 MiB for gzip and 256 MiB
for bzip2. Keep compressed files intact when the reader opens them directly.
See the [preservation policy](PRESERVATION.md) before considering any mirror.

For a large remote ZIP, a complete local record can be the transport.
Check the central directory against the local header, member path and sizes.
Set `archive.range.offset` to the absolute offset of the local header and
`archive.range.objectBytes` to the size of the remote ZIP. In this case
`archive.bytes` and `archive.sha256` cover the selected record, including
its local header. The opened file still has its own size and digest. Sync
requires HTTP 206 with the exact range and total. A full response is rejected.
Document how the record was found. Leave these objects external and retain
the ZIP review requirement.

For numerical cases follow [the region contract](ORACLES.md). Record the
independent version, selection, axes, sample representation, processing mode
and tolerance. Add cases with a replayable local measurement to `oracle-replay`
through the taxonomy. Keep personally identifying content out of case descriptions,
sample selections, reports and commits. Use local fixtures for offline tests.

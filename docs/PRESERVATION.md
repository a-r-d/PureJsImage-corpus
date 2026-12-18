# Preserving scientific files at risk of disappearing

Our goal is to keep an exact, reproducible copy of rare scientific files when the
owner permits it and the privacy review allows it. An upstream test directory can
disappear with the last working example of an instrument.

This change implements inventory and review only. No release, LFS object or
archive deposit has been authorized. Publication requires separate approval.

## 1. Inventory and rights review

Run `npm run corpus -- build-index` to regenerate the read-only
[inventory](../generated/preservation.json). It makes no network requests.
For each transport SHA-256, follow `references[].caseId` and `path` into
[the catalog](../generated/catalog.json) for the exact member size and hash,
archive selection, URL, revision, source, credit, license evidence and privacy
decision. Multiple paths can resolve to a single object. The strictest decision
on the shared download applies. The inventory checks the current Git fixtures.
It has no record of historical release uploads.

| December 2026 inventory | Count | Bytes |
| --- | ---: | ---: |
| External file references | 773 | |
| Unique external files after extraction | 770 | 10,955,872,275 |
| Unique downloads | 745 | 10,736,745,306 |
| Downloads below 100,000,000 bytes | 737 | 2,378,258,203 |
| Eligible for review as mirrors | 91 | 1,084,984,435 |
| Larger files requiring an exception | 2 | 211,804,671 |
| Upstream only | 652 | 9,439,956,200 |

The threshold applies to each **transport**, including a compressed archive.
Below it, 764 references resolve to 761 different member hashes. Candidates
include 46 ordinary images and 45 optical satellite files. The Rosamond
archive stays upstream pending review of all its members. Size exceptions
cover the Landsat 9 SR_B5 band and Peter Zentis's
[Leica acquisition](https://zenodo.org/records/6606445). Review its embedded
metadata before public hosting. A CC0 label on a human slide does not clear
the privacy requirement.

Start rights research with `soleRightsReviewBelowCutoff`. It lists 57 cases
including ordinary formats. They have unknown rights, one dataset in the family,
no pending privacy review and only small transports. A single case indicates
limited coverage. Establish actual risk from broken links, abandoned instruments,
obsolete software, missing documentation and the availability of other samples.
Review Alicona AL3D, NT-MDT MDT, Nanosurf NID, KappaCCD KCD, Sensofar PLU and
PLUX, and Oxford EBSP first. Seek original data-owner terms or written permission.
Record the evidence and attribution at case level before changing any decision.

Keep unknown, download-only, forbidden, privacy-pending and failed reviews
upstream only. Check every file in a ZIP, including unselected members, for
rights, personal information and labeling restrictions before any mirror.
The current report blocks every ZIP pending that review. If a separate derivative
is authorized, assign it its own identity, provenance and review.

## 2. Plan storage and deduplicate across all versions

* Keep useful offline fixtures of roughly 1 MB or less in regular Git within the
  existing collection budgets. Prefer on-demand GitHub Releases for eligible
  external objects below 100,000,000 bytes. Default to preserving every eligible
  object in that group once approved. Consider rare or irreplaceable larger
  objects individually. Record the reason for inclusion or deferral.
* Before upload, inventory content in Git, every earlier release, any LFS objects
  and archive deposits. Resolve signed or temporary URLs to stable identifiers.
  Verify existing object bytes and hashes. Treat a missing or unverifiable
  listing as an incomplete preflight. Never assume an object is absent.
* Join on SHA-256 across all sources. Store a compressed transport once, under
  its full hash. Preserve its original URL and the distinct hashes of selected
  members. Reuse the same immutable location for every referring case. Check
  license, attribution, privacy, stable access and archive contents as one unit.
  Do not upload a decompressed copy that the acquisition recipe can reconstruct.
* GitHub requires [individual release assets below 2 GiB](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases#storage-and-bandwidth-quotas).
  For larger files evaluate a scientific repository with a persistent identifier
  or GHCR pinned by digest. Confirm deposit rights, retention, public access,
  cost and range support with the provider. Evaluate
  [LFS storage and bandwidth](https://docs.github.com/en/billing/concepts/product-billing/git-lfs)
  before any LFS exception. Preserve lightweight clones and offline CI.

Acceptance requires an approval manifest with each proposed object, original
URL, evidence, byte count, SHA-256, destination, credit, affected cases and
reason. Report incremental bytes and duplicates avoided. Running the planner
against the proposed inventory twice must yield zero additional uploads.

## 3. Publish only after approval and verify recovery

Upload only the approved list. Never overwrite a release asset. Download each
object from its public immutable location into a clean cache, recompute its size
and SHA-256 and re-extract every selected member. Record readback evidence.
Keep the upstream URL primary and add the verified location to `mirrors` on
each reference. Simulate upstream unavailability and checksum failure, verify
failover, rerun the offline suite and confirm another preflight proposes zero
duplicates. Stop on a changed hash and review a new revision.

Run scheduled link checks separately from PR CI. Periodically remeasure a
rotating sample from a cold cache and perform a complete audit after migrations.
Report unique mirrored bytes, recoverable datasets, sole representatives still
at risk, failures, size exceptions, exclusions and unresolved rights reviews.
Remove access promptly if permission changes or a privacy concern emerges.

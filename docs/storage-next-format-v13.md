# Storage Next writable segmented locator v13

Status: opt-in research format. V13 is the first single-run hybrid candidate
that appends packed locator data without rebuilding the complete locator at
every seal. It remains outside the normal HTTP gateway until million-scale
correctness, storage, recovery, query, and resource gates pass.

## Layout

The database keeps the existing `sealed_prefix` and `sealed_blocks` tables.
V13 replaces the per-action SQLite locator rows with
`sealed_locator_segments(first_sequence, last_sequence, level, digest, payload)`.
The table is `WITHOUT ROWID`; its primary key orders segments by their first
event sequence. Each payload uses the existing packed-locator v1 encoding and
stores sorted `(fingerprint, relative_sequence)` records. Its SHA-256 digest
binds the segment bounds, binary-carry level, and complete packed bytes.

Appending a newly sealed contiguous range builds a sorted locator segment and
applies binary-carry merges to adjacent equal-level segments. The writer then
deletes only segments consumed by those merges and inserts the replacement
segments. Sealed event blocks, locator changes, hot-row deletion, and prefix
advance share the same `BEGIN IMMEDIATE` transaction. A rollback restores all
four parts together. `GroupWriter` remains the only supported writer; a V13
candidate contains exactly one run.

## Admission and correctness

The reader loads the complete directory in its SQLite snapshot and requires
contiguous coverage from sequence 1 through `sealed_prefix.last_sequence`,
canonical descending levels, no more than 32 segments, and no more than
160,262,170 packed bytes. It validates each packed payload and digest before
serving lookups. Fingerprints remain hints: every positive result decodes the
original event and compares the exact participant/action IDs. Full recovery
checks every locator mapping and collision bucket against the sealed evidence,
then verifies the complete event chain and semantic state.

The live writer reuses a validated immutable segment directory across action
groups while SQLite `data_version` remains unchanged. A commit by another
connection forces full directory and digest admission again. A V13 seal
explicitly invalidates the cache before its in-transaction post-seal audit and
discards it on both commit and rollback, because the connection's own commit
does not advance `data_version`. Standalone recovery always loads and validates
the persisted directory; it never consumes the writer's process cache.

V13 supports full external HMAC/MMR snapshot audit and the existing anchored
incremental seal/suffix operations. The anchor and key remain caller-owned and
outside the database. Incremental verification trusts previously anchored
bytes until a complete audit rereads them. V12 remains read-only; V10, V11, and
V12 on-disk layouts are unchanged.

## Acceptance gates

The hosted online certification compares the same deterministic market stream
through V10, V11, and V13 on Windows and Linux, for short and high-entropy
identifiers. It requires FULL/DELETE durability, 256-action writer groups,
and full audited sealing of the first half before writing the second half,
followed by a full audited seal through the final head. This schedule bounds
the live hot suffix without adding more full-history seal passes. It also
requires exact independent recovery, unchanged V8 source bytes, and a sampled
workspace no larger than 1 GB. Each retained candidate
must be no larger than 20% of the matched V8 database file family. The report
also records segment count, retained packed bytes, cumulative packed bytes
encoded during sealing, peak RSS, and recovery time so the storage win can be
compared with write and memory costs.

Local small-scale tests establish format and transaction behavior only. They do
not certify the 80% storage goal or justify promotion to the normal service.

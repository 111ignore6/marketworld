# Storage Next v2 experimental hashless chain encoding

Status: opt-in research format. V1 remains frozen and is still the default. The v2 archive format and v2 sealed-range block preserve the same logical SQLite rows by deterministically reconstructing hash-chain columns during restore or read.

## Full archive stream

Archive magic is `MWARCH\x02`; frame layout, table tags, scalar encoding, column layout, selected codec, row budgets, frame checksums, footer digest, and outer ZIP container are otherwise identical to `MWARCH\x01`. The manifest format is `marketworld-storage-next-archive-v2`. Table and primary-key order remain frozen by `wire_schema.py`.

For timeline rows, v2 encodes `event_hash` as NULL and encodes `previous_hash` as NULL when the source value was NULL, or as an empty BLOB when the source held a 32-byte predecessor hash. A valid 32-byte hash cannot collide with the empty-BLOB marker. Restore uses the marker to restore the original NULL-versus-BLOB distinction, recomputes every event hash in run/sequence order using the existing hash-version contract and normalized trade rows, and writes the reconstructed chain into the private restore database. The derived final head must equal the archived `runs.head_hash`; the rebuilt database must then match all six original table hashes from the manifest and pass the normal independent semantic recovery.

The reader accepts only archive v1 or v2 manifest identifiers. V1 archives remain readable without hash reconstruction. The archive creator independently restores and compares every source row and SQLite storage class before publishing. A source using an unrecognized historical hash representation fails exact manifest comparison and is not published.

## Sealed range block

Range block version 2 keeps the existing SQLite `sealed_blocks` schema and metadata fields. The block digest uses a v2 domain; the stored codec and payload lengths describe the compressed timeline and trade streams. Its timeline payload uses the same frozen columns, with `event_hash=NULL` and the same empty-BLOB predecessor-presence marker. The block's `previous_hash` and `head_hash` anchor reconstruction at both ends. Decoding rebuilds exact row values before the existing typed row validation, locator verification, full chain audit, or rehydration sees them. Version 1 blocks remain supported and unchanged.

The APIs expose this layout only through explicit `omit_chain_hashes=True` options. The compact identity locator, SQLite page size, WAL/DELETE durability, transaction boundary, checkpoint data, source V8 file, row ordering, action receipts, and economic state are unchanged. No hash-chain rows are removed from a source database; this is a bounded encoded representation of a separately verifiable candidate.

## Single-run fingerprint locator schema v11

The direct builder accepts one active source run, so v11 stores each eight-byte fingerprint and sequence once in `sealed_action_fingerprint_rows(fingerprint,sequence)`, keyed by both values. It stores the run ID once in `sealed_prefix` and exposes the existing logical `sealed_action_fingerprints(run_id,fingerprint,sequence)` shape through a view. `EvidenceReader` and independent recovery use the view; exact participant/action IDs are still loaded from the original event and compared, including under forced fingerprint collisions. The view's lookup plans retain primary-key seeks.

V11 is an explicitly versioned, read-only offline candidate layout. Its construction requires the single-run direct builder, while the ordinary V9/V10 writer path remains unchanged. It can be independently recovered and rehydrated to V8; it is not currently an online append/seal format. The certification may optionally run SQLite `VACUUM` after construction to compact its B-trees; the resulting file still undergoes the normal independent recovery.

## Evidence and limits

The v2 stream binds compressed frames and the complete stream digest, then recomputes the exact logical chain and checks the original table digests and run head. The run head remains an in-file anchor just as in v1; v2 does not add protection against coordinated rewriting by an attacker who can also rewrite the manifest and run head. External authenticity still requires the separately managed trusted anchor protocol.

The 10,000-action hashless v2 and run-ID-free v11 results are in `performance-baseline.md`. They are feasibility evidence, not a million-action storage certification. Higher reconstruction CPU, restore latency, memory, staging disk, mixed historical hash versions, and the total 80% storage target remain open. V1 and the existing V10 locator remain the defaults until the million-scale and cross-platform comparisons show a favorable complete-storage and lifecycle result.

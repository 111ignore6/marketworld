# Storage Next wire format v1

Status: frozen initial reader/writer contract for the SN1 branch. Code definitions in storage/wire_schema.py and storage/event_blocks.py are normative alongside this document. New incompatible encodings require a new magic/version. No production SQLite schema change.

## Streams

Projection magic is ASCII MWNEXT then byte 01; full archive magic is ASCII MWARCH then byte 01. Both are followed by two one-byte indices: layout (0 row, 1 column), codec (0 Deflate/zlib level 6, 1 Zstandard frame level 3, 2 LZ4 raw block with external size). Current archive writer uses column layout. The original projection's tags remain 1 timeline and 2 action_trades. Full archive tags are separate: 1 runs, 2 participants, 3 timeline, 4 action_trades, 5 checkpoints, 6 archived_runs. Field order and primary-key order are fixed by wire_schema.py. No REAL or arbitrary object representation is supported.

Each frame: u8 tag, u32 row count, u32 raw bytes, u32 stored bytes, 32-byte SHA-256 of raw payload, compressed payload. Multi-byte frame fields are big-endian. Tag 0 terminator has three zero counts and SHA-256 over header plus every nonzero frame header and stored payload in exact order; no bytes may follow. Tags cannot decrease. Full archive keys must be strictly ascending within each table, including across frames.

Row scalar: 00 NULL; 01 signed big-endian i64; 02 u32 byte count + UTF-8 text; 03 u32 byte count + BLOB. Empty TEXT/BLOB and NULL are distinct. Row layout concatenates scalars in row-major order. Column layout uses u32 byte length followed by a column payload for every field. Column payload tag 0 plain scalars; 1 u32 dictionary cardinality, u8 bit width, typed dictionary scalars, bit-packed references; 2 u8 width, i64 base, packed nonnegative offsets; 3 u8 width, i64 first, packed zigzag differences for remaining rows. Packed integers are least-significant-bit first in a little-endian bit stream with zero final padding. Width zero represents all zeros. Integer offsets/deltas may require up to 65 bits; reconstructed values must fit signed i64. Encoder selects shortest candidate by encoded byte length.

Limits: 16,384 rows, 64 MiB raw, 65 MiB stored/frame. Writer defaults 4096 rows/8 MiB conservative scalar input budget, includes per-column overhead and limits SQLite row length before fetching. Full archive reader also bounds decoded scalar input budget per block. These are not hard process memory limits. Single over-budget rows fail closed; no silent truncation.

## Full archive container

.mwn is ZIP with exactly two ZIP_STORED members: evidence.mwa (MWARCH stream), manifest.json (UTF-8 JSON, up to 1 MiB). Manifest fields: format="marketworld-storage-next-archive-v1", sqlite_schema=8, stream_bytes, stream_sha256 (lowercase hex), tables object containing all six tables, each with rows (nonnegative integer) and sha256 (lowercase hex). Table SHA-256 hashes ordered concatenated typed scalar encodings of all fields; fixed field count and tagged length encoding make this unambiguous. Stream digest covers the complete stream including footer. No nested ZIP compression.

Archive scope is all logical rows in one current V8 DB (or an isolated V8 snapshot containing exactly one terminal run), not file-page image, not recursively referenced historical ZIPs; indexes and triggers are recreated by current V8 schema. Unknown source tables/columns refused. Restore inserts runs with zero head then appends original timeline rows so original triggers build the head; exact expected heads must match. FK, original hashes, checkpoint blob SHA-256, normal RunManager recovery, table digests before/after recovery and manifest counts verified. Creation additionally compares raw values and types with source snapshot. Empty DB refused unless archived-run catalog is nonempty. Publish staged file with no-overwrite hard link, source retained. Filesystem support required; directory crash-durability guarantees not yet certified. No external signature or authenticity against coordinated tampering. Only trusted offline archives; keep existing V8 ZIP/reclaim path. Explicit per-run Storage Next reclaim is a candidate using the same v1 format and unchanged V8 catalog; no new wire tag or archive manifest field.

## Compatibility and open gates

Projection v1 is distinct from archive v1. Legacy V8 ZIP remains supported separately. No automatic migration or deletion, no .mwn reclamation yet. Reader and writer on this branch support current V8 schema, not arbitrary future database versions. Historical v4 hash-format compatibility across earlier intermediate development commits needs dedicated fixtures; do not claim all historical development DBs certified. Test on Windows, high-cardinality and multi-tick data, large checkpoints and 1m actions; measure full staging disk/RSS and crash behavior.

## Native implementation compatibility

The optional Rust kernel implements the same v1 packed integer representation, including 65-bit widths, exact byte length and zero padding. It is not a new codec ID, compression backend or format version. Python remains the reference; encoder choice retains the original shortest-candidate tie order. Golden vectors, eager-v1 comparison and differential tests are required for any later replacement.

Kernel 0.2 whole-column backend uses the existing v1 format and codec IDs. Its ABI is separate from wire version. Native entry bounds column count to 64 (all frozen v1 tables are within this), rows, raw and expanded conservative scalar bytes. Valid archive v1 blocks written by the bounded writer satisfy these limits; pathological pre-budget projections may require the Python reference reader. No silent native fallback. Python remains the compatibility reference.

Historical development compatibility: schema-v6 writer commit 20590925 tagged semantic v3-style hashes as v4. The reader recognizes that original canonical compact payload/request representation and textual receipt on raw-v4 mismatch. Existing hashes are not rewritten. The current writer and wire schemas are unchanged; this does not certify all historical development snapshots or redesign the hash domain.

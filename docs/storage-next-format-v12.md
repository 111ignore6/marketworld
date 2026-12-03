# Storage Next V12 packed locator candidate

Status: isolated, read-only migration candidate. V12 is not the normal MarketWorld writer format. Schema 10 and 11 remain the only writable hybrid layouts; the normal operating backend remains V10 as specified in `AGENTS.md`.

## Database schema

V12 is a single-run copy of a fully recovered V11 database. It replaces `sealed_action_fingerprint_rows` and its `sealed_action_fingerprints` view with one `WITHOUT ROWID` table:

```sql
CREATE TABLE sealed_locator_pack (
    slot INTEGER NOT NULL PRIMARY KEY CHECK(slot=0),
    row_count INTEGER NOT NULL CHECK(row_count>=0),
    maximum_sequence INTEGER NOT NULL CHECK(maximum_sequence>=0),
    payload BLOB NOT NULL,
    payload_sha256 BLOB NOT NULL CHECK(length(payload_sha256)=32)
) WITHOUT ROWID
```

The table contains exactly one row at `slot=0`. `row_count` and `maximum_sequence` repeat the dimensions inside the payload header so the reader can reject mismatched metadata. `payload_sha256` is SHA-256 of the complete BLOB; it detects accidental or malicious payload changes relative to this row but is not an external authenticity anchor.

## Packed payload v1

All integer fields are unsigned big-endian. The fixed 22-byte header uses Python `struct.Struct(">8sBBIQ")`:

| Field | Width | Meaning |
|---|---:|---|
| magic | 8 bytes | `MWPLI1\0\0` |
| prefix length | 1 byte | Number of leading fingerprint bytes represented by the bucket directory; currently 0, 1 or 2 |
| sequence width | 1 byte | Fixed bytes per sequence; 1 through 8 |
| row count | 4 bytes | Number of locator entries; at most 10,000,000 |
| maximum sequence | 8 bytes | Greatest sequence represented; at most `2^63-1` |

The header is followed by `2^(8 × prefix length) + 1` unsigned 32-bit offsets. Each offset is an entry index into the row area. The first offset is zero, offsets are monotone, and the final offset equals `row_count`.

Each fixed-width row stores the fingerprint suffix followed by its sequence. The suffix width is `8 - prefix length`; sequence width is the smallest positive byte width that can represent `maximum_sequence`. Rows are strictly sorted by the complete 8-byte fingerprint and then sequence. Repeated fingerprints are allowed for hash collisions; repeated `(fingerprint, sequence)` pairs are rejected. Sequence values must be in `1..maximum_sequence`.

The writer chooses the directory prefix length that minimizes `row_count × (8 - prefix + sequence width) + 4 × (2^(8 × prefix) + 1)`, with ties preferring the smaller prefix. This layout is immutable after publication. Format admission checks the magic, canonical dimensions, exact payload length, directory endpoints and coverage, sorted records, and sequence bounds before lookup.

## Read and verification contract

The V12 reader verifies the SQLite row count, maximum sequence, payload length and SHA-256 before opening the packed format. A fingerprint match yields candidate sequences only. The caller must still read the original timeline record and compare the original participant ID, action ID and fingerprint; fingerprint equality alone never proves identity. Candidate lookup fails closed if a collision bucket exceeds its configured bound.

Independent recovery validates the existing sealed range catalog, decodes every sealed block, verifies the original event hash chain and locator coverage, checks hot events, and replays into the existing RunManager state validator. The packed index is derived data and never replaces the original timeline evidence or its full recovery checks. V8 rehydration reconstructs the timeline before removing the V12 table and publishing a new V8 copy.

## Migration and trust boundary

Run `marketworld migrate-v12 --database <v11-source> --output <new-v12-candidate>` only on an offline V11 file while excluding all non-cooperating mutators. The migration retains the source, fully recovers it, backs it up to a staged file, encodes the sorted V11 rows, checks SQLite foreign keys and integrity, vacuums, and requires exact independent recovery equality before non-overwriting publication. A V10 or V11 external anchor does not authenticate the rewritten file. After migration, the existing HMAC/MMR API can create or fully audit a fresh V11/V12 anchor against its matching V8 source. The token and key remain caller-owned and must be stored outside the candidate. Migration does not create or publish an anchor; until the caller retains a fresh token, the output has no external authenticity anchor.

Anchor creation and full audit both perform a complete exact evidence comparison and independent semantic recovery. They authenticate a particular file snapshot after those checks; they do not prove that old bytes remain unchanged later without a new full audit. Incremental extension and suffix-sync operations support schemas 9, 10 and 11; V12 still has no append, reseal, rollback, or crash-recovery writer protocol.

The million-action Windows/Linux file-family, independent-recovery and full external HMAC/MMR snapshot-anchor gates passed in [run 47009247063](https://github.com/111ignore6/marketworld/actions/runs/47009247063). V11 and V12 anchors each covered 977 blocks on the same one-million-action source; temporary key/token files were deleted before artifact collection. The packed layout remains a disposable read-only candidate. `WRITABLE_VERSIONS` deliberately excludes schema 12, and operator checkpoint/seal commands reject it. Keep the verified V11 source and any caller-owned external token/key. Do not promote V12 until append, reseal, rollback, and crash-recovery guarantees are implemented and certified.

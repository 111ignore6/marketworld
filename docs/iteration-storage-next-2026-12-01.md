# Storage Next — event block prototype
2026-12-01. Candidate branch work/storage-next; SQLite schema v8 remains authoritative.

## Scope
A bounded binary projection of timeline and action_trades, preserving SQLite NULL/int64/TEXT/BLOB, all original hashes, every field and key order. Row and column layouts use the same data. Columns adaptively choose plain, dictionary/bit-packed IDs, frame-of-reference integer offsets, or zigzag delta/bit packing by encoded length. Every block has a SHA-256 of its uncompressed bytes, a capped raw/stored size, and an ordered stream checksum footer. No pickle, no implicit database migration, no deletion, no online dual write. Consume the entire stream before accepting it. Internal checksums detect accidental damage, not malicious rewriting; trusted external digest/signature remains required for authenticity. This is an evidence projection, not a full restorable archive: run metadata, participant registry, checkpoints, indexes and archive catalog remain in SQLite.

## Experiment
Optional extra only: python -m pip install -e ".[dev,storage-next]". Runtime Python 3.12 stays supported; Zstandard and LZ4 are not core dependencies. Compare row/column × Deflate 6 / Zstd 3 / LZ4 block, 4096 rows per block, three rotated repeats on the same read-only transaction. Measures end-to-end export and verified decode separately; exact equality and storage-class equality checked outside timed decode. Dedicated CI produces matched 10k actions/5k fills and multi 20k actions/10k fills reports. Scratch files removed; only JSON measurements uploaded. No production transaction speed or cold-archive size claims from projections.

## Commands
```bash
python -m marketworld.benchmarks.event_blocks --database runtime/marketworld.sqlite3 --json-output blocks.json
```
Run with writers stopped. Limit: 16384 rows and 64 MiB raw per block; exceptionally large records fail closed. Prototype does not publish or restore files into production.

## Next gates
Compare Parquet/Vortex/FSST on the same evidence, then full standalone archive with metadata and exact restore; compare block sizes and high-cardinality identifiers, real multi-tick data, 100k and million-action workloads, Windows CPU/RSS/disk. Only after restore and failure testing consider transactional sealed blocks with SQLite as authority for active state. No removal of per-event SHA-256 or changes to market rules.

# Storage Next — event block prototype
2026-12-01. Historical SN0 implementation report for work/storage-next; SQLite schema v8 remains authoritative. Following user approval, Storage Next is now the primary development direction, not a disposable experiment. Current requirements and priorities are in [storage-next.md](storage-next.md).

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

## Verification status

Code e2358fc. [Default quality workflow](https://github.com/111ignore6/marketworld/actions/runs/46571687659): Ruff and mypy passed (35 source files), pytest 200 passed / 4 skipped / 1 warning. Skips are Zstandard/LZ4 cases when optional libraries are absent. [Dedicated experiment](https://github.com/111ignore6/marketworld/actions/runs/46571687940): optional dependencies installed; Ruff/mypy passed, pytest 204 passed / 1 warning, benchmark completed successfully. Artifact 15450623057 downloaded and JSON inspected. [Ordinary performance workflow](https://github.com/111ignore6/marketworld/actions/runs/46571687731) completed successfully; this verifies the ordinary regression workload, not the Storage Next online write path.


## Measured results

Exact code e2358fc, CI 46571687940, three rotated repeats, 4096 rows/block, same read-only SQLite snapshot per workload. Bytes include stream framing and checksums, but only timeline/action_trades. Not a complete archive or online engine.

| Layout + codec | Matched bytes | Matched export ms | Matched verified decode ms | Multi bytes | Multi export ms | Multi verified decode ms |
|---|---:|---:|---:|---:|---:|---:|
| row-deflate | 881216 | 94.115 | 110.386 | 1774652 | 183.187 | 229.167 |
| row-zstd | 788808 | 63.635 | 112.908 | 1593502 | 123.322 | 215.018 |
| row-lz4 | 1137093 | 61.462 | 111.257 | 2307338 | 122.410 | 215.452 |
| column-deflate | 793217 | 121.828 | 53.410 | 1580177 | 248.866 | 106.752 |
| column-zstd | 705668 | 100.404 | 51.409 | 1412424 | 207.505 | 102.718 |
| column-lz4 | 955134 | 102.541 | 52.544 | 1914318 | 201.797 | 107.881 |

Matched 10004 timeline rows (10000 actions), 5000 fills; multi 20004 timeline rows (20000 actions), 10000 fills, four instruments. All six layouts/codecs, both workloads, every repeat passed exact row and SQLite storage class equality. Column-Zstd gives 70.5668 and 70.6212 bytes per participant action respectively. Linear 1m projection ~70.6 MB is only the evidence block, not the full archive or a million-scale measurement. Matched vs row-Deflate: 19.92% smaller, ~2.15x decode throughput, 6.68% longer export. Row-Zstd is faster to export; Python column transformation costs must be measured before online deployment. No fsync/durable commit timing in export. LZ4 is not the preferred cold codec in these samples. Full archive scope, high entropy identifiers and real multi-tick loads, memory, block sizes, Windows and million-action remain open.

## Review constraints
Freeze v1 field schema independently of the experimental layout benchmark before shipping persistent-format compatibility; the current implementation shares the schema constants with storage_layout. Writer limits encoded blocks after construction rather than guaranteeing a hard peak-memory budget; reader enforces frame bounds. Full validation requires reading through the footer. Do not remove per-event hashes or rely on this incomplete projection as an archive. No production write path or schema modification.

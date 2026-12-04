# Zstandard dictionary compression screen — 2026-12-03

## Assessment

A trained Zstandard dictionary did not materially reduce the compressed range
payloads in this exploratory sample. Short identifiers became larger after
adding the dictionary. Long identifiers gained at most 0.101% at 8 KiB, which
does not justify a persisted-dictionary format or its reader, integrity, and
compatibility rules. Keep dictionary compression out of the storage format for
now.

## API facts

`python-zstandard` trains dictionaries from sample bytes and accepts the
resulting `ZstdCompressionDict` in both compressor and decompressor objects.
Its API also exposes `as_bytes()` for persisting and reconstructing a
dictionary. These mechanics mean a durable format must make the matching
dictionary available to every reader; a dictionary ID alone is not the
dictionary content. See the [official dictionary API and training
documentation](https://python-zstandard.readthedocs.io/en/latest/dictionaries.html).

The project already lists `zstandard` as an optional dependency in the
`storage-next` extra (`pyproject.toml`). The screen added no dependency and did
not modify product code or an on-disk format.

## Local synthetic screen

Each profile used 10,000 matched pairs (20,000 durable actions) encoded into 20
range blocks with the existing `zstd-19` configuration. The dictionary
candidate compressed each same raw block with a trained dictionary and added
the dictionary bytes once. Every candidate block decoded byte-for-byte to its
input. This measures codec payload bytes only; it is not a full SQLite file
family measurement or million-action certification.

Machine: Windows, Intel Core i5-13500H. Positive values mean bytes saved
relative to the `zstd-19` payload baseline; negative values mean growth.

| Profile | Baseline | Dictionary | Payload + dictionary | Savings | Training time |
|---|---:|---:|---:|---:|---:|
| Short IDs | 718,903 B | 8 KiB | 728,628 B | -1.353% | 1.212 s |
| Short IDs | 718,903 B | 16 KiB | 730,914 B | -1.671% | 1.248 s |
| Short IDs | 718,903 B | 32 KiB | 741,077 B | -3.084% | 1.248 s |
| Long IDs | 1,641,574 B | 8 KiB | 1,639,920 B | 0.101% | 1.788 s |
| Long IDs | 1,641,574 B | 16 KiB | 1,642,423 B | -0.052% | 1.751 s |
| Long IDs | 1,641,574 B | 32 KiB | 1,650,912 B | -0.569% | 1.822 s |

## Decision and limits

Do not add dictionary persistence to the product format from this result. The
short-ID case regressed, and the best long-ID result is negligible. The sample
does not establish whole-file savings, online training cost at scale, or
cross-platform performance. Reconsider only if a different block layout or a
larger representative workload shows a material end-to-end reduction after
including dictionary bytes, metadata, recovery, and decode cost.

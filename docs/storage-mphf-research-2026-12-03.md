# MPHF / PtrHash research note — 2026-12-03

## Assessment

PtrHash is a credible benchmark candidate for reducing the sealed action
locator's static index cost. It is not a credible stand-alone path to an 80%
reduction of the complete SQLite file family: the MPHF replaces only the
locator's key-to-slot function, while per-slot sequence/tag data and the much
larger event blocks remain. Keep it out of the product format until a
MarketWorld-shaped benchmark proves a material end-to-end gain.

## Upstream facts

- The latest published crate is `ptr_hash` 2.1.5 (2026-11-16), edition 2024,
  MIT licensed. Its default feature set enables Rayon, Elias-Fano and
  Cacheline-EF; several hashers and `epserde` are optional. See the
  [published crate metadata](https://docs.rs/crate/ptr_hash/latest) and the
  [PtrHash 2.1.5 Cargo manifest](https://github.com/RagnarGrootKoerkamp/PtrHash/blob/v2.1.5/Cargo.toml).
- Upstream defines an MPHF as a mapping from a fixed set of distinct keys to
  dense slots `[0, n)`. Its published small-input table reports 2.15 bits/key
  for `CompactPtrHash`, 3.00 for `DefaultPtrHash`, and 2.67 for non-minimal
  `FastPtrHash`. These are upstream benchmark results, not MarketWorld
  measurements. `CompactPtrHash` trades slower queries for a compact,
  multi-part structure; `FastPtrHash` can return slots above `n`.
  See [PtrHash API and measurements](https://docs.rs/ptr_hash/latest/ptr_hash/)
  and the [PtrHash 2.1.5 README](https://github.com/RagnarGrootKoerkamp/PtrHash/blob/v2.1.5/readme.md).
- The API exposes `new`/`try_new`, `index`, `index_batch` and
  `index_stream`. `try_new` is preferable in an ingestion path because the
  documented constructor can fail after retries for some parameter/key
  combinations. The API docs state a limit of `2^40` keys.
  See [`CompactPtrHash` API](https://docs.rs/ptr_hash/latest/ptr_hash/type.CompactPtrHash.html).
- Upstream says the structure can use optional `epserde` serialization and
  memory-mapped deserialization. That is a useful prototype route, but the
  sources reviewed do not establish cross-version or cross-architecture
  persistence guarantees for MarketWorld's database contract. The upstream
  [README's epserde section](https://github.com/RagnarGrootKoerkamp/PtrHash/blob/v2.1.5/readme.md#epserde)
  and [manifest feature declarations](https://github.com/RagnarGrootKoerkamp/PtrHash/blob/v2.1.5/Cargo.toml)
  are the applicable source.
- The crate's MPHF contract is defined only for the build-time key set. Do not
  use a returned slot as proof that a queried identifier exists. Exact
  membership must still be checked against retained identity evidence; a
  compact tag can only filter most misses and may trigger an exact evidence
  read on collisions.
- The published crate and repository identify MIT licensing. No upstream
  Windows compatibility claim was established in the sources reviewed.
  MarketWorld must compile and run its own Windows CI matrix before treating
  the option as cross-platform ready.

## MarketWorld sizing hypothesis and constraints

The existing locator sketch costs 56 bits/key for a 32-bit fingerprint plus
24-bit sequence at 128k rows. A proposed 24-bit tag + 17-bit sequence would
cost 41 bits/key before the MPHF, its metadata, alignment, and serialization
overhead. The existing estimate therefore predicts a possible locator saving,
not an 80% complete-file reduction. The current lab also identifies event
blocks as the larger storage target and calls out absent-key evidence probes,
binary-carry merge cost, cumulative write amplification, and lookup tails as
required measurements. See
[`storage-lab.md`](storage-lab.md#minimal-perfect-hash-locator-candidate).

SQLite atomicity is another constraint: an external mmap sidecar cannot be
published atomically with a SQLite transaction without an explicit crash-safe
publication protocol. A prototype should first benchmark an immutable sealed
snapshot outside the write path, then measure either a single SQLite BLOB
snapshot or a generation-numbered sidecar with recovery/fencing. It must retain
the current exact evidence check and full independent audit.

## Recommended bounded experiment

The bounded prototype is in `native/succinct-locator-lab`. It pins
`ptr_hash = 2.1.5` outside the runtime dependency set and compares both
`DefaultPtrHash<Xxh3Int, u64>` and
`CompactPtrHash<Xxh3Int, u64>` with BinaryFuse8 against the existing
candidates. CompactPtrHash uses `PtrHashParams::default_compact()`. The
lab disables PtrHash default features to keep the candidate's in-process
`epserde` round trip available. Consequently PtrHash 2.1.5 selects its
`CompactPtrHash` `Vec<u32>` remap implementation (2.35 bits/key upstream), not
the optional Elias–Fano remap variant (2.15 bits/key upstream). The feature
gate and aliases are visible in the [2.1.5 source](https://github.com/RagnarGrootKoerkamp/PtrHash/blob/v2.1.5/src/lib.rs).
Treat the upstream figures as design context only; neither predicts the lab or
whole-file result. Enabling Elias–Fano changes the serialized field type, so a
feature-specific save/reload check must pass before comparing it as a stored
locator or considering it for a durable format.

The benchmark hashes synthetic 128-bit keys to 64-bit inputs and rejects any
duplicate digest in the source set. Alongside ordinary absent keys, it creates
distinct 128-bit keys that deliberately share the exact 64-bit PtrHash input
with each member. Every filter-positive lookup checks the original full key.
The CI matrix now covers 10,000/100,000/1,000,000 rows on Linux and Windows,
with five repeats and JSON-only artifacts.

The screen reports total serialized locator bytes (MPHF, filter, sequence map,
and framing), candidate build/round-trip time, and positive/ordinary-negative/
adversarial-negative median query time. P95/P99 are computed over 512-key query
windows, not individual requests. It still does not vary tag widths and does
not include SQLite evidence reads, append/merge amplification, or complete
file-family size. Those remain adoption gates if an index candidate justifies
the extra implementation.

The epserde loader is unsafe and its format is platform-representation
dependent. For that reason the lab only loads bytes just serialized by the same
process. Its external `--validate` path rejects PtrHash artifacts; the
benchmark binary is not a durable MarketWorld format. This boundary avoids
turning a research serializer into a trust boundary.

## 100k Windows adversarial screen — 2026-12-04

The Windows/i5-13500H local Release run used 100,000 deterministic synthetic
keys, five repeats, 512-key query windows, and an in-memory 3-byte sequence map.
The packed V13 reference was 601,050 B. All candidates reopened their generated
artifacts, validated checksums, replayed positive and absent queries, and
reported zero exact false accepts. The machine-readable result is
[`storage-lab-succinct-adversarial-100k-windows-20261204.json`](storage-lab-succinct-adversarial-100k-windows-20261204.json).

| Candidate | Locator bytes | Reduction vs packed V13 | Build (s) | Positive median / P99 (ns) | Random miss median / P99 (ns) | PtrHash-digest collision miss median / P99 (ns) | Exact checks per adversarial repeat |
|---|---:|---:|---:|---:|---:|---:|---:|
| PH FMPHGO | 327,052 | 45.59% | 0.0203 | 78.4 / 155.3 | 103.9 / 165.0 | 106.2 / 190.6 | 99,957 |
| PHast Xor8 | 448,761 | 25.34% | 0.0295 | 36.1 / 80.3 | 12.2 / 27.0 | 12.3 / 30.5 | 380 |
| PHast BinaryFuse8 | 444,519 | 26.04% | 0.0261 | 39.5 / 110.5 | 13.2 / 28.3 | 16.4 / 30.5 | 394 |
| PHast Pleated Ribbon8 | 430,459 | 28.38% | 0.0321 | 91.7 / 223.2 | 64.7 / 109.8 | 59.8 / 129.5 | 366 |
| PtrHash Default + BinaryFuse8 | 456,646 | 24.03% | 0.0114 | 22.9 / 74.8 | 16.3 / 37.1 | 27.6 / 66.8 | 100,000 |
| PtrHash Compact + BinaryFuse8 | 448,982 | 25.30% | 0.0193 | 23.5 / 73.8 | 12.2 / 35.5 | 28.2 / 84.8 | 100,000 |

The PH FMPHGO encoding was the smallest locator in this screen, but its
positive and negative query tails were slower, and 99.96% of constructed
PtrHash-digest collisions reached the exact identity guard. PtrHash's negative
queries required an exact check for every constructed digest collision. This
is the intended worst-case load: the lookup API is not a membership proof, so
the caller must retain exact identity evidence. The screen performs that
comparison in memory; it does not yet price the SQLite evidence reads a real
miss could trigger. No MPHF or filter is promoted to the online format.

Local Windows `cargo fmt --check` and nine Rust tests pass. The 10k and 100k
screen runs pass locally; Linux/Windows 1m and cross-platform CI remain pending
after the branch update. Do not treat the synthetic screen as an 80% reduction
of the complete database family: its 45.59% saving is against the packed
locator alone.

## Commit-pinned adversarial rerun (2026-12-04)

The 100k Windows Release screen was rerun after extracting shared query timing, pinned to code commit `cabf72962418ea6781607a5b221a98fd11db763d`; report provenance also records the source tree SHA, Rust compiler, five-repeat protocol and the local-only/CI-pending status. Locator byte counts are unchanged from the earlier local sample. PH FMPHGO remains the smallest at 327,052 B, with 56.9 ns positive median / 91.0 ns window P99 and 74.6 ns crafted-miss median / 148.6 ns window P99. PtrHash Default/Compact still requires 100,000 exact identity checks for each crafted absent query. The new report is [storage-lab-succinct-adversarial-100k-windows-20261204-cabf729.json](storage-lab-succinct-adversarial-100k-windows-20261204-cabf729.json). It does not include SQLite evidence reads or a full database-file comparison. Windows/Linux CI remains pending.

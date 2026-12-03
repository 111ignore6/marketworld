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
duplicate digest in the source set. It checks the original full key after each
filter-positive lookup. The CI matrix remains 10,000/1,000,000 rows on Linux
and Windows, with JSON-only artifacts.

The current screen still does not vary locator tag widths and does not include
SQLite evidence reads, append/merge amplification, or complete file-family
size. Those are follow-up gates only if these candidates justify the extra
implementation. The queried workload reports positive/negative median locator
time and exact candidate counts; it does not claim request-level P95/P99
latency.

The epserde loader is unsafe and its format is platform-representation
dependent. For that reason the lab only loads bytes just serialized by the same
process. Its external `--validate` path rejects PtrHash artifacts; the
benchmark binary is not a durable MarketWorld format. This boundary avoids
turning a research serializer into a trust boundary.

## Decision

The expanded DefaultPtrHash/CompactPtrHash prototype is ready for hosted CI
once the million-action online storage certification releases the shared
benchmark window. The local Windows host has no Rust toolchain, so compilation,
formatting and the candidate matrix remain unverified until CI runs. Do not integrate
PtrHash into V10 or its public storage format based on upstream bits/key
figures. For the user's 80% goal, use the results to decide whether index
storage deserves a second iteration, while continuing to target the much larger
sealed event encoding and block-storage components.

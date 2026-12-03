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
  [upstream Cargo manifest](https://github.com/RagnarGrootKoerkamp/PtrHash/blob/master/Cargo.toml).
- Upstream defines an MPHF as a mapping from a fixed set of distinct keys to
  dense slots `[0, n)`. Its published small-input table reports 2.15 bits/key
  for `CompactPtrHash`, 3.00 for `DefaultPtrHash`, and 2.67 for non-minimal
  `FastPtrHash`. These are upstream benchmark results, not MarketWorld
  measurements. `CompactPtrHash` trades slower queries for a compact,
  multi-part structure; `FastPtrHash` can return slots above `n`.
  See [PtrHash API and measurements](https://docs.rs/ptr_hash/latest/ptr_hash/)
  and the [upstream README](https://github.com/RagnarGrootKoerkamp/PtrHash/blob/master/readme.md).
- The API exposes `new`/`try_new`, `index`, `index_batch` and
  `index_stream`. `try_new` is preferable in an ingestion path because the
  documented constructor can fail after retries for some parameter/key
  combinations. The API docs state a limit of `2^40` keys.
  See [`CompactPtrHash` API](https://docs.rs/ptr_hash/latest/ptr_hash/type.CompactPtrHash.html).
- Upstream says the structure can use optional `epserde` serialization and
  memory-mapped deserialization. That is a useful prototype route, but the
  sources reviewed do not establish cross-version or cross-architecture
  persistence guarantees for MarketWorld's database contract. The upstream
  [README's epserde section](https://github.com/RagnarGrootKoerkamp/PtrHash/blob/master/readme.md#epserde)
  and [manifest feature declarations](https://github.com/RagnarGrootKoerkamp/PtrHash/blob/master/Cargo.toml)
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

1. Pin `ptr_hash = 2.1.5` in a benchmark-only Rust crate; do not add it to the
   runtime dependency set or V10 persistent format.
2. Generate deterministic synthetic `(participant_id, action_id)` keys with
   the same lengths and distribution as the MarketWorld identifier corpus.
   Feed MPHF stable 128-bit digests, detect digest duplicates during build,
   and retain an exact-semantics fallback for such duplicates.
3. Compare V13's segmented 32-bit fingerprint locator with `CompactPtrHash`
   and `DefaultPtrHash`, sweeping tag widths 8/12/16/24/32 bits. Report index,
   tag, sequence and framing bytes separately; build time; query throughput;
   absent-key probe rate; P50/P95/P99; append/merge cost; peak RSS; and exact
   identity-check counts.
4. Include positive, absent, duplicate-digest, tag-collision and corrupted
   snapshot cases. For every apparent positive, decode the original evidence
   and compare the full original identifiers. Require identical recovered
   heads/state and byte-exact source validation.
5. Run both Linux and Windows builds/benchmarks. On Windows, use the project's
   normal hosted CI; the current local machine has no `cargo`/`rustc`.
6. Accept only if it reduces the measured locator *and* total database file
   family enough to justify build/reopen complexity, with exact correctness,
   bounded memory and no unacceptable query-tail or append amplification.
   It should not be described as an 80% storage win unless the matched whole
   file-family measurements meet that target.

## Decision

Proceed to a benchmark-only prototype when hosted Rust CI time is available.
Do not integrate PtrHash into V10 or its public storage format based on its
bits/key headline. For the user's 80% goal, continue measuring and optimizing
the sealed event encoding and block compression first; the locator is a
secondary opportunity.

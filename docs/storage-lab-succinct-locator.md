# Storage lab: succinct locators and membership filters

## Status

This remains an isolated benchmark lab. None of the candidate crates are runtime dependencies of MarketWorld, and no candidate has passed the million-action cross-platform screen yet.

## Acceptance goal

The storage target is at least 80% less persisted storage than a matched V8 run, with identical durable actions, evidence, recovery state, safety guarantees, and workload. A smaller locator by itself does not meet that goal: the acceptance metric is the complete persisted database footprint under the matched online certification workload.

The current local 10,000-action long-ID result is V10 1,613,824 B versus V8 6,758,400 B (76.12% smaller), and V13 1,327,104 B (80.36% smaller). This is one Windows run and is useful for storage screening only; it is not throughput evidence or million-action certification. The older 4,000-action result reporting 11.9% smaller used an earlier code snapshot and workload, so it should not be compared as if it were the same experiment. See [the iteration record](iteration-storage-depth-2026-12-03.md) and [the historical baseline](performance-baseline.md).

## Candidate technologies

The lab screens five on-disk locator compositions against the V13 packed locator byte formula:

1. `ph` FMPHGO plus a 24-bit slot-to-sequence map.
2. `ph` PHast plus an Xor8 negative prefilter plus the same map.
3. `ph` PHast plus a BinaryFuse8 negative prefilter plus the same map.
4. `ph` PHast plus a pleated standard Ribbon filter (8 result bits) plus the same map.
5. PtrHash `DefaultPtrHash` over checked 64-bit key digests, BinaryFuse8, and the same map.

`ph` documents PHast below 2 bits/key and FMPHGO around 2.1 bits/key, with constant-time expected lookup. PHast/FMPHGO membership alone is not an existence proof for absent keys: each candidate therefore validates the full 128-bit source key after resolving its sequence. The filter can only skip definite misses; false positives still go through exact evidence comparison. [ph crate documentation](https://docs.rs/ph/latest/ph/).

Binary Fuse is the newer filter variant screened alongside Xor8. Its immutable layout exposes a compact descriptor and fingerprint buffer, which makes a borrowed or memory-mapped reader possible without deserializing a heap-owned filter. Both filter variants are only accelerators; neither is allowed to replace the exact identity check. [xorf BinaryFuse8 documentation](https://docs.rs/xorf/latest/xorf/struct.BinaryFuse8.html), [xorf filter reference API](https://docs.rs/xorf/latest/xorf/trait.FilterRef.html).

The lab also screens `pleat::StdRibbon<8>`. Its serialized filter includes a versioned header and checksum, supports checked reload, and estimates a false-positive rate near 2^-8; its pleated builder targets better construction locality. These are upstream properties, not MarketWorld results. Keep this pre-1.0 candidate isolated until CI confirms its build, correctness, memory use, serialized bytes, and exact-check query latency. [StdRibbon API](https://docs.rs/pleat/latest/pleat/filter/struct.StdRibbon.html), [format and validation](https://docs.rs/pleat/latest/pleat/format/).

The PtrHash screen is a benchmark-only implementation pinned to `ptr_hash`
2.1.5. It pre-hashes each synthetic 128-bit key to 64 bits and rejects the
build if two source keys share a digest. A BinaryFuse8 filter skips definite
misses; every apparent hit still resolves the slot-to-sequence map and checks
the complete original 128-bit key. PtrHash maps are defined only over their
construction set, so an MPHF result never counts as proof that an identifier
exists. The screen uses epserde solely for a same-process round trip of bytes
it created itself. Its CLI refuses to deserialize external PtrHash artifacts,
and the GitHub workflow uploads JSON results only; the candidate binary is
neither a runtime format nor a cross-platform persistence contract. See the
[PtrHash upstream API](https://docs.rs/ptr_hash/latest/ptr_hash/) and
[epserde safety/format notes](https://docs.rs/epserde/latest/epserde/).

## Screen contract

- Synthetic deterministic 128-bit keys only; no user data, database files, credentials, or secrets are uploaded.
- Test rows are 10,000 and 1,000,000 on Linux and Windows. A separate 10,000,000-row run remains gated on one-million results and measured runner memory.
- Report serialized locator bytes including its versioned frame, SHA-256, filter, and sequence map; report MPH, filter, and map sizes separately.
- Report construction, map construction, library serialize/reload, full artifact write/validation, positive and negative median query latency, candidate checks, and exact false accepts/misses separately.
- Reopen each supported artifact, verify its checksum and dimensions, replay all source keys and an equal-sized absent-key set, and require zero false negatives and zero exact false accepts. PtrHash gets an in-process round trip only; untrusted serialized bytes are never loaded.
- These figures cover the locator only. Do not present their reduction as total database reduction.

## Rejected compression screen

On the 10,000-action long-ID sample, joining separately compressed timeline and trades into one Zstandard frame increased stored block bytes from 821,507 B to 821,899 B (+392 B, +0.0477%). That small sample does not justify changing the current per-stream framing; the direction is rejected unless a larger realistic workload demonstrates a repeatable benefit.

Training a Zstandard dictionary was also screened read-only against that same V8 synthetic database. On 101 blocks of 100 actions, an 8 KiB dictionary plus its payload reduced total block bytes 2.76% and restored every block exactly. With the production-shaped 11 blocks of about 1,000 actions, training on the first eight blocks gave only 0.26% net reduction with a 1 KiB dictionary; 8 KiB and 16 KiB dictionaries increased total bytes by 0.02% and 0.60%. Dictionary construction took 27–43 ms in this local run. The 1,000-action layout is the relevant result, so dictionary compression is not a current format candidate; retain it for a held-out million-action screen only if that workload supplies a more representative training corpus.

## Integration gate

Do not replace V13 with a candidate based on its locator size alone. Require the full V8/V10/V11/V13 lifecycle certification and exact recovery checks, and measure query latency, construction time, peak memory, append/update cost, cross-platform byte stability, and crash recovery. Static MPHF/filter snapshots may fit sealed ranges; the online append path must keep bounded cost and recover atomically as new actions arrive.

## V10 run-slot normalization screen (2026-12-03)

The V10 locator repeats a text `run_id` in every fingerprint-index key. A local
10,000-action long-ID experiment replaced that repeated value in a temporary
copy with an integer `run_slot` directory plus a `(run_slot,fingerprint,
sequence)` `WITHOUT ROWID` table. A compatibility view retained the existing
three-column locator shape; insert, update, and delete triggers kept the
copy's SQL mutation contract working.

| Matched candidate | File bytes | Reduction vs V8 |
|---|---:|---:|
| V8 | 6,758,400 | — |
| V10 | 1,613,824 | 76.12% |
| V10 run-slot screen | 1,454,080 | 78.48% |
| V11 | 1,441,792 | 78.67% |
| V13 | 1,327,104 | 80.36% |

The run-slot copy saved 159,744 B (9.90%) from V10 and 39 SQLite pages. The
screen compared all 10,000 locator rows exactly, passed insert/update/delete
probes, `integrity_check`, and `foreign_key_check`, and left the source database
byte-for-byte unchanged. SQLite planned a lookup as a unique `run_id` directory
seek followed by a primary-key seek on `(run_slot,fingerprint)`. This was one
local synthetic sample; the resulting complete file remained above the 80%
reduction gate, and no million-action benefit is inferred from it.

The reproducible tool is
`python -m marketworld.benchmarks.run_slot_locator_screen --database <V10.sqlite3>
--reference-bytes <matched-V8-bytes>`. It backs up the source into a bounded
temporary directory, reports aggregate sizes and validation outcomes, then
deletes the candidate; it emits no run IDs, evidence rows, or database files.
The normalized layout remains a research screen until its full online write,
seal, independent recovery, mixed-run behavior, million-action storage, and
cross-platform costs pass.

## V10 run-slot normalization screen at 100,000 actions (2026-12-03)

A Windows long-ID run with 100,000 durable actions and 50,000 fills completed
the V8/V10 online build and independent V10 recovery. The run-slot candidate
was then built from a temporary copy of the sealed V10 database; exact locator
rows, insert/update/delete probes, `integrity_check`, and
`foreign_key_check` passed, and the source bytes remained unchanged.

| Matched file | Bytes | Reduction vs V8 |
|---|---:|---:|
| V8 | 66,940,928 | — |
| V10 | 15,740,928 | 76.49% |
| V10 run-slot screen | 13,873,152 | 79.28% |

The normalized copy saved 1,867,776 B (11.87%) from V10. It is still
484,967 B above the 80% reduction gate for this V8 baseline. The 11.87% figure
is the candidate's saving from V10; the complete candidate is 79.28% smaller
than V8. One sample does not establish a scaling trend, and this structural
copy did not run the complete write/seal/recovery lifecycle. Do not count it
as an 80% pass.

The V10 online writer measured 4,651.7 actions/s and the independent V10
recovery measured 13.98 s on this run. The V8 writer measured 288.8 actions/s,
but those throughput figures are single-run observations. A previous V8
read-only recovery measurement took 3.16 s and used `RunManager` state
restoration plus full timeline/fill/head hash-chain verification. It did not
run SQLite `integrity_check` or `foreign_key_check`, which the 13.98 s V10
path does before replay. These values do not support a recovery-speed ranking;
compare speeds only after matching validation depth.

Next, combine the layout result with the isolated MPHF/filter locator screen
and measure the complete online workload. Keep original-ID comparison,
collision bounds, evidence verification, source immutability, and crash-safe
publication mandatory. A locator-only reduction is not a whole-database
acceptance result.

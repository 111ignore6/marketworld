# Canonical checkpoint size-prepass CPU optimization

The Zstandard checkpoint format needs the exact uncompressed canonical JSON
byte count before the existing stream writer starts. Its previous prepass
traversed millions of tiny Python encoder fragments. This patch accelerates
only the size prepass: ordinary JSON subtrees with conservative UTF-8/escaping
bound <=64 KiB can use the standard encoder's C path; larger arrays are
partitioned in at most 128 items and objects traversed by sorted key. A
fragment estimate is never used as the admitted byte count; actual encoded
bytes are summed and checked against the same 64 MiB cap. Exotic keys/types
use standard encoder behavior, nonfinite values/cycles fail, and there is
no full-JSON allocation or temporary disk spool. Large scalar handling keeps
the original encoder behavior. Compressor input segmentation, frame header,
compression level, layout, checkpoint cadence, state digest and durability are
unchanged.

The experiment to change compressor input chunking was rejected because exact
compressed-byte compatibility had not been established. This patch leaves the
original zlib/Zstd compression loops untouched.

## Correctness and actual retained-byte proof

45 checkpoint-focused tests passed, including exact old-encoder canonical UTF-8
bytes across large lists/maps, Unicode/control characters, tuple/int keys,
nested objects, invalid/cyclic/nonfinite inputs, exact boundary/oversize check,
and exact compressed blob equality on the same envelope.

A real bounded 100-firm/1000-background six-window run (seed42 supply_crisis,
inventory-v1 depth4 group64) collected and recovered 8,757 accepted actions,
1,528 fills, zero rejects. Same exact action digest
`48f28aa98553ed5ab31ba22e4f17ee4bbacecf67f5a1cdf8c37e2446f5fffbf1`,
state fingerprint
`c8311d445be0096157ee332abac255bf445e9941aee1fd31fb81229b56e0b197`,
cash metrics and liquidation as reference. Only six actual windows, not a
complete extreme acceptance. Different independent run initialization tokens
change the chain base_hash, so cross-run raw checkpoint blobs are not a valid
byte parity comparison without matching input. Exact re-encoding of the
original compact envelope with its own unchanged base_hash confirmed all four
real retained blobs and stored SHA256 bit-for-bit:

| Source | Sequence | Compressed bytes | Exact SHA256 match |
|---|---:|---:|---|
| Reference | 8208 | 47,734 | dcf0ea9158e74ec10113b1b7b75b8fd318258bd55d7e884eb0d1e11672843e54 |
| Reference | 9773 | 317,139 | 5f20b56cad9d0679858e700571848a1cdfad72eab221df04c419fe4bc88063a3 |
| Candidate | 8208 | 47,732 | a71bfd75368b2819cb0057f9725d483a84940fced25ca400795defdb3f58abf2 |
| Candidate | 9773 | 316,971 | 4d4ed4a5da51bad0dc770c5aee4a6768b9ee4d493a92d73c3ca2ddd5efab26d9 |

Source database SHA256 unchanged by the read-only proof. Different raw
compressed lengths in this table are due to different input base_hashes,
not changed encoding; each envelope individually reproduces its exact bytes.

## CPU and allocation observations

On the actual reference terminal checkpoint compact envelope at sequence9773,
exact canonical JSON bytes 22,304,409. Three direct timing measurements:
reference 3.038/2.420/2.624 s (median 2.624), candidate
1.020/2.572/1.595 s (median 1.595); paired count equal.
Tracemalloc peak additional allocations (state preloaded, no compressor)
14,416 vs 31,734 bytes. This measures incremental Python allocations, not
whole-process RSS; bounded fragments do not spool to disk.

In the six-window cProfile example, four automatic checkpoints:
cumulative size prepass 2.327→0.536 s, full encode 5.297→2.577 s.
Whole matching+advance profiled wall 14.741→8.869 s, CPU12.975→7.800 s.
Unchanged background code timing also varied on the shared machine, so the
whole difference is not attributed to this patch. Windows timings and full
360-window deadline remain unverified.

# Exact bounded grouped Zstandard checkpoint writes

This is a codec/runtime-gated optimization of the existing JSON+Zstd streaming
writer, not a new archive format or an archive migration. The same canonical
UTF-8 fragments already used by the size-prepass optimization now feed the
single Zstandard stream on the specifically verified runtime:
CPython 3.12, python-zstandard 0.26.0, native zstd 1.6.0, cext backend.
Unknown versions/backends retain the original tiny-fragment stream path.
Zlib remains unchanged. Native Windows CI must verify the exact byte oracle
under its installed runtime before the performance gain can be claimed there.

The declared frame content size, checksum, compression level, uncompressed
size bound, exact canonical byte count, checkpoint schema/layout, cadence and
durability all remain unchanged. No extra flush or frame boundary is introduced.
The original encoder path remains available via the compatibility gate.
Do not rewrite existing checkpoints on this basis; old and new frames remain
subject to their actual stored digest verification.

## Actual exact-byte evidence

Direct identical-input real compact envelopes (same original base_hash):
stored seq8208 662,772 canonical bytes/47,727 compressed, SHA256
0b7d6314e0b8e26609e16d946295c1bbdc85543babb6c8eab6f9987228ac3b15;
stored seq9773 22,304,409 canonical bytes/316,973 compressed, SHA256
ccb95bce551b0e909e10a95be0f67801259841cdb02a29f2f6d0afe081b217ea.
Both grouped stream outputs equal stored raw checkpoint bytes bit-for-bit.
Past comparisons of unrelated runs with random token genesis digests are
not valid compressed-byte parity evidence; they have different base_hashes.

Fresh exact-input 100-firm/1000-background six-window diagnostic on
07f939c (both arms same isolated synthetic credentials): all 8,757 actions,
1,528 fills, 8,769 retained hot event hashes, both retained checkpoint BLOBs
and hashes, final head, economic state and recovery/metrics/terminal liquidation
are identical, retained DB size 3,747,840 bytes each. Reference wall 5.130 s /
CPU 3.474 s, grouped wall 4.297 s / CPU 2.898 s; shared-machine diagnostic only,
not a full extreme or Windows timing claim.

51 focused checkpoint tests pass, including direct old-vs-grouped byte
comparison on Unicode/control characters, high-entropy content crossing
stream block boundaries, mixed numeric values and lists at levels1,3,9,19,22,
unknown codec fallback, exact size cap and oversize refusal. If any supported
native runtime shows a mismatch, disable the grouping gate for that runtime
rather than relaxing the digest oracle or replacing existing stored bytes.

## Late-window actual evidence

An independent bounded online 100/1000 supply_crisis seed42 diagnostic ran
156 of the configured 360 windows, with inventory-v1, depth4, group64, cash
entrant, ordinary checkpoints, no artificial completion/score. Observed
374.913s including cProfile of windows1–6 and151–156 only; 268,261 actual
submit/cancel actions, 52,463 fills, 1,064 rejected actions; sampled peak
185,253,888B RSS, 97,588,062B workspace. No checkpoint error or budget breach.

Unprofiled median window stages (seconds):
- 7–30: total1.351, CPU0.953, advance0.460, background0.807, observation0.0050.
- 71–100: total2.223, CPU1.929, advance1.424, background0.741, observation0.0047.
- 131–150: total2.569, CPU2.327, advance1.929, background0.651, observation0.0035.

Late cProfile total66.604s over six windows: encode_checkpoint57.780s
cumulative (86.8%), advance59.966s, size prepass8.511s, standard Python JSON
iterator27.841s, 13,330,029 Zstd stream writer calls4.924s, background6.769s,
SQLite commits2.108s, export_state1.748s, exchange order ID lookup0.337s.
Early six-window checkpoint encode3.340s vs background6.720s. Growing
checkpoint history serialization, not account query or economic intent, is
the dominant late CPU hotspot. cProfile values are instrumented, not comparable
to unprofiled wall as throughput.

Direct same-envelope re-encoding of both actually retained late checkpoints
under the exact gate (CPython3.12 / python-zstandard0.26.0 / native zstd1.6.0 /
cext), reference versus grouped:
- seq266035, canonical9,918,564 bytes, stored540,716 bytes;
  both exactly match SHA256
  35880f28c06e610bdc5a9c10a58d843c5a2ed4cac3b555fe46581e073de47e60;
  wall1.404→0.706s, CPU1.400→0.706s.
- seq267813, canonical9,978,861 bytes, stored542,760 bytes;
  both exactly match SHA256
  5e9b4f0bc253f43bc0431e6d084cb4d0016f3c5776c9b8dcd50fdd132373f392;
  wall1.486→0.888s, CPU1.486→0.879s.

Both original base hashes preserved; source runtime database SHA256 unchanged
by verification, read only. This isolates roughly 40–50% encoding time
reduction on real late envelopes without any checkpoint byte change.
A full Windows repeat remains necessary; the fundamentally repeated historical
equity serialization is still growing with logical horizon.

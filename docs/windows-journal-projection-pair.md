# Native checkpoint registration projection experiment

The journal source currently rescans the full authenticated timeline to obtain
registration IDs, before an independent complete prefix/chain/locator audit.
Valid immutable registration order is determined by the durable rows, but
reading all later events merely to project IDs is redundant once every
participant in the stored roster has been seen.

This **opt-in caller-scoped experiment** stops just that projection after the
last distinct expected registration. It does not cache evidence, infer
registration order, change journal bytes, packing, fees, settlement, balances,
checkpoint format, scoring or any default. Missing registration keeps scanning
to the existing boundary; unexpected/duplicate registrations before the roster
is complete reject that checkpoint. Crucially the unchanged later full prefix
visitor must still verify all registrations (including duplicates/late
registrations), payloads, genesis assets and exact roster at start. Hash,
catalog, locator and journal digest/balance verification, fallback to older
snapshots and complete genesis replay are unchanged. A hash-valid injected
forbidden late registration is tested, alongside actual sealed corruption.

Native branch `experiment/windows-journal-projection-pair` reuses the proven
sealed-prefix ABBA harness on one actual 100-company/1,000-background,
120-window running prefix of the original 360-window supply_crisis world.
Same seed, fixed synthetic credentials, FULL/DELETE, group256, inventory-v1
depth4, zstd-9, exact equity-history checkpoints and real finite matching.
The reference and candidate **both** enable count fusion and marker projection;
only the candidate scopes the registration projection. No terminal jump,
participant score, million-action or full benchmark claim.

Both reference and candidate run twice, ABBA, same immutable sealed source.
All four must match the fixture and one another in state, exact journal entry
count/digest, participants, tick, equity, action/fill/accepted count, per-actor
count digest and head; full verification stages must execute. Parent monitors
actual child RSS/workspace every 250ms (1 GiB each); fixture 420s, each arm
180s, aggregate child budget 1140s (~19min), job cap28min. No retries, no
lowered limits. Partial/failure results retained in aggregate summary only; no
raw DB, no credentials/messages uploaded. `--local-smoke` is a six-window
actual 100/1000 fixture and one pair; cannot claim native success.

A previous Linux diagnostic on the same sealed120 fixture found that
registration source projection decoded the entire timeline, accounting for
23.20s of 52.84s profiled ledger restore (instrumented cProfile time, not normal
wall). Projection-only same-source separate arm reduced journal-source stage
14.637s to 10.033s; overall wall 35.907s to 36.030s (no measured whole restore
gain; other stages varied). A combined manual digest packing and projection
experiment reduced the stage to 7.048s but this native candidate deliberately
**excludes** digest packing and changes only the source projection. Native ABBA
is needed to quantify end-to-end benefit with other verified optimizations
held constant.


## Separate bounded 60-window diagnostic

The native original sealed120 experiment at exact 429e02d, run 52121862295,
failed in **fixture construction**, guard 420.15s at 117/120 windows. Partial
live receipt totals 120,788 submitted / 78,635 cancelled / 38,682 fills;
no complete sealed fixture or independent count proof, and no ABBA arm ran.
This is not a candidate performance/correctness result and remains failed;
its original workflow and 120-window target are unchanged.

A new explicit branch experiment/windows-journal-projection-short60 adds
--journal-projection-short60 only together with --journal-projection-pair.
It declares a 60-window running prefix of the identical original 360-window
100/1000 world with identical genesis/seed, FULL/DELETE group256, depth4,
zstd-9, required checkpoints, marker/count fusion and ABBA arms. The fixture
limit stays 420s; each of four independent arms 180s, 1GiB RSS/workspace,
job cap28min exactly as before. No retries, no fallback from 120 within the
old run. Strict live state, action counts and journal digest proof unchanged.
A successful shorter native pair reports verified_native_short60_pair
and never qualifies the original 120-window target. Local six-window smoke
reports local_smoke_verified, native_fixture_windows=60, target_windows=6.

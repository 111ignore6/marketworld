# Optional seeded phase-local refresh schedule (research only)

Source exact guarded background_market.py SHAff19ff1e0362e7cbc737972bd8b5df6f9f61659e91aa3d81666ccccd3fc528a2, candidate SHA3ea1dc081c08303a7b6aee6d586789f14c956df2fa0ed1b1eaabda42237d2759. Default old fixed roster behavior, FIFO price/time priority, actor IDs, order IDs, cancellation order and group/prefetch bounds unchanged. Candidate only canonical sorts actors within each maker/taker phase then shuffles independently using existing seeded RNG, namespace background-refresh:seeded-phase-permutation-v1:{maker|taker}:{window}; candidate order identity can be hashed and bound to plan seed, policy version and activation window. Research prototype only, not packaged, no default change or recommendation to equalize participants. No source files edited in original shipped package. Candidate source generated in memory by exact transform in driver.py.txt.

Frozen probe before outcome: exact two-maker settings from independent falsification report; use both original roster orders and both policies. Integrated normal V2 seed314159265, 20/100 actual 120-day history with original fixed schedule; activate candidate only formal 121..133, one share F01 buy at observed ask each tick (actual accepted). Actual committed SQLiteStore(:memory:) semantic timeline/independent replay, ordinary store group=1, not physical file or V14 hybrid group16/native Windows qualification. Record explicit per-phase order digest (not private participant names except synthetic background IDs), actual maker F01 sales, cash, independent state/hash. No rerolls.

## Results
Two maker RunManager authenticated sample 13 ticks:

| Policy | Roster input | m1 shares sold | m2 shares sold |
|---|---|---:|---:|
| fixed | m1,m2 | 12 | 1 |
| fixed | m2,m1 | 1 | 12 |
| seeded-phase-permutation | m1,m2 | 4 | 9 |
| seeded-phase-permutation | m2,m1 | 4 | 9 |

All actual trade price sequences identical [5005,5006,5007×11]. Inputs reversal no longer changes execution allocation for fixed seed under candidate, not forced symmetry. Independent seeded candidate enumeration hash 9b65e9c4c7f5dec49cc9e589b79a574a9625f0758735a48e3a700bc1881c0401 (identical under reversed input). Legacy roster schedules differ, this hash is only candidate enumeration.

Integrated one predeclared matched normal seed sample:

| metric | default fixed | seeded-phase-permutation |
|---|---:|---:|
| shared semantic prefix state SHA | 80c6fbb3b1a3ec83018163b8ae0bbff688f511eba06af87be57b9fcb38da89e6 | same |
| F01 seller-maker shares bg0001/bg0061 | 29/1 | 21/10 |
| F01 total traded volume |49|50|
| entrant shares acquired F01 |13|13|
| entrant final cash minor |99931483|99931474|
| formal background submitted/accepted |1563/1563|1563/1563|
| background cancelled/accepted |1069/1069|1063/1063|
| background fills on actions |484|491|
| background rejected |0|0|
| exact final semantic SHA |84f5851d2d2044345172feb599037ac1a97b483787af747fec1e9de4ec4bfe2c|c62f751720f4c1c1ef54e5afbf9cfb54a2a9c02298dfe0777e99da0012e9f9ae|
| ordered phase schedule SHA |f1889293130af13be348806b43c4baa1b230cb9346c1b49b6580800d29f04611|ebe240ff9f31de1c2145373df12c07a0206b69be69be3030ff4579f699e81a7c|

Both independent RunManager recovery fingerprints match their own committed live final state; SQLite timeline verify_hash_chain true. Candidate changes allocation and actual price/cash, not just ordering metadata; less skewed for F01 here, not calibration or evidence all markets improve. No equivalent full candidate model ranking claim. Future qualification: independently precommit exact seeds and actual actor scheduling plan identity with complete 720/180 source/exogenous/replay and Windows group16, preserve default behavior, compare distribution of maker allocations, queue exposure and competitor metrics without arbitrary equalization. No need to run those absent a decision to promote.

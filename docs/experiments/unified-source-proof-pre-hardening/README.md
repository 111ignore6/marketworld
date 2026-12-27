# Unified research edition source integration qualification (not native)

Actual local candidate commit 0faed7fc2f8218f908ce6c0c0ca0e1cad66b23b4, tree a8c00f3f0e0dd2b1fbbdcd92f462cc7ed565be92. Exact corrected PR31/32/33 heads in source-provenance.json. No executable branch published and no prior branch modified.

Reconstruction: checkout f954e4ad, merge 7499191 then 119540bf without committing; resolve .gitattributes, control/economics.py, scenarios/economic_trial.py, scenarios/network_world.py by restoring four base-merge-* text files to their original paths (names encode paths). Commit this local merge with any identity; verify merge tree equals baa216e30186bb26199f22f31b7a0c58094c1ba3. Apply final-source.patch.txt, then verify staged tree equals a8c00f3f0e0dd2b1fbbdcd92f462cc7ed565be92. Reverse apply check against actual final tree passed. Patch only intended source/tools/tests/workflow, no private run files.

## Exact final source results
Five actual 20/100 worlds, same improved core, continuous120+formal180 six-window scope, external independent buy-hold process (policy seed42) and explicit profile separation. No assertion of real-hour cadence, 24-window market adapter, native qualification, sandbox certification, competitiveness or score ranking. Full market+version-specific exogenous regeneration, immutable evidence commitment and independent actual ledger/tape replay all complete. Actual report files exclusively research-report.json, with official metric fields absent and both eligibility flags false. All source manifest file hashes verified exact after each run and matched across all profiles.

| Profile | Seed / regime | Background / entrant fills | Complete durable tape trades | Corrected formal periods |
|---|---|---:|---:|---:|
| canonical normal V1 | 42 normal | 6,794 / 21 | 11,402 | 180 |
| canonical normal V2 | 42 normal | 6,688 / 21 | 11,246 | 180 |
| stochastic V1 | 42 supply crisis | 7,012 / 21 | 11,620 | 180 |
| stochastic V2 | 43 information noise | 6,746 / 23 | 11,286 | 180 |
| service-cost V2 | 42 elevated | 6,755 / 21 | 11,313 | 180 |

All five passed six actual negative checks on copied sealed evidence: typed control refusal, matrix refusal, trusted-hash mismatch, independently recomputed semantic unified manifest mismatch even with refreshed hashes, reported-period tampering with refreshed hashes, injected official report refusal. Original run hashes remained unchanged. See five-profile-sanitized-source-results.json for full aggregate-only proof digests, counts, and denial reasons. No payoff pass criterion.

Initial local source trial service verifier rejected private service projection subtype. Adapter narrowed to exact trusted service subtype only on service-cost profile, keeping canonical/stochastic exact type guards. All five final worlds rerun after that source hash change to avoid false provenance. Full original SQLite/ledger/report/proof/account data remains local, not published. Archive only aggregate metrics, immutable hashes, source code and tests. Earlier WIP checkpoint explicitly unqualified.

## Compatibility
Exact corrected PR33 before vs final integrated ordinary 20/100 normal seed42 cash default: completed and independently recovered both; identical state fingerprint, public projection, action/trade counts, old score and old liquidation bytes. SQLite physical size 1,884,160 vs 1,888,256 bytes (+4KiB); no bitwise database equality claim. Source reproduction script included. Existing legacy and standalone output paths retained; integrated official admission keeps union of safeguards.

75 focused combined tests passed on Linux incl existing stochastic/service/market and new entry/CLI/reducer gates. Ruff clean; focused strict mypy 9 source files clean. Native five-profile workflow is prospective, not run; Windows must attest exact checked out HEAD/tree, installed-vs-checkout module SHA, fixed manifest + entrant input SHA, market artifact/tape/ledger and semantic negative checks; reducer requires all five. No native extrapolation or publication yet. Root review required before actual native branch publication. Six-window lock remains; later 24-market-windows/day vs 180 decisions adapter distinct work.

# Independent adversarial audit of public-known H/H0 pure metrics

Source commit: 73880e3d560119807a1f70593e1848e24a6b6979 (tree 5f46dfb7ec0cb3bce0896e2f067eee984bf821a1). Exact metric module SHA256 11dd6453d0fdf7ea9762066593380a4174503f4a1310d944e9ebaf88a8500290. Fixture SHA256 2dc5ed1e1544e58c67b6df09ce7dd1e2a35309000f00b20bb3cb15fdb2a75736; observed result SHA256 89f53bc3c5a2a1d985cc6888b25c22af7c5b02410634fe042e37be6f23794d1c.

Reproduce with an exact checkout of the above metric module, copy to same directory as adversarial.py and run python -B adversarial.py. This is purely synthetic logical input; it creates no physical nominal world, actual seed draw, market, order book, database, or actor run. It is not admitted paid evidence. Baseline uses 720 declared public frames, 20 symbols, synthetic accepted per-symbol submit events; H1 gives exactly +100bp paired effect. Observed old source accepted all malformed inputs:
- trade on rejected submit or cancel;
- globally duplicate trade ID across symbols;
- same-tick post-cut additional trade shifts +100bp to +499.5bp, and same-tick after final cut is counted;
- intraday reference change is silently ignored when restored by day close;
- duplicate four-target tuple is accepted by physical truth pair, producing only -500 synthetic target units instead of -2000 for all four.

The actual sealed ledger adapter can independently reject several contradictions. These observations establish missing guards in the pure layer only, not that a composed actual market verifier accepts these inputs. The actor profile has no participant order/cancel after formal post-background cut, exact daily reference constant across 24 windows, and physical target tuple must be four distinct issuers. Proposed safeguards should preserve valid equal-day/issuer-weighted paid VWAP, explicit null for missing paid observations, no arbitrary materiality/sign requirement, and separate reference returns. No default/source changes, market runs, or ranking.

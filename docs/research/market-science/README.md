# MarketWorld scientific validity audit (2026-12-28 Beijing)

This is a research track, separate from the accepted Windows backend (ecd0de0) and participant UI (b5dd069). Engineering correctness and benchmark scientific validity are distinct. Do not change the official interpretation of old results or promote any experimental flag based on a single favorable test. The user owns the local frontend; existing UI branches remain unchanged.

## Findings and priorities

| Finding | Evidence and classification | Candidate / next qualification |
|---|---|---|
| Untraded genesis price treated as an actual transaction in maker quote midpoint | Confirmed mechanism. In 10 paired full 20/100 worlds across 5 scenes, 2 seeds, legacy 80/80 actual one-share round trips positive. Repeated scene origins reuse the same seed/prehistory, **not 80 independent observations**. Cash controls (24/24 same initial assets) retain identical next quotes with no print. Anchor candidate has no initial opportunities; actual 8 later transition-shock round trips lose. | Explicit reference-on-untraded-v1 replaces initial price only when last_trade_tick is None. Legacy default preserved. Probe/ordinary/cash evidence in maker-anchor-actual-report.md. |
| Background trader allocation confounded industry with role | Confirmed deterministic design bug: modulo firm/role/industry periods align at 20/100. All 64 audited seeds have Cramér's V=0.843 and 4 all-maker firms; 50/500 V=0.914, 100/1000 V=0.805. | Independent seeded-stratified-v1 policy, same role totals in 20/100, mandatory maker and finite capital. Across 64 seeds at 20/100 mean V=0.095 and 0 all-maker firms; 50/500 V=0.028; 100/1000 V=0.020. Derived seed mapping does not use future economic output. |
| Overall upward reference regime coverage | Existing 175 engineering arm report: random strategy positive in 25/25 scene × seed cells, beats buy-hold in only 4/25; 5 unique seed clusters, not 25 independent samples. Actual 64-seed generator audit shows V1 normal reference composite rises in 62/64, V2 all 320/320 scene-seed pairs rise (not traded returns). Pure rumor/correction scenarios preserve reference projection exactly as intended. | Add precommitted economic regime families, not arbitrary price noise. Broad 40% final-demand stress generates V1 declines in 64/64 but V2 remains positive in 64/64. V2 explicit paid-service-cost sensitivity creates genuine losses with independently conserved real funds; prototype below. |
| Deterministically scheduled news | Existing shock dates/sectors/signs/durations/corrections repeat across seeds; no future projection detected in relevant tests, but fixed event scripts cannot constitute blind shock evaluation. Published engineering seeds inferable from public reference history (4/4 closed-candidate identification), as expected for disclosed engineering seeds. V2 30 vs60 days adjusts genesis raw reserve; cross-horizon comparisons not paired. | Explicit reproducible stochastic event schedule, secret operator seed commitments for future blind trials, no changing disclosures or leak to entrant. Generator qualification 640 cases but supply shock bindingness V1 63/64, V2 48/64; not every nominal shock is economically effective. |
| Thin-book price-taking and self-print feedback | Actual controlled V14 min-world matches orders at arbitrary extreme price when non-value actors lift/hit best quote, even with zero initial entrant holdings; one manipulated print affects later maker quotes. This demonstrates a possible mechanism, **not prevalence in 20/100 notional profile**; full-market check pending/see separate evidence. | Experimental actor-specific price willingness with independently seeded urgency, finite capital; do not introduce artificial global price clamp or assume suppression in all worlds. |
| Last-price mark and risk-period interpretation | Minimal actual experiment can raise marked return +818.18% with one expensive share, no executable bids, residual holdings. This is an adversarial score risk, not claim prior 175 runs used it. Published liquidations vary systematically: buy-hold 25/25 full liquidation > marking; mean-reversion only 13/25 fully executable. Existing 180 decision worlds report 181 periods incl additional terminal valuation step. | Candidate independent research score separates settled cash/actual executable liquidation/residual marked value, provenance diagnostics and explicit 180-period window. It does not declare a winner from mark alone or replace official score. |

## Primary orthogonal actual experiment

Research-only direct trial options (unavailable in official typed control/matrix admission) are independently versioned:
- maker_quote_anchor_policy: initial-or-last-v1 (legacy) or reference-on-untraded-v1
- background_role_allocation_policy: cyclic-v1 (legacy) or seeded-stratified-v1

Precommitted factorial manifest tools/maker_role_factorial_manifest.json; four arms with exact same exogenous settings, 5 scenarios × 3 seed clusters, 60 full 20/100 continuous trials intended. Same seed background draw streams for unaffected mechanisms; pair exogenous publication hashes, independent durable fill/score verification, no unfilled profit, exact finite budget. Compare the two factors and interaction separately, including history coverage, two-sided quote and actual flow, affordability, storage and wall/RSS. Do not launch formal competition from this research branch. Source pilot evidence and Windows artifact record track observed scope. Missing trials must remain missing.

## Independent supporting studies

The archived .py.txt scripts may be copied to a separate writable scratch folder as .py and executed with PYTHONPATH pointing to the exact original b5dd069 source, or the explicit research candidate when noted. Summaries retain individual paired outcomes and SHA of original complete evidence. The market-wide demand stress uses the real economic generator with a substituted explicit research shock schedule, not a mocked exchange or artificially overwritten prices; it deliberately does not publish a scored world or a canonical scenario. Actual paid V2 flows under transition (64 paired seeds) show technology final demand +40.07%, realized final sales +34.01%, internal sold -6.78%, production -0.12%, revenue -0.13%. The lack of price uplift is consistent with constrained supply substitution at fixed offers, not necessarily a bug.

Independent prototypes in prototypes/ are archived patches against b5dd069, **apply each separately in scratch**; do not stack them blindly or treat them as part of the official backend. The economic, calendar and scoring candidates require further formal versioned integration and separate end-to-end/native verification. Source smoke evidence and controlled fixtures cannot stand in for an actual held-out LLM benchmark.

A scientifically defensible future qualification requires:
- No false future release; event schedule, policy and seed commitments before entrants run, distinguish synthetic engineering and undisclosed holdout.
- Across sufficient independent seed clusters and market regimes, publish matched excess return relative to buy-hold/cash, downside/maximum drawdown, executable liquidation completeness and residual exposure rather than a single unqualified return. Preregister scenario weights, decision budgets, and missing/failure handling.
- Deliberately test adversarial policies and ordinary baselines. Scientific failures are not invalidated by accounting recovery; valid real fills can still expose poor mechanism design.
- Calibrate simulated spread, depth, turnover, return behavior, drawdown and impulse response to independent empirical reference data before claiming real-market representativeness. Useful methodological references: [ABIDES, high-fidelity market simulation and impact experiments](https://arxiv.org/abs/1904.12066); [The Problem of Calibrating an Agent-Based Model of High-Frequency Trading](https://arxiv.org/abs/1606.01495) cautions against relying on stylized facts alone.

### Source factorial pilot (three paired cells, 12 actual worlds)

All 12 source arms completed independently recovered durable matching and exact per-cell exogenous hashes; these are not native Windows results.

| Scene / seed | Factor arm | Never traded in history | Complete probe trips | Net settled minor | History fills | Formal background fills | Two-sided windows |
|---|---|---:|---:|---:|---:|---:|---:|
| normal / 42 | legacy | 8 | 8 | +937 | 3014 | 7028 | 3600 |
| normal / 42 | anchor only | 12 | 0 | 0 | 2750 | 4104 | 3600 |
| normal / 42 | roles only | 0 | 0 | 0 | 4594 | 6785 | 3600 |
| normal / 42 | combined | 0 | 0 | 0 | 4587 | 6785 | 3600 |
| supply crisis / 43 | legacy | 8 | 8 | +486 | 3009 | 8396 | 3600 |
| supply crisis / 43 | anchor only | 12 | 0 | 0 | 2701 | 5520 | 3600 |
| supply crisis / 43 | roles only | 0 | 0 | 0 | 4577 | 7120 | 3600 |
| supply crisis / 43 | combined | 0 | 0 | 0 | 4567 | 7120 | 3600 |
| transition / 15491385149456380298 | legacy | 8 | 8 | +917 | 3164 | 7043 | 3600 |
| transition / 15491385149456380298 | anchor only | 12 | 4 | −47 | 2740 | 4091 | 3600 |
| transition / 15491385149456380298 | roles only | 0 | 0 | 0 | 4591 | 7435 | 3600 |
| transition / 15491385149456380298 | combined | 0 | 0 | 0 | 4585 | 7435 | 3600 |

Zero probe trips means no eligible actual trade under the precommitted criteria, not a claim of equal profitability or no opportunity outside this specific exploit. The initial anchor issue and role allocation interact; role diversity appears to improve prehistory traded-name coverage rather than merely suppressing exploitation. The combined effect requires the precommitted 60-arm Windows qualification, ordinary comparators, and further intervention testing before any official promotion.

Detailed research files (per-seed summaries, source pilot, independent prototypes and reproducible scripts) are archived in [research-support-evidence.zip](research-support-evidence.zip); SHA-256 and per-file hashes are in research-support-evidence-manifest.json. Extract into an isolated scratch directory, never into the user's accepted checkout.

# Calendar cadence falsification: 6 decision windows vs 24 market windows

Exact guarded host 2e85e07689dfcf980e0ce253c6f6d599839bd71f, package 19579b385cd0b294ff8bf27329b3fed06f8d6696. Preregistered seeds 101 and 202, canonical normal V2, 20 firms/100 actors, actual 120-day matching prehistory, first 3 calendar days formal simulation, no entrant trading, 6 or 24 windows/day, guarded inventory-v1/notional-v1/seeded-stratified-v1/reference-on-untraded-v1/bounded-willingness-v1. Actual RunManager/SQLiteStore :memory: group1, synthetic authenticated actors; no wall-hour, no native V14 physical persistence; checkpoints disabled for bounded diagnostic. Manual loop calls same advance/execute_background_window and sentiment update as continuous history, not packaged HTTP orchestrator.

## Hypothesis and source

network_world.py: operational truth and flows once per day; common six public release points map to 24 with stride 4, identical daily disclosure/reference marks. Full ledger files have different config headers, not identical full hashes. economic_world.py:187–197 PublicSentiment scales decay by stride4. background_market.py:365–504 cancels previous-window orders, refreshes makers, and generates one nonmaker action per current tick. No equivalent normalization of order arrival rate/size; each opportunity repeats 4x, jitter keyed by absolute window. Same nominal market day does not imply same order-flow law. Known momentum direction defect amplified by cadence. continuous_history.py:236–303 actual prior history uses 1 matching session/day: both identical prefix, but 1→6 vs 1→24 at admission. Comparing historical and formal volume must account for this, even if economy unchanged.

## Actual measured effect

Within each pair, every 150-day V2 truth accounting row, company opening and firm metadata, aggregate truth summary, negative-day public views and 180 mapped common formal packets exactly equal (index 24 = 4 * index 6, window mapped). Full actual matched history market/journal and equity sample hashes identical.

| Seed / windows | Accepted orders 3d | Accepted cancels 3d | Actual fills | Actual shares | Fee minor | Momentum net shares | Maker net shares |
|---|---:|---:|---:|---:|---:|---:|---:|
|101 / 6|2161|1475|664|1473|4430|+648|-618|
|101 / 24|8644|5886|2674|5904|17724|+2592|-2483|
|202 / 6|2162|1483|664|1447|4704|+612|-588|
|202 / 24|8646|5910|2683|5852|18974|+2448|-2476|

No rejects in this bounded sample. Difference is the outcome, not pass counts. Gross turnover 101 5,169,780→20,698,536 minor; 202 5,408,273→21,858,301 minor. Both momentum groups purchased exactly 4x net shares, makers supplied roughly 4x. Actual role net inventory sums zero, gross fill side shares sum 2×market volume.

| Seed/day | Shares 6→24 | Fee 6→24 | Mean abs close gap bp | Max abs gap bp | Different closes /20 |
|---|---:|---:|---:|---:|---:|
|101/1|504→1959|1516→5896|7.017|18.635|15|
|101/2|494→1968|1492→5902|5.323|22.117|11|
|101/3|475→1977|1422→5926|4.545|26.569|13|
|202/1|471→1939|1500→6270|4.275|23.485|9|
|202/2|491→1966|1602→6376|7.138|19.392|14|
|202/3|485→1947|1602→6328|6.565|22.792|13|

Daily mean absolute movement across all 20 issuers remained small: 101/6 6.842,11.125,8.134 bp; 101/24 9.248,8.708,8.203; 202/6 9.694,12.057,10.182; 202/24 10.427,11.326,10.364. Thus 4x volume/transfer/fees not 4x daily price risk in this small sample. Role cumulative net shares (liquidity,maker,momentum,noise,value): 101/6 (-6,-618,+648,-25,+1); 101/24 (-115,-2483,+2592,0,+6); 202/6 (-74,-588,+612,+44,+6); 202/24 (-121,-2476,+2448,+136,+13). Exact daily gross role shares, per-actor L1 inventory change and cash deltas reported by reproducible script. Maker cumulative cash change 101 +2,123,134→+8,389,613; momentum −2,181,586→−8,726,453; 202 maker +2,231,203→+9,334,782, momentum −2,315,536→−9,262,399. No claim universal effect, old fee policy unchanged.

Control hashes:
* 101 truth 2241fec00152c49afc4f2566ef52e7822946d9ff1f79327764e79484d3429cb4; same market+journal c4b9727b2e8c3b2218da0361f90dece0e31d36d2c3e35cca6ae28b46088d512c; equity d535975e56e6f8a1335069c01c367f50adb350c13ecb03f4a7fa8071d4fb9527. Prefix 14448 orders,9765 cancels,4454 fills.
* 202 truth 2e0cffc2aff25b2872995201437e6e766ec4b2eec18c791ea00516ccade073f5; market+journal 8fb3b2a2bd47a4c2f6ce85a2d4dcf9fdbc9b63ba11a0ac326e0c89e54c584c69; equity 265db892acc0c8aabaf5220e95af9d221a42ed75af01c5506b30bab79d950aad; prefix14447 orders,9771 cancels,4508 fills.

## Rank/profile and design

Confirmed cadence dependency, not established ranking bug. research_edition_contract.py:53–145 hardcodes 6/fast-forward committed identity, unranked. paced_http_full_plan.py:30–75 separate accelerated-24x6 committed identity includes world config,720 market windows,180 decisions,5s nominal period and physical boundary, unranked. evaluation/research_durable.py:165–185 rejects non-6 and paced. evaluation/intraday_research_scoring.py:452–495 rejects non-24 and unsupported pacing/transport/model (V2 requires separate proof); its two sampling grids (178) from one recovered market not two economically identical markets. comparison.py:21–45 checks scenario, manifest SHA, information SHA, timeout by case+seed; generated manifest duration differs (economic_trial.py:245–266). Honest generated arms cannot mix in same case/seed. Generic comparator does not independently attest cadence if caller falsifies labels, no demonstrated vulnerable accepted guard path. Research cohort board verifies fast-forward and plan identity, unranked (cohort_research.py:151–188). Do not use paced 720-window qualification as validation of 180-wave economic quality or vice versa.

If 24 mode intentionally creates richer active market, preserve distinct profile; explicitly identify cadence and actor-refresh-law in all benchmark plan/board identities and user-facing daily turnover measures. If 24 intended merely finer observation of comparable economy, add separately versioned process with fixed per-role calendar-day arrival intensity and notional/quantity budget, seed events independent of numerical tick index; makers can refresh more often while preserving independent size/refresh/execution budget. Do not divide each 1–4-lot order by four mechanically. Example assign six seeded slots per nonmaker among 24 by calendar-day/actor/slot. Compare held-out daily executed volume/turnover, depth/spread, inventory/cash/mark distributions, event response and actual entrant rankings with preregistered equivalence tolerances. Exact price paths need not match if extra quotes intentionally affect dynamics. No implementation here.

## Corporate ownership linkage: intentional model boundary

V2 fixed declared firm shares used as reference denominator (network_world.py:208–211,342). notional-v1 active roster capped 80% of listed shares at genesis; summed active holdings cannot exceed listed shares (background_market.py:139–173). PortfolioLedger tracks secondary-market cash/inventory/journal and SYSTEM:ISSUANCE offset; operational network independently settles company purchases/sales. No attributed dividend, primary issuance subscription/buyback, ownership rights or bankruptcy/delisting here; residual outstanding shares outside active roster have no individually modeled holder. Price quote not an enforceable redemption of company assets. Legitimate synthetic secondary market simplification if documented: mark P&L not comprehensive shareholder total return, no claim unified reconciled corporate/trading economy or secondary market financing feedback. A genuine defect would be modeling such transactions without entitlement/cash/share adjustments, overshooting issued shares, or double-counting residual float; not demonstrated here. No broad rewrite proposed.

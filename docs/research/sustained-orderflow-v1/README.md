# Final targeted research distinction: transitory versus staggered directional demand

2026-12-28. **24 partial actual branches**, no full-hour, no production edits, no default change, no native Windows or formal ranking assertion. This is the final short diagnostic of whether weak persistent impact is necessarily structural or partly normal resiliency to a transitory shock. Same frozen isolated ladder candidate `e1c12884b27299807e668ad33f649d1cda3d7de1000b3da960131658ee6235b7` from [maker-ladder-research-v1](../maker-ladder-research-v1), exact guarded package commitment `6b1aa4acda23a45228b90ffbbb7b07431734fb8ff4f92fb321246d89d545a39a`.

## Precommitted design

Driver SHA256 `4ab83911c8393d551ce26009775fa7bc1446b8e0a5bff0ccf2f1511fe66b300c`. Four new deterministic seeds 809,907,1009,1103, selected before outcomes. Same underlying V2 normal 20 firms/100 backgrounds, 24 windows/day, actual common 120-day baseline history, bounded willingness, seeded-stratified roles, continuous history, V14 Lab, 75/25 reference maker anchor, notional liquidity, inventory-v1; candidate activates only first formal tick. Two workers. Hold, one-time demand (whole fixed quantity at window 1), staggered demand (five deterministic equal integer lots/chunks, nearest-first remainder, at windows 1/5/9/13/17), two profiles. Same baseline selected instrument by first observed executable largest affordable aggregate ask, same predeclared absolute quantity equal to baseline top aggregate and price limit baseline ask + 3 base spreads. Worst-case quantity × limit plus integer fee total <= 50% initial available cash; no price chasing, no re-tuning, unfilled residual immediately canceled using authenticated durable action. Record every before/post quote through window 24 and actual cash, fees, orders, fills, account, market volume, depth and independent durable read-only hash/replay. Same public projection across all six arms per seed. No synthetic fills or hidden scoring.

## Results — all 24 partial branches replayed successfully, no reruns

One-time orders fully executed in all four seeds and both profiles. Staggered orders fully executed in only two seeds; other two got exactly two of five chunks. Equal requested quantity/budget is **not** equal realized demand in those two seeds. All four staggered arms in each profile preserved an ask (zero missing post-action asks); one-time left one missing ask in each seed and profile. Quotes recovered by next window. No missing mids imputed.

| Seed | Full one-time quantity | Staggered filled | Last staggered actual fill |
|---|---:|---:|---:|
|809|7,231|7,231|17|
|907|11,418|4,568|5|
|1009|7,452|7,452|17|
|1103|7,173|2,870|5|

Same in baseline and ladder. For the two equal-executed seeds, common 23 observed midpoint windows (exclude one-shot missing ask at w1): staggered minus one-time mean midpoint separation −0.087 / +0.065 ticks baseline, −0.174 / −0.022 ladder (seed809/1009). At w24 last sale impact vs matched hold is 0 and +2 ticks, identical one-time/staggered in both profiles. W24 midpoint impact vs hold one-time +0.5 and +8.5 ticks, staggered +1 and +8.5, respectively. Peak within-window impact **can** be greater for staggered: seed809 baseline 2→7.5 ticks, ladder 4→7.5; seed1009 both 8.5. Persistent response not uniformly strengthened. These small, fixed-seed tests do not establish a statistical distribution or universal sign.

### Why two staggered paths did not fill — matched pre-action hold check

Every zero-fill order at planned w9/13/17 returned accepted, then successfully canceled, in both baseline and ladder, preserving cash. There was visible ask depth. These were nonmarketable at the frozen price limit even in the hold counterfactual, not rejected or absent liquidity.

| Seed | Fixed limit | planned tick | Hold before ask | Staggered before ask | One-time before ask | Hold / staggered / one-time last |
|---|---:|---:|---:|---:|---:|---|
|907|3992|9|4233|4233|4233|4233 / 4233 / 4233|
|907|3992|13|4307|4307|4307|4307 / 4307 / 4307|
|907|3992|17|4065|4065|4065|4065 / 4065 / 4065|
|1103|6343|9|6724|6724|6725|6724 / 6724 / 6725|
|1103|6343|13|6842|6842|6843|6842 / 6842 / 6843|
|1103|6343|17|6456|6456|6458|6444 / 6445 / 6447|

Prices identical across the two profiles in this table. At w9 the hold market moved well above limit without any participant intervention, making all later fixed-limit chunks non-executable. Thus no-fill behavior is economically meaningful; not a lack-of-response defect or proof of own price impact. Don't force fills or chase future quote.

## Interpretation and limit

Order-flow causally and durably changes market trades, inventory and costs. Replenishment occurs quickly in this regime. Redistributing fixed demand can reduce immediate liquidity exhaustion and sometimes raise peak midpoint excursion, but on the two fully executed matched seeds it does not consistently increase sustained separation. The two partial-fill cases exhibit ordinary fixed-limit exposure to common market moves; they cannot establish equal-volume causal dose response. A highly mean-reverting price process is not intrinsically invalid: temporary flow can have temporary impact in real markets. Combined with earlier high entrant market share/weak separation, these tests warrant further independent calibrated scenario validation **only if the product goals require stronger price discovery**. No arbitrary permanent impact, forced fills, guaranteed returns, or default candidate promotion.

## Reproduction and archived bytes

Scripts, precommit, exact log, safe full 24-branch summaries and analysis archived. The compressed result source `results.json.gz` decompressed SHA256 `f354fe3fa451bc387011985fea6ed23c29ce98b97174188abe18bb6b35338ee5` (864,959 B); gzip SHA256 `63cb35f999bab4aec896a2b28a9ba4c1be9bd91937667c85ca3d5d6a03e03f0c` (77,525 B). Analysis `sustained-analysis.json.gz` decompressed SHA256 `47649d06443d763166879cfac157f0797326f67372100652c2b41bba490edab8` (271,041 B), gzip SHA256 `dd5bfb95c5eabd11eba00773fae11ab721183c72d4519ae728cd82baa1d8fa91` (10,555 B). No raw DB or account identities/credentials uploaded. For rerun, extract guarded runtime to `/tmp/pr56-audit/runtime/packages`, put candidate source and scripts under `/tmp/mw-b-ladder`. Execute `PYTHONPATH=/tmp/pr56-audit/runtime/packages python -B /tmp/mw-b-ladder/sustained_driver.py /tmp/mw-b-ladder/sustained-results` with nonexistent output; then `python -B /tmp/mw-b-ladder/sustained_analysis.py`. Raw DB SHAs differ due generated credentials, verify observed metrics and full state replay. Actual runs stopped after 24 ticks as preregistered; no score/complete market claim.

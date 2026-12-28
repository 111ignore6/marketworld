# Optional role-notional sizing v1 — independent short research proof

2026-12-28/29. Research-only optional candidate; final guarded product/package unchanged. No frontend, production default promotion, native Windows full qualification, full real-time hour or formal model ranking. Original source validated by exact guarded ZIP SHA256 `637f83f5f9e72c744879b10857609d2690b85973d4ca85e770b325c88d888676` (21,159,779 B, all 1660 CRC members green); source map commitment `6b1aa4acda23a45228b90ffbbb7b07431734fb8ff4f92fb321246d89d545a39a`. Separate candidate source is a research copy of original background_market.py, not a change to the installed package. Independent review found no blocking constraint/slot issue.

## Precommitted candidate

Source SHA256 `439c79e4b82cacbdb5ae82f3a68fa3dd5a880fba073c916bcc54d3a3ec1d4782`, diff `60e9c553401d0914b7aa937308d14fa6d1a9cf2a9e5299032cf5c489a95a693d`, driver SHA `14bee19c21643e0ee88a46309650128c1829563ce0e48a89f332306e2659df3c`; unit test `d359d89ae68f0d743900272df82a8c65eabbc5622a477d96c13421f793cbb84f`. Approved before outcomes. Activate only formal background refresh via `candidate_background_market.execute_background_window(..., role_sizing_policy="role-notional-sizing-v1", role_sizing_audit=dict)`; maker_policy remains inventory-v1, fixed-lots-v1 default untouched. Original base intent, bounded willingness helper and inventory maker function byte-equivalent within copied module. Separate RNG namespace `role-notional-sizing-v1:{participant_id}` keyed seed/actor, single deterministic intensity draw stable across windows, no direction stream consumption.

| Existing role | Per-intent notional budget intensity (bps) |
|---|---|
| value | 300–700 |
| momentum | 200–500 |
| noise | 100–300 |
| liquidity | 300–600 |

These bands are declared research hypotheses (value/liquidity relatively larger; noise smaller; momentum intermediate), not fitted to observed results or calibrated to actual exchanges. Heterogeneous sizing is a known agent-based modeling concept; see [ABIDES noise agent](https://github.com/jpmorganchase/abides-jpmc-public/blob/main/abides-markets/abides_markets/agents/noise_agent.py), [ABIDES RMSC01 configuration](https://github.com/abides-sim/abides/blob/master/config/rmsc01.py). No code copied from either.

For each existing eligible nonmaker intent, budget=floor(min(initial cash, initial stock×current public reference)×intensity/10000). Original direction, slot, limit price and price-willingness gate untouched; if original intent is empty, do not resurrect it. Buy unit lot notional u=price×lot_size, fee_bps=f. For integer budget/cash C, maximum affordable lots exactly ((C+1)×10000−1)//(u×(10000+f)); take min from budget/current available cash, lot floor, durable max 2^31−1 shares. Sell quantity likewise lot floor by gross notional budget and current available non-reserved holdings. Zero feasible lot => skip, not forced action. No new shares, cash, oracle, future data, changed issuer allocation, quote center, direction, maker or strategy parameter. This is NOT inventory-target balancing; asymmetric stock/cash and persistent one-way demand can remain. Explicit budget/cash/inventory skip accounting, separate original no-intent, actual durable rejection remains visible. Tests 2400 deterministic mixed-role cases exact old base intent, source parity, independent actor randomness, maximal feasible integer lot, fee floor, reserved cash/stock, no minimum forcing, no original side/price change. All pass.

## Actual experiment

Six new fixed predeclared seeds 1601,1709,1801,1901,2003,2111. Baseline and candidate share **byte-identical closed actual 120-day prehistory**; change only role sizing at first formal refresh. V2 normal, 20 firms/100 backgrounds, 24 windows/day, single-level inventory-v1 maker, reference-on-untraded-v1 anchor, 75/25 reference/last center, bounded-willingness-v1, seeded-stratified roles, same early public scripted stimulus (rumor at window9); 13 actual ticks, 2 workers. Matched hold/full arms per profile: baseline first observable largest eligible aggregate ask selects symbol and absolute quantity; same bound limit=baseline ask+3 spreads, worst-case cost+fee<=50% initial cash. No-fill or partial residual canceled via actual durable action. Independent read-only hash/state/cash/fill reconstruction, first measurements before and after own order, +1/+4/+12. No rank or complete market claim. All 24 branches succeed, no rerun.

### Outcomes

| Profile | Median hold background-only volume | Median hold mean fill size | Full-arm median entrant volume share |
|---|---:|---:|---:|
| fixed baseline | 1,222 shares (1,158–1,348) | 2.494 shares | 87.48% (85.44–89.86%) |
| role-notional candidate | 4,998.5 shares (4,682–5,155) | 10.029 shares | 64.26% (58.30–68.38%) |

All 6 baseline entrant fills complete; candidate 2/6 complete, 4/6 partial only 4–16 shares below original requested qty (other participants took depth before first entrant order; partial cancellation accepted). No cash cap needed. No background rejection or increase in zero-stock or zero-available-stock accounts in either profile; no negative cash. Candidate minimum ending nonmaker available cash 97,140,802 minor across these 24 partial test arms compared baseline 97,383,894; no full-period claim. Candidate sizing skips count zero in these particular short runs; synthetic finite-balance zero cases separately passed. Each role's 1,248 actor-windows across six hold worlds reconciles original eligible intents plus original no-intent, eligible equals emitted plus sizing skip, emitted equals durable role submit count.

Signed actual role-side matched quantity totals (six hold worlds; a trade between two roles contributes to each actual side, not summed as unique volume):

| Role | Baseline bought / sold | Adaptive bought / sold | Mean side fill size baseline → adaptive |
|---|---:|---:|---:|
| value | 3 / 201 | 31 / 1,191 | 2.06 → 11.86 shares |
| noise | 989 / 569 | 2,022 / 1,289 | 2.56 → 5.44 |
| momentum | 3,005 / 0 | 11,947 / 0 | 2.48 → 9.85 |
| liquidity | 1,367 / 1,629 | 6,439 / 7,656 | 2.47 → 11.60 |

Value original no-intent 1,145/1,248, momentum 35, liquidity 38, noise 0; this is not inactivity manufactured by sizing. **All momentum fills are buys even in original profile in this short sample**; candidate amplifies existing net-long skew (possible long-history opening reference issue, not diagnosed by this quantity-only experiment; separate role-behavior audit advised). Do not change role direction or parameters after this result.

### Limits and recommendation

Immediate ask disappears in 3/6 original and 5/6 adaptive full arms; all recover by next tick. Matched midpoint impact median +1/+4/+12 baseline 1/1/1.5 ticks, role-notional 1.25/1/1.5. Pre-quote median spread 8 ticks both. Larger role volume is meaningful, reduces overdominant entrant volume, but does not visibly cure weak persistent price discovery or one-level book. Short evidence supports **an opt-in candidate for longer independent validation only**, not release/default. Later evaluate sustained directional role behavior, explicit inventory targets and heterogeneous valuation if justified; don't force balance, fills or price persistence. User's original package stays unchanged. Use same frozen source for independent full scenario panel, preserve adverse results and formal holdout before any promotion.

## Reproduction / exact safe archive

Extract verified guarded ZIP to `/tmp/pr56-audit/runtime/packages`, put local candidate source, driver and test in `/tmp/mw-role-sizing`. Run `PYTHONPATH=/tmp/pr56-audit/runtime/packages python -B /tmp/mw-role-sizing/test_candidate.py`, then `PYTHONPATH=/tmp/pr56-audit/runtime/packages python -B /tmp/mw-role-sizing/driver.py /tmp/mw-role-sizing/results` with nonexistent output, then `python -B /tmp/mw-role-sizing/analyze.py`. Preserve source and precommit hashes; regenerated DB byte hashes can differ due random credentials, compare actual observable and state replay. No raw DB or credentials uploaded.

- `results.json.gz`: 18,025 B, SHA256 `d25f1e708d6ec09e09307627d508b07982f41d1ac5c375005ad37a3e5699cf75`; raw JSON 163,244 B, SHA256 `a9d28bc73c81f7b0f854d32a418568589371200eb718a3ef565ffe35b4a1c2fa`.
- `analysis.json.gz`: 9,763 B, SHA256 `b6237450e2db9b13b22ef64f27888520d379e79d3a8cc1c821e8e354c49b003e`; raw JSON 169,131 B, SHA256 `5cf837f975c70fb32cfccc8dac9aa353ead3c4696c9dfe7aa91b6808231fd245`.

Exact frozen source/diff/tests, precommit, run log and safe 24-branch outcomes and analysis archived. Results only conditional on this short scenario and common public stimulus; no formal model or economic validity claim.

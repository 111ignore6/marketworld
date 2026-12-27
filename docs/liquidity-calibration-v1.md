# Experimental background liquidity calibration

Baseline is f613d54 (includes cd4f297); the new `--maker-policy inventory-v1`
option is explicit and defaults remain **legacy**. This is a market-behavior
calibration, not a relaxation of matching rules, not a new scoring metric,
and not certification. Maker depth is separately configurable; depth four
increases each maker's initial holdings and base quote quantity by four,
not its cash. No account is topped up during trading.

The candidate chooses passive prices from the same published reference,
last trade, current visible best bid/ask and public sentiment. It also reads
only its own actual account balance. Inventory deviation relative to genesis
holdings shifts the center by at most two base spreads and the quote sizes
by at most ±0.5 times baseline lots around a 1.5x neutral size. Lot-rounded
buys are capped by available cash including the exact floor-rounded fee;
sells are capped by available shares. No missing-side quote is fabricated.
Given observed opposite best prices, bids are below the best ask and asks
above the best bid, so this policy does not aggressively sweep an existing
book as a maker. Ordinary maker/taker orders still go through RunManager,
and peer price-time matching determines all fills and transaction prices.

Use `python -m marketworld.scenarios.economic_trial --profile phase4
--scenario supply_crisis --seed 42 --background-group-traders 64
--maker-depth-multiplier 4 --maker-policy inventory-v1 --output <fresh-dir>`.
Keep reference scenario, start capital and group transaction settings fixed
when comparing the two maker policies at depth 4. Compare different depths
separately because they change initial inventory. Terminal report records
the selected policy label; database replay validates actual actions rather
than regenerating policy decisions. Use a separate new workspace per run.

Single seed 42, phase4 (12 companies, 50 background participants, 180
windows), cash-hold entrant, actual matching and V14 Lab seal/replay on
cloud Linux, group 64, public sentiment enabled:

| Policy/depth | Two-sided instrument-windows | Missing bid / ask / both | Actions | Rejected | Fills | Wall s | DB bytes |
|---|---:|---:|---:|---:|---:|---:|---:|
| legacy / 1 | 1494/2160 | 196/471/1 | 18099 | 47 | 4516 | 25.87 | 6692864 |
| legacy / 4 | 2078/2160 | 30/56/4 | 18693 | 14 | 3568 | 24.33 | 6860800 |
| inventory-v1 / 4 | 2105/2160 | 29/26/0 | 18847 | 0 | 3512 | 33.37 | 6922240 |

Missing bid and missing ask count empty books in both columns. Every run
passed independent recovery. An external order-evidence audit independently
recreated open-order remaining quantities and counted two-sided windows,
checked all fills against extant accepted orders, each side's limits, the
resting price, available order quantity and distinct participants; read-only
database hashes remained identical. The candidate is a tuned sample, not
universal: F02 still had only 125/180 two-sided windows; other 11 instruments
had 180/180. More maker inventory/depth explains most of the improvement;
the candidate adds 27 two-sided instrument-windows versus same-depth legacy,
reduces rejects and empties, and reduces filled trade count by 56. One run
per arm on a shared computer cannot establish performance causality; no
claim of real-world liquidity calibration, cross-seed superiority, Windows
acceptance, public untrusted-agent isolation or pressure/extreme capacity.

After fixing the candidate parameters on seed42, independently repeated
the same-depth comparison on held-out seed43, with the same other settings:

| Policy/depth | Two-sided instrument-windows | Missing bid / ask / both | Actions | Rejected | Fills | Wall s | DB bytes |
|---|---:|---:|---:|---:|---:|---:|---:|
| legacy / 4 | 1835/2160 | 128/294/97 | 18335 | 3 | 3461 | 27.96 | 6705152 |
| inventory-v1 / 4 | 2126/2160 | 18/16/0 | 18858 | 0 | 3649 | 38.39 | 6942720 |

Both runs independently recovered, and the separate read-only accepted
order/fill reconstruction repeated every coverage count and checked all
7,110 executions without modifying the databases. Legacy F12 was two-sided
in 0/180 windows; candidate F12 in 179/180, while F09 remained deficient
(147/180). The second seed supports testing the candidate further but the
two seeds and one scenario cannot establish broad superiority, sustained
fairness, Windows throughput, or general market realism. The slower
observed timings deserve a separate larger controlled resource screen.

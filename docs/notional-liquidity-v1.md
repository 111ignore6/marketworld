# Explicit finite notional liquidity option

Experimental, not the default or an acceptance gate. Use
`--maker-policy inventory-v1 --liquidity-profile notional-v1 --maker-depth-multiplier 1`.
All background opening cash and nonmaker genesis holdings are unchanged.
At most 80% of each firm's declared outstanding shares are allocated to active
simulated accounts (a modeling hypothesis, not a measured free float). After
ordinary nonmaker holdings, divide the remaining allowance equally among makers;
each receives at most the amount affordable with its opening cash at the public
genesis valuation. No additional stock enters later. Base quote size is up to
10% of allocated inventory or 10% of opening cash at that valuation (minimum
one valid lot and capped to a bounded order quantity). Inventory-v1 sets quote
size at 1.5× base when balanced, skews up to 2×, and caps buys/sells by actual
available cash with fees or shares respectively. No guaranteed fills, injected
prices or entrant-specific execution.

All profiles with a public share declaration validate genesis holdings
against listed supply. Formal and independent traded prehistory exchanges
both enforce this guard using their own opening public valuations.
Arbitrary legacy geometry formerly oversubscribed: 5 firms/1000 actors
seed42 depth4 assigned 228,788 shares on F05 versus 100,000 issued;
depth16 assigned 915,152. Such configurations now fail, not silently scale.
Standard profiles are bounded by 10 actors per symbol ×319 shares ×16
=51,040. Existing valid legacy allocations are unchanged.

## Admission diagnostics

Two-sided quotes alone do not establish adequate liquidity. Separately report
realized terminal marked stock exposure relative to a baseline's 90% target,
immediate executable terminal stock fraction, predecision best-level notional
and spread, and actual trade/turnover. Best-level notional is measured from
observed price × quantity, missing levels contribute zero; spread bps is
20000*(ask-bid)/(ask+bid) where both are observed. Report active share supply
and market cap explicitly. No universal guarantee or threshold.

## Previously observed bounded Linux paired measurements

The earlier cloud process completed four actual independent recovered runs:
12 firms, 50 background actors, 180 rounds, seed42 normal, group64, zstd-9,
external public baselines policy seed123. Common exogenous projection SHA256
`3e6f7781257fb8e49938cc74d3fc4f84f126f1945da8108f5087b79081153b88`.
The cloud environment subsequently reset: **original raw databases, logs and
patch were lost**. These figures are recovered from contemporaneous agent
reports; they are not retained proof or fresh reproduction from this patch.

| Strategy/profile | Stock exposure | Immediately executable | Two-sided | Median best bid/ask minor | Spread bps |
|---|---:|---:|---:|---:|---:|
| Equal-weight legacy depth4 | 41.930% | 2.228% | 92.731% | 30,254 / 13,478 | 15.367 |
| Equal-weight notional-v1 | 89.987% | 100% | 100% | 15,364,437 / 14,655,564 | 15.531 |
| Buy-hold legacy depth4 | 9.305% | 8.364% | 97.454% | 30,316.5 / 24,643 | 15.326 |
| Buy-hold notional-v1 | 90.205% | 100% | 100% | 15,363,493.5 / 14,655,977 | 15.528 |

| Strategy/profile | Fills (entrant) | Shares | Turnover minor (entrant) | Background/entrant rejected | Wall s | DB B | Peak workspace B |
|---|---:|---:|---:|---:|---:|---:|---:|
| Equal-weight legacy depth4 | 5,845 (2,034) | 27,027 | 68,170,000 (41,552,413) | 98 / 0 | 66.32 | 1,224,704 | 13,524,007 |
| Equal-weight notional-v1 | 3,468 (285) | 49,483 | 114,501,114 (91,339,083) | 0 / 0 | 49.43 | 1,216,512 | 13,319,026 |
| Buy-hold legacy depth4 | 3,604 (353) | 12,546 | 32,483,562 (9,101,833) | 0 / 0 | 35.66 | 1,196,032 | 13,159,175 |
| Buy-hold notional-v1 | 3,169 (14) | 48,790 | 112,990,055 (89,946,740) | 0 / 0 | 29.94 | 1,196,032 | 13,064,442 |

Previously observed opening listed capitalization 3,082,200,000 minor unchanged.
Background inventory at genesis marks increased 76,558,650 (2.48% of market
cap) to 1,634,394,366 (53.03%): a material change in active stock allocation,
not an engine optimization. Background-only matched turnover was 26,617,587
vs 23,162,031 (equal-weight), 23,381,729 vs 23,043,315 (buy-hold).
An independent audit at that time reconstructed all 16,086 fills with valid
accepted orders, resting price, positive quantities, distinct counterparties,
nonnegative cash/stock, reconciled terminal accounts/reservations and
conserved per-company shares. Those original files are unavailable now.
One seed and scenario, no Windows or general liquidity certification.

## Reproduced equal-weight pair on recovered source

The core and tests were reconstructed against 25ae7e5435ef678e27266806a6551f640b3f4c32.
Fresh Linux tests: 25 passed (background, economic trial, traded history),
strict type checks and lint passed. The equal-weight pair was rerun with the
same 12/50/180 configuration and exact external baseline, verified again
through read-only durable trades, terminal accounts and share conservation.
All functional rows in the earlier equal-weight table reproduced exactly,
including fills, shares, turnover, rejects, allocation, executable liquidation,
quote depth/spread, retained database size, sampled peak workspace.
Fresh wall time 56.583 / 26.517 s is not a performance conclusion.
The fresh recovered fingerprints:
- legacy `b58dfba1ef53bfe8bdf8682554757c3a9a8aed4af862deea5edbc6d685d5d409`
- notional-v1 `c318756ce7cccf4346c4a3b87e0eac7f44e2ec54fb5ab6eb87afd2a520336e17`

Fresh database SHA256:
- legacy `ddbcda9a76d561309237bf03e37c710d50597696857d649a5bc4ebd2e367d086`
- notional-v1 `59d7def69b8ba80bafb61cffdc064575dde894511df1bb4b5e2c6da1d0ad8d32`

Fresh evidence archive SHA256
`ab5fdd00bddb0a4c508d70f9261eda2e37f4ae4155a296da7ddf7fa8923d3fe5`
contains both sealed databases, reports, public top-book observations, manifest
and public-window logs, audit/reproduction script, and focused test log.
Original buy-hold results remain unretained reports only and were not rerun.

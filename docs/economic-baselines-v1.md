# Public economic comparator baselines v1

This is an explicit set of simple, reproducible synthetic-market comparators,
not seven trained financial models or real-market recommendations. All use the
same public JSONL protocol and actual finite exchange. The standard-library
entrant is `examples/entrants/economic_baseline.py`, launched once per trial:

```bash
python -I -S examples/entrants/economic_baseline.py --strategy momentum --policy-seed 123
```

The policy seed is an independent RNG input provided by the operator, not the
world seed. Cash and deterministic strategies ignore the RNG. Entrants receive
no private seed, future company state, operator files, or other agents' state.

## Comparator definitions

| Strategy | Fixed decision logic |
| --- | --- |
| cash | No orders. |
| buy-hold | During the first 30 windows, allocate 90% of initial cash equally across companies, sizing each fixed quantity from its first executable ask including fees. Accumulate only at observed finite asks. No sales or rebalancing; stop purchases after window 30. A thin book can prevent the target from being reached. |
| equal-weight | Every six windows, target equal quantities by value across all firms, with 90% of current marked portfolio equity allocated. Trade toward the target during the next six windows. |
| random | Every six windows, independently and reproducibly sample ceil(N/3) symbols using the policy seed, target equal value within those names with 90% of marked equity, and rebalance. |
| momentum | Every six windows, rank positive changes from oldest usable live two-sided quote midpoint in the preceding 12 windows, requiring at least six valid previous observations. Target up to ceil(N/3) highest scores using the same 90% allocation. |
| mean-reversion | Rank positive deviations below the arithmetic mean of the preceding 12 live quote-midpoint windows, requiring six previous observations. Same selection/target schedule. |
| fundamental | Rank positive relative book-plus-earnings yield: (latest publicly disclosed book equity + 20 × disclosed daily net income) / (public shares × current ask). Use only already-published disclosures. Select up to ceil(N/3) highest scores; same target schedule. The fixed 20 multiplier is a comparator hypothesis, not the hidden world model. |

For momentum and mean reversion, midpoints are observed live bid/ask midpoints,
not fills or historical OHLC. Public reference prehistory is not traded
price data. When sizing portfolio targets, a missing two-sided quote may
use the last-public reference mark for valuation only. If an existing position
cannot be valued, do not impute it as zero; skip the reallocation. Unknown
signal leaves the corresponding holding unchanged. A finite depth or
action cap can stop any target from being reached, and target allocations
do not guarantee the intended achieved exposure or return.

## Actual execution constraints

Economic-window-v1 now publishes `trading_rules` with actual `fee_bps` and
`lot_sizes` keyed by observed instrument. The original v1 contract has fixed
5 bps and lot size one; the entrant supports that explicitly labeled fallback.
Malformed supplied rule maps are rejected, not silently replaced.

Each new order crosses **only** the visible best ask/bid, with quantity bounded
by that visible resting order's quantity, own available cash including
floor-rounded fee, own available positions, lot size, and decision action cap.
No orders on a halted instrument or absent relevant quote. No short selling,
invented quotes, oracle fills, or cash from assumed same-window sells. If a
prior order unexpectedly remains reserved, first cancel the known own previous
order IDs rather than self-cross or assume available funds. A submitted action
is not treated as filled; the next actual account observation is authority.
Every response echoes the current revision, round and protocol.

## Paired matrix planning (operator only)

```bash
python -m marketworld.scenarios.baseline_matrix \
  --world-seeds 101 203 307 409 503 --policy-seed-root 9876 \
  --entrant-script examples/entrants/economic_baseline.py \
  --output private-baselines-plan.json
```

An explicit plan commits five scenario profiles (normal, speculation, supply
crisis, information noise, transition), seven strategies and five paired
world seeds: 175 separate trials. It records each trial's WorldConfig, pair ID,
strategy, independent policy seed, exact entrant artifact SHA-256, operator
trial policy/budgets and plan digest. The five sample seeds above are an
illustrative engineering plan, not a recommended public test set; choose
operator-private final holdout seeds, commit before results, use additional
independent seed blocks (up to 32 per plan) for robust evaluation.

No trial is dispatched by the planner. The output contains private exogenous
seeds and must stay operator-owned; never place it in entrant workspaces.
Only the entrant command (containing policy seed but no world seed) and public
requests may reach the agent. Within each pair the exogenous public projection
must match; background policy/settings and opening entitlement must match too.
Each strategy owns an independent exchange: endogenous books, trades, and
prices need not match and must never be reused as a fixed price path. Execute
and independently replay each result; keep failed/unscored/missing trials in
coverage, do not present a partial matrix as ranked complete evidence.
This planner is not a scheduler or complete leaderboard certification.

## First actual paired development acceptance

Seven independent external baseline processes completed all 180 formal windows
in a single shared exogenous normal scenario (5 firms, 5 finite background
accounts, seed 3, inventory-v1, depth 1, zstd-9). All seven sealed and independently
recovered, with identical public projection hash and a total of 2,258 accepted
external order actions and fills. Cash and mean reversion generated no orders;
mean reversion did not observe a qualifying positive signal in this small world.
Directional fixtures separately validate the strategy's positive trigger.

| Strategy | Actual submitted actions / fills | Terminal marked stock exposure | Immediate executable inventory fraction |
| --- | ---: | ---: | ---: |
| Cash | 0 / 0 | 0% | N/A |
| Buy and hold | 150 / 150 | 0.97% | 4.03% |
| Equal weight | 632 / 632 | 3.18% | 1.61% |
| Random | 649 / 649 | 0.24% | 8.01% |
| Momentum | 464 / 464 | 0.66% | 1.92% |
| Mean reversion | 0 / 0 | 0% | N/A |
| Fundamental | 363 / 363 | 1.85% | 2.44% |

Total wall time was approximately 87.3 seconds on the shared development
computer. The low achieved exposure relative to the 90% strategy allocation
hypothesis is a substantive benchmark limitation, not an order-generation
failure: finite thin books restrict both accumulation and liquidation.
Do not interpret this sample as strategy rankings or as evidence that the
market has adequate investment capacity. A later calibration should report
actual traded exposure, executable depth, bid/ask spread and liquidation
coverage separately; no artificial execution or relaxed accounting.

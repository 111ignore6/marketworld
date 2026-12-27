# Evaluation contract — equity metrics v1

## Scope

The first evaluator computes independent portfolio-performance dimensions from an ordered, marked-to-market equity curve. It does not rank a cohort, normalize scores, assess decision quality, or combine metrics into a single score.

The caller is responsible for supplying equity after marking all positions to the same instrument valuation policy and including cash, fees, and liabilities consistently. This module does not invent missing marks or infer prices.

## Input contract

Each observation contains:
- `tick`: non-negative integer logical simulation tick;
- `equity_minor`: non-negative integer total portfolio equity in currency minor units.

At least two observations are required. Ticks must be strictly increasing and equally spaced. Equal spacing is required because per-observation volatility and downside deviation are otherwise not comparable across intervals. The result records the interval length as `period_ticks`; the evaluator does not infer a mapping from logical ticks to real-world time.

Initial equity must be positive. A terminal zero-equity observation is valid and represents total loss; a later observation after zero equity is rejected because simple returns become undefined. Irregular observations must be resampled using a separately versioned schedule before evaluation.

## Metrics

| Metric | Formula | Direction | Notes |
|---|---|---|---|
| Total return | final equity / initial equity − 1 | Higher | Cumulative return over supplied window |
| Maximum drawdown | max((running peak − equity) / running peak) | Lower | Non-negative magnitude |
| Period volatility | Population standard deviation of adjacent simple returns | Lower | Equally spaced observations; not annualized |
| Downside deviation | sqrt(mean(min(return, 0)^2)) | Lower | All periods remain in denominator |
| Positive-period ratio | Positive-return intervals / all intervals | Higher | Strictly positive intervals |

All metrics are versioned under `marketworld-equity-v1`. The formulas and metric directions are explicit in `METRIC_DEFINITIONS`.

## Deliberate exclusions

- No Sharpe ratio: there is no agreed risk-free rate or observation-frequency/annualization policy yet.
- No cross-run normalization: cohort composition must not alter raw metric values.
- No single mandatory composite score: the benchmark decision is multi-dimensional, with a composite remaining optional.
- No decision-quality score: that requires an independently specified task/ground-truth rubric, not a proxy inferred from profit.
- No robustness score in this module: robustness requires a defined family of scenario variants and aggregation policy.

Before formal leaderboard publication, the benchmark must define a canonical mark-to-market schedule, treatment of open positions at close, and fee/liability valuation policy.


## Initial live portfolio valuation

The backend now exposes a read-only `ExperimentRun.value_portfolio(participant_id)`
returning the logical tick and an immutable portfolio valuation. The market lock
binds all account balances and marks to one revision; the run lock binds the
revision to a single logical tick. Valuation does not advance the clock, append a
timeline record, scan trade history, or read order-book quotes.

- Price unit `one-minor-unit-per-tick-v1`: consistent with existing settlement,
  one price tick equals one currency minor unit per inventory unit.
- Mark policy `last-trade-or-initial-v1`: latest executed trade, or the configured
  initial price before the first execution. No quote-based fallback.
- Equity = settled cash + sum of held quantity times mark. Reserved cash and
  reserved inventory remain owned; settlement already includes fees.
- Positive holdings without an available mark fail with `MissingMarkError`;
  zero positions need no mark.
- Each position includes mark source and last trade tick (null for an initial
  reference). A trading halt does not erase an existing mark.
- Output is canonical by instrument ID and uses integer arithmetic.
  It requires only the participant's positions, O(p log p) due to sorting,
  and no additional persistent bytes per trade or action.

This is an initial accounting mark, NOT a liquidation-price estimate or a
certified leaderboard valuation policy. Stale and thinly traded marks can be
manipulated; final scoring must address that through a versioned common
valuation policy and scenario design. Future work includes fixed-cadence
durable samples, equal observation windows, and end-of-run valuation rules.
The standalone evaluator accepts samples derived from this valuation; automatic
sampling and persistence are not implemented by this change.


## Deterministic fixed-cadence equity curves (initial-and-closed-tick-v1)

Enable sampling at experiment creation by setting `equity_sample_interval_ticks`.
The positive interval must divide the duration exactly. The configuration and
sampling-policy version are included in the hash-chained run creation record.
Legacy runs without the interval retain their previous behavior.

For duration D and interval h, the sample grid is 0, h, 2h, ..., D.
The tick-zero baseline uses the registered allocations before any tick-zero
event or participant action. Every later nonterminal sample is captured when
the logical clock first moves strictly beyond that sample tick. Consequently,
all events and actions actually processed at that tick are reflected, and
arriving at a tick does not prematurely close it. When the clock skips empty
ticks, the last settled state is carried forward. The terminal sample is
captured after all due events have executed and just before completion.
A partial event-limit advance never closes a tick with remaining due work.

Each sample stores the logical tick, equity in integer minor units, and market
revision in memory. The curve is a deterministic derived projection of the
existing durable configuration, registrations, events, and actions, not a
second authoritative database history. Restart reconstructs the same curve
during existing replay; no sample rows or duplicate portfolio snapshots are
written to SQLite. This design still incurs sampling computation and O(P*S)
resident memory for P participants and S sample ticks, limited to 1,000,000
participant-samples per run. It does not cap total memory across runs.

The initial accounting mark policy remains provisional and is not a fair
liquidation-price model. A missing initial mark for a nonzero holding prevents
the run from starting. The existing evaluator rejects a zero initial equity
and undefined returns after zero equity; these are not silently converted to
valid scores. A completed run is required for scoring. No cross-participant
ranking or composite score is produced.

Example (operator CLI, not the participant API):

    marketworld create-run --run-id demo --seed 42 --duration-ticks 60 \
      --instrument "ACME|Acme|100" --equity-sample-interval-ticks 10
    marketworld register-participant --run-id demo --participant-id buyer --cash-minor 1000
    marketworld start-run --run-id demo
    marketworld advance-run --run-id demo --until-tick 60
    marketworld evaluate-run --run-id demo --participant-id buyer --include-curve

Omit `--include-curve` for metrics only. Evaluation output is not a separate
signed evidence artifact. Audit requires the verified source timeline and the
same evaluator, sampling and mark-policy implementations. The existing
single-process ownership and persistence limitations continue to apply.

## Terminal executable-depth diagnostic (marketworld-terminal-bid-liquidation-v1)

This independent economic/liquidity slice evaluates the **actual terminal book**
of a completed, recovered market. It is a counterfactual, not a terminal trade,
not a simulated multi-day liquidation, and not a new ranking dimension yet.

For each participant independently, assume their own outstanding orders are
cancelled without fees, releasing reservations; exclude their own bids. For
each held instrument submit one hypothetical aggressive sell, rounded down to
the instrument's lot size. Consume only existing other-owner resting bids in
price-time order, not invented market-maker quotes. Halted instruments cannot
trade. A partial fill's seller fee uses actual integer ledger rounding
`floor(price_ticks * fill_quantity * fee_bps / 10000)` **for each fill**, and
bid sizes and bands obey the existing exchange constraints. Other sellers'
counterfactuals are independent: a single finite bid cannot simultaneously fund
every participant's liquidation.

The report contains actual held/executable/residual quantity per symbol,
gross proceeds, fees, net proceeds, mark source/tick (if any), remaining's
marked value (if known) and execution shortfall against the available mark on
the quantity that could be sold. It never assigns zero value to unexecuted
holdings. Partial liquidation cash is settled cash plus executable net
proceeds, **not total equity**. Full liquidation equity/return is null if any
residual remains. Initial marked equity uses tick-zero equity sample, and
return is null when the denominator is missing or nonpositive. Missing marks
make marked equity/coverage unavailable but do not erase observable depth.
For no marked inventory, the marked-value-weighted executable fraction is
undefined (null). Numeric ratios are descriptive, not thresholds or ranks.
Fee shortfall can be negative if an available bid exceeds the mark.

Existing equity-v1 risk metrics are unaffected; neither a missing liquidation
return nor missing equity curve is converted to zero. No across-case aggregation,
relative baseline score, or mandatory composite is defined here. A failed or
interrupted market does not produce a completed diagnostic. The terminal
quantity is assessed against visible book at the end, not the quote-provider's
previous decision window; many intentionally closed worlds may have no
external resting liquidity and therefore an undefined full liquidation return.

For a completed single-world control record, the authenticated endpoint
`GET /control/runs/{run_id}/terminal-liquidation` and the operator CLI
`marketworld-control --root ./data terminal-liquidation RUN_ID` recompute
the exposure from the independently recovered DB, not worker report JSON.
The response carries the same source config fingerprint, head sequence and
state fingerprint as the existing equity evaluation. It doesn't mutate any
database or submit orders. This adds no participant API or private manifest
disclosure. Independent batch aggregation still needs a separate paired seed
contract; no per-trial values are fabricated for failed/missing trials.

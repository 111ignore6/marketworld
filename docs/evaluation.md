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

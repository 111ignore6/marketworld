# Evaluation contract — equity metrics v1

## Scope

The first evaluator computes independent portfolio-performance dimensions from an ordered, marked-to-market equity curve. It does not rank a cohort, normalize scores, assess decision quality, or combine metrics into a single score.

The caller is responsible for supplying equity after marking all positions to the same instrument valuation policy and including cash, fees, and liabilities consistently. This module does not invent missing marks or infer prices.

## Input contract

Each observation contains:
- `tick`: non-negative logical simulation tick;
- `equity_minor`: non-negative total portfolio equity in integer currency minor units.

At least two observations are required. Ticks must be strictly increasing. Initial equity must be positive. A terminal zero-equity observation is valid and represents total loss; a later observation after zero equity is rejected because simple returns become undefined.

## Metrics

| Metric | Formula | Direction | Notes |
|---|---|---|---|
| Total return | final equity / initial equity − 1 | Higher | Cumulative return over supplied window |
| Maximum drawdown | max((running peak − equity) / running peak) | Lower | Non-negative magnitude |
| Period volatility | Population standard deviation of adjacent simple returns | Lower | Per observation, not annualized |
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

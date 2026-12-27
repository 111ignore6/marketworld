# MarketWorld — original product acceptance targets

This file restores the initial design and its subsequent Phase 4 / Phase 4.1
acceptance targets as separate, measurable gates. A passing storage benchmark
or a small product demo is not a substitute. No previous certification limit
is reduced here.

## Original V1 product defaults and Phase 4 minimum

| Area | Initial V1 design | Phase 4 minimum or subsequent refinement |
|---|---|---|
| Economic entities | 20 listed companies, 5 industries, composite and five industry indices | At least 12 companies, 50 background traders, real accounting and ordinary matching |
| Participant | 1,000,000 yuan initial capital, T+0, one-share lot, 5 bps fee | Same condition in each paired experimental world; no forced model/Harness architecture |
| Time | 120 historical trading days; 30 formal trading days in ~60 minutes; five-second intraday updates | 6 decision windows/day, 180 windows; fast-forward, ~360 s accelerated paced, and ~3600 s standard paced; 10/30/60 s budgeted decisions |
| Markets | Fundamental/expectation-driven actual order-book prices | 5 scenario families: normal, speculation, supply crisis, information noise, transition |
| Information | Company fundamentals, industry relationships, public reports/news at their actual availability time, hidden truth inaccessible | V3 history/query/visibility, delayed and conflicting information, no lookahead |
| Evaluation | Independent accounts with shared exogenous paired worlds; multiple metrics | 5 dimensions: economic return, risk, liquidity, cross-scenario robustness, operational reliability; optional composite only, never mandatory |
| Baselines | Transparent reference strategies | Cash, buy-and-hold, equal weight, random, momentum, mean reversion, fundamental; 5 families × 7 strategies × 5 paired seeds = 175; expand formal validation toward 20+ seeds/family |
| Resource | Ordinary local active workspace at most 1 GB; Windows portable, reproducible evidence | Measure durable one-million-action scale, process peak RSS, sampled disk-family peak, live/seal/replay throughput, latency, time, failure and recovery; do not weaken historical gates |
| UX | Professional financial research terminal | Run setup, agent onboarding, market view, live experiment control, results, multi-dimensional comparison, backup and audit |

## Additional stress profiles

These are engineering failure-discovery targets, not certified limits and not
changes to the original standard experiment:

| Profile | Companies | Funded background participants | Formal days | Windows |
|---|---:|---:|---:|---:|
| Phase 4 minimum | 12 | 50 | 30 | 180 |
| Standard | 20 | 100 | 30 | 180 |
| Pressure | 50 | 500 | 60 | 360 |
| Extreme | 100 | 1,000 | 60 | 360 |

Stress must report total durable actions (including cancellation/rejection), fills,
successful and failed trials, peak RSS, final files and peak sampled workspace,
p50/p95/p99 window time, CPU and durability commit time. Use the same seed,
durability, market rules and entrant policy when comparing engine changes.
An extreme profile's configuration does not prove a million actions have
occurred; count actual committed actions. Do not arbitrarily extend deadlines
for failed runs or discard failed trials. Distinguish engine throughput from
pacing, model inference, query, sealing and recovery. Apply fixed safety
budgets and retain evidence rather than allowing an unattended trial to
consume unlimited resources.

## Current reconstruction

The Windows V14 Lab product entry points, continuous control service, durable
matching, backup/restore, read-only score replay, and local package lifecycle
were verified separately. They are the foundation, not the benchmark itself.
The shipped initial reference worlds had two instruments and one quote provider.

The new causal economic-world module creates operator-side company fundamentals
and delayed public projections, and a deterministic background market registers
real finite accounts using the shared V14 Lab order book. Background agents'
orders are not price overrides. The first Phase 4 fast-forward trial exercised
12 firms, 50 background accounts and all 180 windows; it independently recovered
the market state. Its 120-day prehistory is a public **reference valuation**
series, not actual historical OHLC trades. Economic coupling still uses an
industry supply proxy, not a complete physical/intercompany ledger. The new
separate terminal liquidation diagnostic uses only executable existing bid
depth, preserves residual assets, and does not invent full liquidation returns.

Remaining acceptance gates include actual traded prehistory, full V3 query and
document interface, richer financial/event mechanisms, calibrated liquidity and
five regime behavior, wall-clock pacing and external deadline fairness, all
seven baselines and paired multi-seed comparison, complete five-dimensional
scores, real model entrants, extreme load and recovery, and a genuine operator
UI. An operational local backend is not a formal benchmark release.

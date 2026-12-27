# Continuous traded economic prehistory v1

The explicit `--history-mode continuous-v1` option runs the 120 negative
historical days and formal competition on **one authoritative V14 exchange**.
The existing modes remain available and distinct: `reference` has reference
marks only, and `traded-v1` builds an independently initialized predecessor
exchange then resets the formal exchange. Neither old mode is relabeled.

```bash
marketworld-economic-trial --output continuous-smoke --profile phase4 \
  --history-mode continuous-v1 --maker-policy inventory-v1 --range-codec zstd-9
```

## Time axis and continuity

The single manifest starts from the first public reference valuation at day
−120. It initializes the shared background roster and entrant's cash exactly
once. Historical days −120 through −1 map to durable logical ticks 1 through
120, one actual background policy session/day. Formal rounds 1 through 180
in a 30-day trial map to ticks 121 through 300; final close tick is 301.
The entrant is registered but cash-only during prehistory, receives no
decision requests, and cannot have preformal actions or fills. All prior
background cash, holdings, reservations, resting orders, and last actual
trade marks remain live. There is no second database, funding reset,
or day-zero oracle mark inserted at the transition.

One common absolute background window identity spans prehistory and formal
actions, so ordinary previous-window cancellation and deterministic RNG
identities continue at the first formal round. Public sentiment state continues
from previously released historical views, with the same enable/disable policy.
For paced trials the formal monotonic timer starts **after** the prehistory
has completed. Neither pacing nor the formal risk period includes the
historical sessions.

The public first formal request includes the actual 120 × N daily OHLCV rows
and their provenance, including `continuous_with_formal_exchange: true` and
`formal_tick_offset: 120`. Each formal request's `round` is its 1-based
competition round; `tick` and the exchange observation's `current_tick` are
absolute logical ticks. The entrant's private execution-feed cursor starts
after the historical boundary. Run-level market-snapshot open/high/low and
volume counters are lifetime statistics including historical activity, not
formal-only or fresh daily OHLC.

## Auditable traded bars and scores

Historical daily bars use the first, highest, lowest and last **actual
committed trade price** for each instrument/tick, share volume, and trade
count. No-trade days have four null prices, volume 0 and trade count 0.
Reference marks are never fabricated into trades. A committed live-history
scan validates the hash chain and rechecks historical action/fill totals
before releasing these bars to the entrant.

A final independent read-only audit separately replays the exact historical
prefix from the committed genesis and actual background actions/receipts
using engine command semantics. It must reproduce the recorded boundary
state fingerprint, sequence/head hash, action counts and all daily bars.
A full-world independent recovery also verifies the final score and retained
public bar file digest. Any mismatch, preformal entrant action, missing
history day, or unexpected history lifecycle event fails the trial rather
than publishing a score.

For continuous mode the equity curve used by the evaluator is **only closed
samples with tick ≥ 120**, including opening boundary sample 120 and final
close 301. A 30-day/180-window trial therefore retains the original 182
formal equity samples and 181 periods, not 302 total samples. The opening
cash-only entitlement must equal the liquidation calculation's initial
equity. Earlier history samples remain in the durable evidence but do not
dilute return, drawdown, volatility, downside deviation or other formal metrics.

The report separates historical background submit/cancel/accepted/rejected/
fills counts under `traded_prehistory.background_counts`; top-level
background and entrant counts refer only to the formal period. The storage
profile's durable-action denominator includes **both periods**, because they
share the same database. The historic boundary hash is a within-run evidence
anchor (random registration credentials can change it across trials), not a
cross-seed strategy score. The public bars are not a standalone full price
history usable as an oracle.

## Validation scope

One actual Linux 5-firm/10-background trial completed 120 one-session
historical days and 180 formal windows, with 3211 historical actions, 195
historical trades, 600 public bar rows (405 without trades), 4808 formal
background actions and 3 accepted entrant actions. Independent historical
prefix and full recovery verified the boundary and final fingerprints;
182 formal samples began at tick 120 and ended at 301. The reported
storage denominator was 8022 actions in one compact database.

Tests separately exercise maker-only no-trade bars; unchanged background
accounts/quotes/resting orders across the first formal tick; actual next-window
cancellation of historical orders; rejection of an unfilled preformal entrant
order; tampered boundary state and public bar evidence; formal-only scoring.

This is a synthetic single-session-per-historical-day model, not real daily
market data or an already certified 120-day×6 historical market. One small
Linux seed is not Windows acceptance, broad scenario robustness, calibrated
historical liquidity, or completed formal benchmark matrix. The existing
root resource and pacing limits still apply.

# Endogenous public-value market research (source-only, opt-in)

This isolated research edition addresses the known common anchor mechanism,
not a benchmark ranking or a drop-in production release. Source base:
`f807da5a6dd4ced4bc87ba3072a43de9f44025eb`. The archived engineering diagnostic
at `0f7306d80d4d1511bc9d1842ba9947dc747341ba` tested only one known seed. It
reported about 93.05% attenuation of the D10–12 target paid VWAP effect when
masking the dominant maker-center term; on recovery only 2/4 target symbols
had sufficient paid coverage (121/288 traded windows, 288/288 two-sided
quote windows). A nontraded quote does not establish an executable price.

## Fixed source intervention

- Explicit profile `endogenous-public-value-v1` in the bound private policy
  core; default profile and public API unchanged. New actors accept no
  normative reference map. Public reference marks, equal-weight reference
  indices, economic ledger, physical shock and news chronology remain
  observable as before. No shadow H0 reference, private ledger, future report
  queue, or forced shock sign is admitted to actors.
- Consume the exact 120 history rows and 720 formal public rows in order
  (D+2 publications on window 0). Retain at most 20 actual accounting reports
  per symbol. Refuse duplicated, revised, future, late, or sequenced-out rows.
  Initial missing report uses explicit historical public genesis only; report
  digest binds static publicly listed shares and released accounting fields,
  excluding analyst mark. Replay-only cache can independently reconstruct
  public reports, not trade. Live cache cannot advance before current market
  cut is consumed.
- Value reservation uses public latest book equity plus actor-keyed 60/90/120
  days of trailing 5/10/20 published daily income average, divided by shares.
  Horizons bracket the legacy economic mark's 90-day/20-report formula rather
  than fitting the known ablation's outcome. Integer price bounds and
  fee-aware 10–30 bp individual margin determine buy maximum and sell minimum.
  An ordinary trade is optional; favorable real opposing quotes can be
  crossed, otherwise a passive price within personal reservation is allowed
  toward an individual 75–125% initial position target. Formal passive size
  is capped to the target gap; executable size still is limited by the existing
  finite role risk budget, exact cash reserve and holdings.
- Maker receives one observation per symbol immediately before the prior
  background refresh cancellation; actual opposing book is re-read for
  passivity. Anchor combines genuine recent last print and observed two-sided
  midpoint; otherwise observed midpoint, stale genuine print, or explicit
  public genesis. A genesis synthetic last value without trade tick is never
  treated as a print. Half-spread uses integer EWMA (3:1 old:new), floor 10 bp
  (old scale), cap 100 bp, 4/24 logical-tick freshness and bounded 1.5/2 stale
  widening. No analyst price, fitted shock direction or mandatory fill.
  Existing inventory skew, finite buy/sell capacities and passive constraints
  apply. Historical ticks are daily; formal ticks are the five-second grid
  (four ticks = one participant decision interval).
- Momentum uses prior actual traded close (historical explicit genesis),
  reported sentiment remains a dimensionless behavioral input, noise offsets
  about observed tape/book and liquidity orders have random side with bounded
  willingness, not target signs. Nonmaker sizing uses own value or observed
  price scale; exact account-carry fee reserve and fresh per-submit guard
  remain. All actions still go through actual exchange and durable ledger.
- Exactly 20 firms/100 backgrounds supported by this opt-in allocation, not
  arbitrary dimensions. If a symbol would lack a value actor, reassign its
  duplicate maker after original notional genesis allocation, preserving every
  account's exact cash/share assets. Converted actor's history lots return
  to the original seeded (non-depth-amplified) lots. 32 maker, 20 value, 16
  each momentum/noise/liquidity; maker and value presence per symbol, all
  five roles across market. Some converted value actors inherit substantially
  more starting shares than ordinary value actors; formal executable risk
  budget reflects this cap. A joint actor-policy/role-allocation intervention,
  not pure attribution to eliminating the common price anchor. It establishes
  one explicit report-based actor per symbol and cross-participant valuation
  diversity, **not** a plurality of independent value estimators per symbol.
- Bounded report cache O(20 firms × 20 reports); one pre-cancel book snapshot
  per symbol/window and bounded aggregate role counts + SHA chains of exact
  report rows, market observations, intent inputs/candidates and actual
  submissions. Existing independent public-projection replay can check report
  digest, not complete actor intent/sizing reconstruction. The latter remains
  a future blocking gate; published evidence explicitly marks it false.

## Pure source checks (not a simulation)

Tests use crafted immutable public views, book and account snapshots, and a
fixed unit-test literal; no real market seed is derived/selected and no
database/accounting market is executed. They challenge the reference poison
twin, unreleased report isolation and positive disclosure control, report
chronology, missing/genesis/observed anchor semantics, actor coverage with
unchanged genesis assets, passivity/finite balances, deterministic heterogeneous
preferences, and legacy pinned actor trace/old exact core policy bytes. They
are not Windows-native paid-market acceptance. A future independent actor
reducer must replay the actual raw ledger/cut order, actual pre-cancel snapshots,
own accounts and RNG inputs, candidate/final size and fresh skips, actual
orders/fills/fee carry from genesis to terminal.

## Prospective scientific gate, no seed selection in this commit

Prepare a separately versioned public four-slot H/H0 runner and independent
reader; require exact source/parameter/typed protocol/reducer/metric commitment
before deriving public seeds according to a frozen slot rule. No seed here.
For each of four ordered fresh slots run both actual H and true no-shock H0,
same standard configuration/hold entrant/full history+720 windows, identical
seed and fixed profile, not a zero-valued fake physical shock or known B0 rerun.
Retain all eight outcomes, failures, null/opposite effects and coverage.
Only technical integrity defects that invalidate later arms can stop the
ordered series; no replacement seeds or retuning from observed science.

Predeclare actual pre-information causal prefix equality, public report
chronology and private-fact/access separation; compare independent realized
fundamental book and income differences, actual per-symbol disclosed valuation
changes, then paid VWAP difference-in-difference in after-public D10–12,
effect/persistence and recovery D18–20. Report actual traded-symbol/day and
4-window-block coverage, price/volume/turnover, fees, maker/taker roles/side
and paid quantities, per-symbol spread/top executable depth vs no-trade
windows and stale age; include per-role capital and sizing/cap/skip totals.
Operational paid support floor: every target symbol traded on each relevant
day and at least 75% of 4-window blocks had actual trade per target symbol,
both after-public and recovery. Report exact unsupported cells and null
basket; no imputation from quote, last reference, or dropping red runs.
An exploratory material threshold of >10 bps magnitude (two 5bp fee legs)
and concordance with independently computed harm in at least 3 of 4
technically valid, binding and supported pairs is evidence for a research
hypothesis, never a constraint on actor orders nor guarantee of result.
No significance/generalization claim from four public pairs. Any direct
comparison of improvement vs legacy needs separately precommitted matched
legacy arms on these same fresh seeds, not the earlier known-seed diagnostic.

Only after complete independent raw replay and technical/scientific findings
review may we consider additional competitive agent experience; no default
promotion, leaderboard ranking, model evaluation, or production change.

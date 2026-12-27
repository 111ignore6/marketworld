# Experimental five-second intraday market tape

The previous standard mode is unchanged: 180 decision windows scheduled every
20 seconds. **paced-intraday** adds a separate, opt-in 30-day cadence with 720
real market windows every five seconds and 180 entrant decision opportunities
every fourth window (20 seconds). Each of the 720 windows advances the same
exchange, executes actual funded background orders, and captures the market
after background matching and before any entrant action. The intervening three
windows do not call the entrant or invent trades. The market tape is available
through the authenticated read-only public information service, even between
decisions; its records contain actual bid/ask, last trade and volume, not private
account data, order IDs, future facts or reference valuations presented as trades.
Quotes use the run-lifetime counters, including continuous history when enabled.

Original 120 chronological predecessor sessions remain daily. Intraday news
released at the old logical six-window position appears at the equivalent
24-window position; T+2 disclosures remain on the first market window of the
release day, and news sentiment retains the six-window decay clock. Hidden daily
accounting truth is identical for the same seed and scenario. However, four times
as many background trading windows change the endogenous liquidity and price
path, hence this is a distinct comparison mode, not a drop-in equivalent score.

```bash
marketworld-economic-trial --output intraday --profile standard \
  --history-mode continuous-v1 --maker-policy inventory-v1 --liquidity-profile notional-v1 \
  --public-info-http --public-statements-http --timing-mode paced-intraday \
  --decision-timeout 2 --max-wall-seconds 4500
```

Only phase4 and standard 30-day profiles are admitted initially. Public
information delivery is required. The decision budget must be strictly below
five seconds; default 2 seconds. This is not the original ten-second budget.
The existing fixed deadlines and resource guards are not weakened. No windows
are shifted, skipped or falsely counted after a timeout. No final score exists
for a failed experiment. Scope does not include a UI, SSE streaming, arbitrary
asynchronous entrant submissions, or profiling-dependent background cadence.

The append-only public catalog supports `kind=market-quote` with current or
pinned `through` and `after` cursors; publication is atomic with the matching
information release. The complete public-market-tape.jsonl artifact contains
720 canonical cohorts. A distinct full replay independently reconstructs each
cohort from the durable exchange timeline before the first entrant action (or
before the next advance if there was no action), rejects any background action
after the quote boundary, and detects a tampered tape even with a recomputed
digest. Completed reports distinguish market and decision window counts.

## Evidence boundaries

A Linux regression with an injected monotonic clock completed all 720 actual
market windows and 180 externally executed decisions, HTTP queries, real trades,
continuous predecessor history, and independent recovery; tampered tape was
rejected. This is not a real 3600-second acceptance. The separate original-scale
native Windows workflow executes the entire fixed real-time schedule, checks
all 720 cohorts and actual fills, and publishes only aggregated safe evidence.
The native result must complete before attributing five-second wall scheduling
or throughput to Windows. The 175-arm baseline matrix remains on the original
six-window policy; do not silently mix cadence versions.

## Operator live market read (frontend integration seam)

For a typed intraday control run, GET
`/control/runs/{run_id}/economic-market?after_window=0` uses normal operator
authentication. Poll it with the last observed market window in
`after_window`; unchanged windows return a null snapshot, while new windows
return one complete public instrument cohort, current run state, logical
tick/revision and cadence. The active read is diagnostic: no private account,
agent command, session credential or hidden world state is included. It reads
a bounded tail of the appended tape (not a live SQLite scan); an incomplete
last line is ignored until the next poll. A completed run must open the
hash-verified retained artifact and end at market window 720. A separate
economic-evaluation remains the independent score verification endpoint.

A real Linux operator launch of the continuous 12/50 mode produced three
separately observed market windows 1/2/3, ticks 121/122/123, revisions
12587/12691/12794, twelve actual quotes each; the first-to-third observation
elapsed more than nine real seconds. The operator cancelled the worker after
these live observations; registry retained cancelled and there was no
completed score report. The test also exposed and fixes a transient workspace
sampler race: a temporary SQLite child directory can disappear between
enumeration and scanning. Only a missing queued child is ignored; a missing
workspace root or other I/O error still fails. The local isolated installed
wheel regression passed all four live/authorization/artifact/resource tests.
This is not a completed full intraday real-time contest or native Windows test.

## Combined network accounting and operator contract

The explicit `economic-network-accounting-v2` model can also use
`paced-intraday` on the same phase4/standard 30-day profiles. Its actual daily
physical/money settlement is identical to the six-window v2 world for the
same seed. Its private ledger commitment differs because the cadence is
committed in configuration. News releases map six logical windows to
24 at the corresponding position; T+2 v2 statements are published only
on the first market window of each release day. All extra intervening
market windows publish actual quotes without invented accounting disclosures.

The integrated small real-exchange regression uses 5 companies, 5 background
makers, 720 actual matching windows, 180 independent HTTP entrant decisions,
a real authenticated public-information service and 740 v2 financial
statement releases. Its scheduler uses an injected monotonic clock for the
full schedule, **not** a real one-hour wall acceptance. The HTTP bridge
negotiates terminal acknowledgement and reports exactly 180 acknowledged
decision rounds, not 720 market ticks. Formal-only equity has 722 observations
at ticks 120..841 with continuous history, versus 182 in the original
six-window mode. The typed evaluator verifies the exact network ledger,
released statement projection, full market tape against actual exchange
replay and formal score. A modified quote fails semantic replay even if its
declared digest is recomputed.

Intraday decisions expose `market_window`, a five-second market window
period, decision stride four and 20-second decision period in timing metadata.
The sample HTTP entrant can opt in to independent intervening quote
verification with `--check-intraday`; ordinary six-window entry is unchanged.
Completed typed evaluations additionally expose market and decision counts
and the independently checked tape SHA256. These fields are omitted for the
original mode. The operator's live endpoint is typed and bounded; for a
completed run the returned tape bytes must match the worker's committed
report digest and the final cohort. A live snapshot is not a substitute for
full independent semantic evaluation.

No automatic switch of model or cadence takes place. Existing v1-v3
baseline plans still require six market windows per day; neither intraday
nor network-v2 is silently admitted to the historical matrix.

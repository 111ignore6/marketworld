# Bounded economic baseline execution v1

The operator-only baseline planner creates a committed five-scenario × seven
strategy × paired-seed catalog, but never launches experiments by itself. The
separate dispatcher requires the exact independently pinned plan SHA-256, an
explicit pair selection, explicit strategy selection, and a maximum count of
selected trials (at most 14 per dispatch). It rejects selections larger than
the bound rather than truncating them. It creates a fresh output root and
never overwrites a prior dispatch.

Example: one paired smoke comparison, not a full 175-trial benchmark.

```bash
python -m marketworld.scenarios.economic_matrix_dispatch \
  --plan private-baselines-plan.json --expected-plan-sha256 COMMITTED_SHA256 \
  dispatch --root run-smoke-a \
  --pair-id normal-pair-01 --strategy cash --strategy equal-weight --max-trials 2
```

Each selected arm owns its own real exchange database and an external trusted
local standard-library baseline process in a separate temporary directory. The
dispatcher verifies the exact entrant artifact digest and freezes a copy in the
dispatch root. It then copies those same bytes to the agent directory so the
command contains no operator workspace path or private exogenous seed. This is
not an OS sandbox. Independently pinned plan integrity and trusted local runner
execution are not proof against a malicious operator forging both its plan and
execution evidence.

The v1/v2 dispatcher uses **reference-only prehistory**; all
arms must use the same history basis. The optional separately initialized
predecessor exchange is a different diagnostic and is not mixed into any
matrix version. A v1 plan always retains the legacy active-share supply. To commit an
explicitly different finite-stock allocation, use planner arguments
`--maker-policy inventory-v1 --liquidity-profile notional-v1`; this creates a
v2 plan with the new profile in its digest and requires depth multiplier one.
Never reinterpret a v1 commitment under that profile. An explicitly requested
`--history-mode continuous-v1` creates a v3 commitment binding continuous
historical matching, the exact liquidity profile and formal scoring offset.
Replay verifies actual retained prehistory and the formal score separately.
Wall, RSS and workspace limits are the plan's explicit observed
resource budgets, not hard OS quotas. The bounded dispatcher runs sequentially;
no external agent is waited on inside a durable storage transaction.

A completed runner already independently recovers the world before publishing
its trial report. The aggregator independently reopens the retained completed
database again, verifies actual committed public projection, private genesis
configuration, durable action counts and reported metrics/liquidation against
replay, and checks source database and report digests before/after. No score is
derived from a failed, interrupted, missing, unscored or conflicting receipt.

## Accumulate independent dispatches

Run each explicitly selected set of arms in a **new** root with the same
commitment. Afterwards aggregate multiple roots:

```bash
python -m marketworld.scenarios.economic_matrix_dispatch \
  --plan private-baselines-plan.json --expected-plan-sha256 COMMITTED_SHA256 \
  aggregate --root run-smoke-a --root run-smoke-b --output combined-public.json
```

Overlapping trial IDs across roots are rejected instead of selectively choosing
a better result. The archive's frozen entrant bytes must still match the
committed artifact hash; post-hoc aggregation does not need the original source
script to remain installed. Keep the private plan and all dispatch roots
operator-owned. The only public artifact is the aggregate JSON, not the private
plan, full database, raw per-trial report, or entrant temporary directory.

The aggregate counts every planned arm, reporting scored, unscored, failed,
missing and invalid evidence separately, plus counts restricted to explicitly
claimed trials. Exit 1 signals any claimed arm not independently scored; the
missing denominator for intentionally unselected arms does not cause false
failure. No leaderboard or composite rank is produced.

## Paired comparisons

Each raw signed delta is strategy minus Cash or Buy-and-Hold for a matching
scenario/seed pair only when both independent arms score and their exogenous
public projection matches the committed world. Risk metrics such as drawdown
are lower-is-better, so a negative delta is an improvement for those metrics;
a positive return delta is higher return. No direction-changing composite is
made. Counterfactual full-liquidation return and executable fraction can be
undefined, in which case that metric's delta remains null rather than zero.
Across seeds we report defined/missing counts, mean, median, sample SD, min,
and max only with at least two defined matched pairs. Incomplete coverage is
explicit; one matched pair gives a raw delta but no cross-seed summary. None of
this constitutes a complete matrix certification until all planned trials
have independently scored.

The matrix additionally publishes five independent dimensions (never a weighted
composite): absolute economic returns (marked and fully executable when defined),
risk metrics, executable inventory coverage, operational reliability, and
cross-scenario return robustness relative to Cash or Buy-and-Hold. Each metric
retains its defined and missing counts; no score is assigned to failed or
unselected arms. Cross-scenario robustness reports the mean and weakest of the
five scenario-specific median paired return deltas, and the fraction of scenarios
with positive median deltas, only when every committed seed pair in every
scenario is defined. Otherwise these global quantities are null. Operational
reliability separates the success fraction of claimed trials from coverage of
the entire planned matrix. It does not establish real deadline fairness in
fast-forward mode.

Recovered-source real smoke acceptance: two 5-company/5-background trials,
cash and equal-weight, one normal scenario seed, each completed 180 windows.
Equal-weight submitted 589 accepted actions, cash none; aggregation independently
re-opened both databases and verified per-window public evidence hashes. Of
35 planned arms, 2 scored and 33 were unselected/missing; no failure or invalid
evidence was found among the two claimed arms. The relative marked return
was +0.00014888; undefined liquidity contrasts remained null. This is not a
complete paired matrix or a cross-seed inference.

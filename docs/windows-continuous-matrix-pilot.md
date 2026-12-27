# Windows continuous-v3 engineering matrix pilot

The dedicated workflow starts only on pushes to
`experiment/windows-continuous-matrix-pilot`. It builds the exact Windows
portable package and runs the operator pilot script using the packaged,
isolated Python interpreter with system-only PATH. It does not change main,
dispatch from normal product branches, rerun the historic million matrices or
launch the 175-trial original target.

The engineering pilot is 5 scenarios × 7 named baselines × **one engineering
seed per scenario**, 5 companies, 10 background traders, 120 actual one-session
historical days on the same exchange, then 180 formal fast-forward windows.
Before pinning a private version-3 plan digest, it commits inventory-v1 maker,
notional-v1 liquidity, continuous-v1 history, group size 16, zstd-9, compacted
terminal storage, 10-second external decision cap, 180-second observed wall
budget per arm and 1 GiB observed RSS/workspace budgets. The engineering seed is
not a hidden final holdout seed and no cross-seed robustness is inferred.

Three nonoverlapping dispatch groups use the explicit per-invocation bound:

* normal + speculation: 14 arms, 20-minute subprocess deadline.
* supply crisis + information noise: 14 arms, 20-minute subprocess deadline.
* transition: 7 arms, 10-minute subprocess deadline.

A failed or unscored arm does not suppress later arms/groups: dispatcher code
1 remains visible and orchestration continues. Hard group timeout terminates
the Windows process tree with a separately bounded cleanup; if cleanup cannot
be verified, no further worker is launched. There is no hidden retry or
choosing the best repetition. The final aggregate independently reopens and
replays every admitted completed arm from available nonoverlapping groups,
with a 15-minute aggregate subprocess bound. The workflow has an explicit
90-minute job bound. Incomplete/failure/invalid/missing counts remain in
the denominator. If combined replay itself cannot finish, no combined
scores are asserted; separately available group replay coverage is reported
with an explicit incomplete status.

Only two public JSON artifacts may be uploaded: aggregate and summary. They
contain the five independently reported dimensions, nullable metrics,
matched comparison coverage, plan and package digests, claimed and full
planned status counts, and group/aggregate process outcomes. The private
plan, exogenous/policy seeds, command arguments, agent working directories,
raw exchange databases, raw trial reports and raw worker logs are not
uploaded. The public aggregate is validated and reserialized before release.

Dry-run (local):

```bash
python tools/windows_continuous_matrix_pilot.py --dry-run \
  --entrant-script examples/entrants/economic_baseline.py --output pilot-dry-run
```

A dry-run commits/validates the exact private plan and group sizes, then writes
a public aggregate with 35 missing and zero scored trials; no experiment
process is launched. The ordinary regression uses mocked group failure and
timeout paths, not 35 real worlds. A successful Windows pilot is still only
single-seed small-world engineering evidence, not large-market performance,
multi-seed statistical certification or real-market investment validation.

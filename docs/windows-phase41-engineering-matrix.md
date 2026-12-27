# Windows Phase4.1 paired engineering matrix

This opt-in experiment is the original 5 scenarios × 7 baselines × 5 paired
engineering seeds at 20 firms and 100 background actors, not a held-out model
competition, composite score, or general investment claim. Every arm has a
separate exchange: 120 continuous daily historical windows, then 180 formal
decision windows. Formal scoring excludes prehistory.

The dedicated workflow runs only on
`experiment/windows-phase41-engineering-matrix`. It builds one exact portable
ZIP and downloads that same immutable run artifact on all five Windows scenario
jobs and the final combine job. Each scenario job independently commits the
entire v3 plan, then runs only its 35 arms in groups of 14, 14, and 7, using
group size 64, inventory-v1 / notional-v1, zstd-9, continuous-v1, one
session per historical day, terminal compaction, 10s entrant decision budget,
180s observed wall budget per arm, and 1GiB sampled RSS/workspace caps.
Group process ceilings are 2700, 2700 and 1400 seconds, then a 1200s
independent aggregate ceiling; scenario job timeout is 150 minutes. The
parallelism cap is five, no adaptive timeouts/retries; missing/failed/unscored
or invalid evidence is never treated as zero return. Failed groups do not
prevent subsequent groups unless tree cleanup cannot be verified.

The private v3 plan digest binds machine-local absolute runtime and script paths.
For cross-runner identity, the portable commitment normalizes only those two
verified command positions, while committing all remaining rows, including
private world and policy RNG inputs, the v3 settings, the exact source commit,
the package hash, and baseline artifact SHA256. The final runner builds its own
complete private plan from the same fixed engineering inputs and package,
recomputes that portable commitment, and validates each shard's public
aggregate hash and local plan identity. This is not a signature or remote
replay attestation; it relies on the pinned workflow and GitHub artifact
transport. The final job never receives raw databases and cannot replay them.
Each originating job independently reopens and verifies its admitted raw
database receipts before producing a shard projection. Only the exact public
shard JSON is uploaded; no private plan, raw DB, command, seed, token, or report.

The final join accepts only disjoint scenario inventories, reconstructs all 175
statuses, checks the matched-pair deltas and recalculates their cross-seed
summaries, checks the metric schema/coverage, and recomputes reliability and
cross-scenario robustness. Scenario absolute metric summaries are forwarded
from the verified local shard, not recalculated from inaccessible private raw
evidence. Missing/overlapping/invalid shards leave the report incomplete, and
cross-scenario robustness is undefined unless all its paired observations
exist. The final job exits nonzero unless all 175 arms are independently
scored with all group launches and final local replays clean. The final
aggregate still emits coverage on partial results. No ranking or formal
holdout certification is implied even if all engineering arms pass.

Dry-run (no trades or subprocess dispatch):

```
python tools/windows_phase41_matrix.py dry-run --source-commit <40-character-commit> --entrant-script examples/entrants/economic_baseline.py --output new-dry-run-dir
```

The dry-run uses a placeholder package digest and must not be admitted as
actual shard evidence. Native workflow proof is required for Windows
acceptance; the dry-run and synthetic merger tests only validate orchestration.

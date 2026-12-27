# Native equity-history checkpoint engineering screen

Opt-in only. The default economic trial checkpoint codec is unchanged.
`marketworld.scenarios.economic_trial --experimental-equity-checkpoints` opts
into the versioned history layout for reference or continuous single-exchange
runs. A failed checkpoint is never silently deferred or counted as a score
under the new layout; legacy behavior remains unchanged. This is a lab
selection only, not admitted by the standard operator UI or matrix plan.

The explicit experiment branch `experiment/windows-equity-history-checkpoint`
runs the same original-scale fixture as the native grouped-write screen:
100 firms, 1,000 background traders plus one cash entrant, supply_crisis,
60-day world, seed 42, legacy depth multiplier four, inventory-v1, group64,
zstd-9 ranges. It executes the first 60 real matching windows on separate
fresh V14 DBs (same private deterministic diagnostic credentials and policy).
The fixture remains a live prefix; no fake terminal jump, no scored
participant, no pacing or full-trial certification. Both arms take the
ordinary checkpoint cadence and one additional explicit final-prefix
snapshot, and reject any skipped or deferred due checkpoint.

Each arm has a fixed 300s matching/setup guard equivalent to the grouped
screen, and a separate 300s offline evidence guard. The child process hard
timeout is 620s; 1 GiB sampled RSS/workspace budgets are enforced, including
interval sampling. The arms run sequentially on the same host, both attempted
even if the first fails. An incomplete run keeps partial window, checkpoint,
resource and stage data, is not compared as a complete pair, and exits nonzero.
No retries, adaptive deadline changes or competing same-host arms.

Independent read-only hot and sealed evidence oracles verify each raw chain,
the full semantic state (all equity samples), actual accepted actions/fills,
the canonical ordered business-event and action bodies, and retained snapshot
hashes. The candidate's checkpoint markers intentionally change state and event
hashes, so cross-layout parity compares canonical event bodies except checkpoint
markers and raw chain fields. It requires equal checkpoint boundaries, actual
domain-event digests, action/fill counts, and entire state fingerprints.
Neither DB's bytes may change during its own read-only verification. Both
arms also perform full genesis replay by deleting only disposable snapshot
blobs from a **private copy**, verifying all marker deltas against real replay.

Public output contains only aggregate summary: count/byte evidence, matching,
checkpoint, seal/recovery times, CPU, interval-sampled resources, SQLite
transaction/commit stages and early/late window medians. Private DBs,
credentials, commands and raw event bodies remain in deleted temporary
directories. Windows workflow also runs corruption, atomic interruption,
retention and small actual continuous-economic parity tests.

A six-window local smoke checks orchestration but cannot establish native
Windows performance. The explicitly selected extended command is prepared
for a later screen after reviewing 60-window results; never run it by default:

```
python tools/windows_equity_history_pair.py --local-smoke --output new-smoke
python tools/windows_equity_history_pair.py --source-commit <sha> --windows 60 --output new-native
python tools/windows_equity_history_pair.py --source-commit <sha> --windows 360 --output new-extended
```

The extended 360-window path has a separately fixed 900s matching stage and
900s proof stage (1820s hard subprocess timeout per arm). It requires a
separately authorized appropriately bounded CI job, not the 60-window
workflow timeout. Passing this live-prefix diagnostic is still not formal
continuous-world benchmark certification.

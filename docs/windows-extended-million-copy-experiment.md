# Fixed 600-window immutable-source compact candidate experiment

The preceding native fused 600-window experiment passed the exact million-action
bar within the original 900-second trial (750.65s), but sampled peak workspace
741.09MiB and rollback sidecars 360.53MiB exceeded the separate research target
512MiB. Native terminal-copy-seal 52123296672 then completed the independent
same-input 120-window pair: 204755 actions/39750 fills, exact source74,452,992 B,
both compact databases12,603,392 B. Per-arm source+output+sidecar peak
142,816,096→87,056,384 B (-39.0%), rollback sidecar69,865,840→34,304 B,
wall52.815→44.349s; separate source retained. This motivates, but does not
certify, a third distinct million-scale experiment.

## Unchanged admission

Only branch experiment/economic-extended-million-copy-windows launches this
explicit 100-company/1000-background, seed42 supply_crisis, 120-day reference
prehistory, 100-day/600-window original extended horizon. Same actual external
execution probe, inventory-v1 depth4/legacy liquidity, public sentiment,
zstd-9/equity-history checkpoints, group256, FULL/DELETE, verified count
fusion and complete independent score. Same 900s trial, 960s outer, 1GiB
sampled RSS and workspace hard caps; no retries, no fake or extrapolated actions,
no relaxation of the existing million gate. The original fused-million tool,
tests and workflow are unchanged. Separate copy tool and opt-in internal flag.

## Immutable authority and independent final admission

Once all 600 actual windows, terminal tick and checkpoint are committed,
the original market.sqlite3 remains **authoritative, immutable, retained**.
Build a fresh compact candidate in private staging using existing bounded
typed source-roundtrip encoding and locator construction; same FULL/DELETE
durability, no original row deletion, file replacement or in-place compaction.
Source independent semantic replay, exact preserved metadata and old blocks,
source raw SHA check before/after. Candidate must reopen and independently
recover complete hash/catalog/locator, checkpoint/journal/balances and state,
then execute the *same* independent economic genesis/count/score audit as the
ordinary fused path on that one verified read-only snapshot. Caller prepares
count fusion before recovery; callback cannot replace core verification and
must compare live score, liquidation and all actual action/fill counts before
publication. This avoids a duplicate full candidate restore. Only after all
checks publish new market-sealed-candidate.sqlite3 without overwrite. Failure
or hard process kill never admits a partial candidate or changes original
authority; a published independently verified candidate may remain even if
later overall budget/summary admission fails. Never infer actions from event head;
the full recovered count is reconciled with committed actual hot SQL rows and
live receipts, >=1,000,000 actual submit/cancel actions required. Fills not counted
as extra actions.

The report explicitly sets terminal_compaction=null, because it never performs
in-place compaction. Separate compact-copy proof, original bytes, candidate
bytes, source SHA, total retained world workspace before report and actual
retained workspace after worker exit (including both files/report/sidecars).
Ordinary database_bytes and storage_profile.retained_database_bytes refer to
**candidate**, not the entire retained workspace. The original is deliberately
retained; a lower peak does not imply lower total final retained bytes.

Parent samples worker RSS, recursive world workspace and SQLite sidecars every
250ms even during blocking source/candidate recovery, retaining sampled peaks
on failure. Existing inner stage profiler also samples 200ms and remains the
unchanged budget/measurement source; reported observed peak is max of both
samplers and actual final retained files. Logical file lengths count both
source and temporary/candidate files, conservative if a transient hard-link
publication overlaps its staging file. Original 1GiB hard cap remains distinct
from new 512MiB research target; a complete million trial can pass the original
gates while missing the research target. No local-smoke target claim. Phase
progress persisted atomically every 30 completed market windows and explicit
source replay, construction, candidate replay and publication boundaries;
every 64 newly encoded private blocks record *uncommitted private staging*
progress, never independent count/score proof. Public evidence and progress only;
no raw DB, logs or agent tokens uploaded.

Local --local-smoke performs genuine phase4 12/50/180 external-agent trial,
cannot set million-actions-verified. Windows actual 600 run required to
quantify timing and peak. Native paired 120 success is only supporting evidence.

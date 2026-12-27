# Extended 600-window native Windows million-action engineering experiment

The completed original 100-company/1,000-background, 360-window native
stress run retained 637,253 actual durable submit/cancel actions. This separate
experiment tests a **predeclared longer economic horizon**, not a changed
standard or extreme benchmark gate, and never extrapolates that result.

## Immutable workload

- 100 listed companies, 1,000 finite background accounts, original execution
  probe as a separately spawned JSONL participant.
- supply_crisis, seed 42, legacy liquidity, inventory-v1, depth 4, original
  public sentiment; 120-day reference prehistory.
- 100 trading days × six windows = 600 actual decisions, compared to the
  original extreme's 60 days × six = 360. Additional days advance the same
  causal model and RNG streams, with no synthetic action multiplier, extra
  repeated shock, asset reset or injected fills.
- Same 256-action bounded FULL/DELETE grouped transactions and opt-in equity
  history layout as the verified original combined experiment; zstd-9, terminal
  compaction, independent retained recovery and score.
- Same fast-forward timing (12,000 seconds would be nominal paced time;
  no claim of a 3 h 20 min live-paced run). Wall 900 s, sampled RSS/working
  workspace each 1 GiB, outer subprocess timeout 960 s. No retry.

A separate subclass of the existing immutable WorldConfig admits only these
fixed 100-day parameters, with remaining fields validated through the original
60-day contract. No source modifications to the default WorldConfig,
economic_trial CLI, signed matrix or original profile. Tests prove equality
of all 120 prehistory and first 360 public windows, first 180 private economic
days, firm profiles and fixed shock schedule; exact 601 terminal tick and
602,602 total equity samples fit the unchanged million-sample memory cap.

## Unchanged resource and correctness barriers

The workflow runs exclusively on the experiment branch
`experiment/economic-extended-million-windows`, and only actual successful
native 600/600 execution, unchanged FULL/DELETE settings, every required
checkpoint plus terminal checkpoint, independent retained replay/score and
complete compaction within the original fixed caps qualify. It additionally
requires **at least 1,000,000 actual durable submit/cancel records**, reconciled
with the recorded background and participant action counts. It does not count
fills as additional actions; a complete 600-window run with 999,999 actions
is a failed million-action experiment, not a pass. A resource/time failure
remains a failure even if enough actions have already committed.

Failed operator summaries, raw hot-row counts/committed head and consecutive
completed-window log lower bound are retained as aggregate evidence only.
The latter may be buffered and neither hot rows nor logs alone establish
complete independently recovered count; sealed records may be missing from
hot count. No private database, manifest or raw agent messages are uploaded.

`--local-smoke` runs the complete independent 12/50/180 phase4 regression
using the same worker, probe, checkpoint and transaction options, but cannot
set the million-actions-verified flag. No production admission criteria change.

## Follow-up replay optimization boundary

Recovery currently scans every semantic timeline record just to extract
externalized equity checkpoint markers, then separately reconstructs the
accounting journal and validates full chain/prefix/locator before final
business-action counts. A marker-only iterator can still decode the
authenticated ordered underlying rows and track each anchor, but avoid
materializing non-marker payload/response dicts during that first pass.
This preserves full independent chain/locator and business evidence validation.
A later bounded fused verified visitor could collect marker/journal/count
evidence in the same read-only chain traversal, but must preserve fallback,
all marker/tick/hash/receipt/registration checks and exact independent replay.
The extended-million test deliberately does not rely on this proposed
optimization; compare same-source controlled evidence first.

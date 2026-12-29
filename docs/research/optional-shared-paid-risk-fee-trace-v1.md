# Opt-in shared verified fee trace and irrelevant quote projection skip

Research source only; default and current native cohorts unchanged. No score,
market policy, settlement math, participant budget, host wall ceiling or
schema change. The delivered owner package remains pinned to its old source.

## Source change

The old pre-ACK host path independently opened FeeSettlementTraceV2 twice,
each constructor independently scanned all ordered fee events and recovered the
engine; the paid verification fused its own second scan for receipt + cuts,
and risk replay used another fee-cut scan. Four complete independent fee
reducer scans. A separately enabled local-only path now opens one reusable
trace for the two consumers. It binds the exact live immutable source path,
device/inode, size/mtime, committed PreparedFeeExecution bytes/config,
independently verified head and fixed read-only transaction. Reject closed,
wrong-file, wrong-context, changed-stat and non-opted-in traces. Both actual
paid and risk consumers still independently scan and validate their own
ordered cuts; risk retains fresh independent book snapshot verification,
complete event reconstruction, all-account/fee/journal reconciliation at
every cut and final normal engine recovery/equity samples. No cached or
caller-defined cut is trusted. This removes one duplicate constructor scan and
recovery; not the independent paid or risk cut scans.

Optional risk capture skip: after full holding lot / last trade / future print /
resting order validation, an unheld symbol without an entrant-involved latest
print cannot emit any position/print row or influence this portfolio mark/exit.
Skip the unused quote partitions/top projections only in this exact case.
An unheld symbol with an actual own latest print still emits and validates its
old entire row. Cash, marks, risks and actual book reconstruction stay exact.

## Actual short engineering proof (Linux, not native Windows qualification)

Two synthetic fee-bound sealed V14 20-instrument/100-background-account
fixtures (not original economic actor policies or a new public sample):
120 sequential history advances (deterministic real matching every fourth
history tick), 24 actual formal windows, six real predecision and one terminal
live paid page groups, 25 closed risk cuts. HOLD and distinct active probe
including actual flat own latest print, held symbol, reserves and actual fills.
Production exact paid/cut verification was exercised with the explicit
fixture-only decision-count override; default full profile still uses 180.
ABBA per same sealed DB, all complete paid and risk dicts including raw
rows/digests, fee/journal identity, actual receipt/cut count and physical DB SHA
identical. No full owner rerun.

| Fixture | Real fills | Own receipts | SQLite bytes | Fee trace constructors | Independent full fee scans | Top calls | Legacy median s | Optional median s |
|---|---:|---:|---:|---|---|---|---:|---:|
| HOLD | 2160 | 0 | 536576 | 2→1 | 4→3 | 1000→0 | 8.798 | 6.705 |
| active | 2178 | 18 | 540672 | 2→1 | 4→3 | 1042→84 | 8.564 | 6.850 |

Approximate local short replay median reduction 23.8% and 20.0%, not a
full-host or Windows speed claim. Exact negative guards: wrong-file (even same
bytes), different committed context, closed/nonreusable trace, changed source
mtime, missing/corrupted DB, bad or missing actual paid cut and wrong risk
commitment rejected. Original DB bytes unchanged. Both local test methods passed
(97.422s dual-fixture parity, 0.539s genesis identity/corruption fixture).

## Limits

A prospective block2 HOLD timed out at terminal receipt internal host wall
1208.289s versus 1200s cap, despite protected claims of all 720/180,
no ACK and no independent primary result; source reports history169.866s,
formal749.237s (background732.438s), seal51.143s, independent projection73.280s,
independent live-paid/risk151.492s. History/background dominate; the short
pre-ACK optimization by itself cannot guarantee eliminating such variance.
No existing red replaced and no current cap raised. Future same-machine native
ABBA is required before promotion; bind the new optional operational identity
explicitly in a future precommit. A streaming union of paid/risk cut heads
might remove one additional independent scan only with strict receipt/cut
chronology and terminal+normalized tail proof intact, but is not implemented.

Host wall includes history, background, storage, host verification and ACK,
not just participant decision latency. Technical incompletes are not economic
returns, and blocked slots are not zeros. If a new explicit engineering
phase/budget variance policy is ever introduced, preregister the same limits,
phase measurements and scoring exclusion for every arm/seed before execution;
retain historical red evidence and separate the unchanged decision-time rule
from infrastructure qualification. No post-hoc cap increase or blind-rank
claim.

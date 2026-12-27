# Bounded larger background transaction diagnostic (not a product default)

The supervised Windows extreme measurement has substantial SQLite FULL commit-sync
time. This experiment changes only the partition of background actions between
durable transactions. No durability setting, order, strategy, score, resource
budget, checkpoint policy, or formal scenario commitment is changed. It tests
`group_traders=64` against explicitly opted-in `256` on a live prefix.
The existing trial CLI and signed/published matrix admission remain 1–64.
The diagnostic calls the internal component only, never an entrant-facing API.

The candidate limits makers to 128 traders (at most two intents each), all
other roles to 256, and cancellation transactions to at most 256 actual
actions. Previous-order lookups are sliced at the existing 192-candidate bound
before any cancellations; unique cancellations cannot match or remove another
order. No external decision, wait or clock advance happens inside a group.
The underlying store remains FULL synchronous DELETE journaling; one SQLite
transaction stages ordered timeline and fill rows, verifies the head and
commits. Atomic rollback still requires the operator to discard the speculative
in-memory manager. An injected post-flush/pre-commit failure exercises actual
rollback and independent recovery of the previous committed prefix.

The existing absence probe remains chunked at 128 keys, each with three SQL
variables plus locator scope and run; timeline insert remains 64 rows × 14 =
896 variables. These bounds remain under the conservative 999-variable SQLite
limit. Group size therefore does not imply oversized SQL statements.
The candidate cannot retain more than 256 staged action rows per group.
As before, fills depend on actual market depth; this is not a hard byte limit
for a single transaction.

## Native experiment

The dedicated branch `experiment/windows-background-groups` alone triggers
the workflow. Two isolated arms use the same original scale 100 firms/1,000
background traders, supply_crisis seed 42, 360-window (60-day) world, depth 4,
inventory-v1, legacy liquidity and zstd-9; the first 60 real windows are traded.
Cash entrant reads its authentic private observation and durable fill feed; no
formal score, forced terminal jump, or certificate. Public summary includes
same fixed diagnostic inputs, exact action/fill counts, authenticated receipt
content digest, event chain, prefix/head, live/recovered state fingerprint,
retained checkpoint byte identities and raw DB size/hash (timestamps may differ).
Database physical byte equality is reported, not required for semantic parity.

Each arm has fixed 300-second sampled wall and 1 GiB RSS/workspace limits,
and a 320-second parent subprocess timeout. Both arms are attempted even
if the first fails. The parent retains only public aggregate JSON (updated
atomically after each window); no private DB or credentials are uploaded.
Per-window wall/CPU, advance/background/read times; group-size histogram;
actual FULL commit counts, wall, CPU, and staged bytes; sampled peaks and
complete recovery evidence distinguish observed behavior from a failed partial
run. Neither arm's early partial result implies full-prefix parity. Larger
groups expand the crash rollback boundary only within the existing 256-action
operator limit; no independent entrant actions use this experimental mode.

A native pair can be called verified only if both arms complete all 60
windows/recovery and all parity checks pass including fewer commits. It is not
a speed-gate promotion, nor Windows extreme/official matrix acceptance.
Native CI and repeated paired evidence are needed before adopting any default.

Use `--local-smoke` for six actual windows on a development machine.
The initial Linux fixed input paired smoke on d1dbda3-derived candidate
matched all 12 strict parity checks, 8,757 actions/1,528 fills/0 rejects,
3,420,160-byte DB in each arm. Commit calls 192→71, matching wall
2.686→2.407 s and CPU 2.678→2.401 s. Commit call wall time 0.0421→0.0164 s
on this Linux host is not comparable to Windows disk sync. Only scoped prefix
evidence; no performance extrapolation.

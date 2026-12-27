# Scenario event contract v1

## Event envelope

Every durable scenario event has:
- `event_id`: unique within one run;
- `event_type`: stable namespaced identifier;
- `schema_version`: positive integer for the event payload and semantics;
- `tick`: non-negative logical tick at which the event is dispatched;
- `payload`: canonical JSON object.

The event envelope is immutable after construction. Non-finite numbers and non-JSON values are rejected. Unknown event types and schema versions fail validation; they are not silently ignored.

## Scheduling and recovery

`RunManager.schedule_scenario_event` validates the event and run state, appends a `scenario_event_scheduled` record to the existing hash-chained timeline, and only then enqueues the event in the simulation kernel.

Recovery replays the timeline in sequence. A schedule record reconstructs the same typed event in the kernel; a subsequent `advance` or participant action drains it at the same logical tick and in the same insertion order. No new event table or per-tick database polling is required.

The timeline sequence determines the order in which events are scheduled. The simulation kernel then orders events by logical tick and insertion sequence. Event IDs are unique within a run.

## Handler rules

Handlers are selected by the exact pair `(event_type, schema_version)`. Every handler has a validator and deterministic state-transition function.

A handler must:
- validate its complete payload before scheduling;
- mutate only deterministic in-memory simulation state;
- avoid network, filesystem, wall-clock, or other external side effects;
- use the seeded, namespaced random streams if randomness is required;
- preserve semantics for an existing schema version; incompatible semantics require a new version.

Dynamic follow-up scheduling and arbitrary Python callback persistence are not part of v1. The old callback API remains in-process only and must not be used for durable experiments.

## Built-in event: `market.trading_halt` v1

Payload:
```json
{
  "instrument_id": "ACME",
  "halted": true,
  "reason": "scheduled volatility pause"
}
```

- `instrument_id`: must refer to an instrument in the run.
- `halted`: boolean; true starts a halt, false resumes trading.
- `reason`: required non-empty string when halting; omitted or empty when resuming.

A halt blocks new orders for the instrument, but does not cancel resting orders and does not block order cancellation. The halt state and reason are included in market snapshots and affect market revision. Repeating the same halt state is idempotent and does not increment revision.

## Durability boundary

The event definition is durably recorded before it enters the in-memory queue, and replay can reconstruct it after process restart. Event effects are currently persisted by the existing run-transition/action timeline after execution. This does not yet provide a transactional plan-record-apply boundary for all state mutations; that remains a separate persistence milestone.

## Reference scenario manifest v1

The private operator manifest is a strict JSON contract (`scenarios/manifest.py`): exact schema version, scenario ID, seed, logical duration, equity interval, fee basis points, instrument specifications, ordered typed halt/resume event definitions and reference policy version. Unknown fields and unsupported versions are rejected; identifier uniqueness, time/price bands, event reason, action and aggregate equity budgets are validated. The shipped example `scenarios/reference-liquidity-halt-v1.json` contains two instruments and a five-tick halt.

The standalone reference runner uses a new SQLite workspace, two funded reference participants with ordinary gateway principals and deterministic named RNG streams. At each decision round strictly before duration, advance the logical clock and dispatch due events; update independent per-instrument bounded integer midpoints and draw aggressor side, skip halted instruments, post a bid and ask, cross one quote with the other participant, and cancel the unused quote. Every mutation is an ordinary durable action or typed event; no direct market writes. The manifest and its canonical digest are retained with evidence. Provider and taker policy is a controlled synthetic workload, not realistic price discovery or a policy for actual investments. Participant credentials are not exported; operator-only manifest includes future events and seed and must not be served to competitors. Report verified restart state and separate evaluation dimensions; no formal ranking.

This runner is not yet an interactive external AI session, a shared-market arbitration protocol, realistic background order-flow calibration or a production scenario service. The example's action/fill/volume counts are test expectations, not yet observed CI measurements.

## External decision-window protocol v1

The standalone `scenarios.windows` runner owns one isolated market with one entrant and one funded quote provider. Each round advances the logical clock, dispatches due typed events, updates the seeded bounded integer midpoint, posts bid/ask lots on nonhalted instruments, exposes a participant-filtered observation, executes the entrant's ordered batch, and cancels remaining provider quotes through ordinary gateway calls. A provider cancellation of an already filled quote produces an ordinary rejected receipt. Entrant resting orders persist between rounds. The interactive policy is distinct from the two-scripted-participant reference market (quote-window-v1); no claim of realism or fairness certification.

Request JSONL fields: protocol (`marketworld-decision-window-v1.1`), round (one-based), tick, max_actions (16), observation (existing participant observation), previous_receipts (only entrant's own prior decision receipts). The operator must keep seed, future event definitions, provider credentials/private account, manifest and durable DB outside the contestant's access. The transport itself does not sandbox local processes. No credentials are sent.

Reply JSONL example:

```json
{"protocol":"marketworld-decision-window-v1.1","round":1,"observed_revision":4,"actions":[{"kind":"submit","order_id":"my-buy","instrument_id":"ACME","side":"buy","price_ticks":10002,"quantity":1}]}
```

Cancel uses {"kind":"cancel","order_id":"my-buy"}. Empty actions means hold. The exact current round/revision must match; strict schema, integer bounds, action count and 65,536-character reply limit are enforced before any entrant actions in the batch. Entrant order IDs are mapped to the reserved entrant namespace; original gateway semantics apply, including durable rejections and existing order-ID uniqueness. Action IDs are deterministic round/slot keys. No new database tables or duplicated raw request transcript; durable actions record actual commands and receipts. Batch execution is sequential, not all-or-nothing. A malformed response aborts without executing its entrant actions, retaining the partial committed DB and manifest; no success report is published. Unrecoverable storage failure also aborts. At completion verify full chain and restart-equivalent state, report independent metrics or explicit undefined-evaluation error. Final previous receipts appear in the private final report.

This initial transport is synchronous and blocking; the sample client can launch the market as a child process, but no hard wall-clock deadline, separate-process security boundary, automated partial-session resume, asynchronous fill notification, own-open-order API or external orchestration has been certified. Do not treat it as a production competition service. Next add private order visibility, decision-timeout policy, independent-run scheduling and auditable comparison protocol.

## Independent batch execution v1

`scenarios.batch` reads strict private BatchPlan v1: named cases with relative/absolute scenario manifest paths, distinct seeds, distinct entrant IDs, operator-supplied argv arrays and identical positive per-window timeout budget. At most 128 trials. Preflight scenarios before creating output. Serial case/seed/entrant execution in fresh workspaces and fresh persistent subprocesses; child receives only JSONL requests and has separate agent working directory. Its environment is a small launch set: PATH, trial-local HOME/temp/config/cache paths, UTF-8 Python I/O, and the platform launch variables needed on Windows or POSIX; it does not inherit the full operator environment. A plan may name an entrant-specific `environment_allowlist` such as `OPENAI_API_KEY`; the runner copies only those named values from the operator process into that child. When the allowlist is nonempty, set a safe `environment_revision` label and update it after every credential rotation or provider-configuration change. The runner fingerprints and reports this operator-supplied label, but cannot detect a change if the label is left unchanged; use a controlled secret-store/config revision. Secret values are never hashed or written. `MARKETWORLD_*` and reserved launch variables are rejected. Empty allowlists preserve schema-v1 resume fingerprints. This is environment hygiene, not a filesystem sandbox: same-user file access, network access and process descendants remain unrestricted. The wall-clock transport deadline covers request write and complete bounded reply read. Invalid UTF-8, EOF, oversized replies, timeout and transport failures abort that trial, do not execute incomplete reply actions; existing committed evidence retained. Direct child is killed/reaped with bounded waits. Descendants may survive or retain pipes; there is no process-tree isolation, OS security sandbox, memory quota or whole-experiment deadline. Operator must protect private files and handle child-tree resource limits. A fresh process is not a guarantee against external API or file-state carryover.

All trials, including failures/timeouts/undefined metrics, recorded in trials.jsonl, then batch-report.json. Summaries are per case/entrant: count, mean, median, min/max and sample stddev of scored trials, plus explicit failed/unscored counts. No rank, composite score, cross-case pooling or inference of significance. No retry or failure imputation. Plan command strings/credentials not exported to report; keep operator configuration private. Fresh directory required. Trial-boundary resume, cancellation and resource-sampling behavior are specified below. The included examples/batch-plan.json uses reference hold and first-take agents; activate installed Python or use an absolute interpreter path. Actual four-trial seeded matrix and subprocess timeout tests passed in quality CI at bcc5e07. Future: auditable participant binary/config fingerprint, balanced order/randomization and process isolation before formal evaluation.

### Participant private live-order point lookup

The HTTP participant gateway exposes GET /api/v1/runs/{run_id}/orders/{order_id}, with the same observation scope and run bearer authentication. Uses existing detached ledger reservation under the gateway/run/market/exchange locks, returns only caller-owned live order fields and current logical tick/revision. Unknown, completed, cancelled and another participant's order share a 404 response. No listing, historical status inference or async notification; historical receipts still use receipt API. This is additive to HTTP v1; JSONL v1 unchanged. Partial fills and cancellation privacy regression tests added.

### Private durable fills (HTTP v1)

Add GET /api/v1/runs/{run_id}/fills for authenticated observation-scope participants. The inclusive cursor (sequence, trade_index) starts at (1,0). Each page searches the existing normalized trade primary-key range, restricted to the caller as buyer or seller, through the lesser of current committed head and sequence+2047. Return at most limit (1..256) plus one internal matching lookahead; if lookahead exists, cursor is its exact coordinates, otherwise cursor advances to the next sequence after the searched range with index zero. Empty pages can have has_more=true. When caught up, repeat the returned cursor later. A multi-fill action can span pages without loss/duplication. Retries are read-only. Cursor beyond head+1 is rejected; no-store manager returns 503. Records expose own order and side, not explicit counterparty IDs/order IDs. Global timeline coordinates are not private per-entrant counters. No new storage, push stream, global trade-count cap within one sequence, or JSONL v1 change. Tests cover passive/multifill, restart, auth, cursor bounds, no-storage and sparse empty pages.

## Opt-in decision-window protocol v2

`scenarios/information.py` defines a separate strict InformationPlan v1: up to 1024 events with unique IDs, instrument, release_tick, effect_tick, signed integer midpoint_shift_ticks, public/entrant audience label and bounded headline/text. Preflight checks the declared instrument and decision horizon, maximum 16 messages per decision window and 1 MiB canonical plan. A forward-only sorted schedule emits each message/effect once at the first decision tick reaching its declared tick. Effects accumulate per instrument in the window and shift the provider's seeded midpoint before band clamping, including while halted; they are not guaranteed transaction-price changes. Only released message fields are visible; effect_tick and numeric shift remain operator-only. News may precede or follow the effect. Audience labels distinguish synthetic information channels in a single-entrant world; actual multi-entrant differential access and calibrated price formation are not implemented.

Supplying information=InformationPlan or CLI --information selects v2, including an empty plan. V1 remains default and unchanged. Reply protocol must match current request, plus existing round/revision validation. V2 request adds news and execution_updates (own-side fills, inclusive next cursor, has_more), paged through existing V8 durable fill feed up to 256 matches/window. Client-side order IDs remove entrant: namespace. Previous receipts omit full trades and include fill_count instead; details arrive through the fill feed, not explicit counterparty fields. Backlog may persist to subsequent windows; final private report contains one final page and has_more for remaining durable evidence, not a guarantee all fills were delivered before final decision. Exact market state recovery verified. Private information.json canonical sidecar and information_sha256 in report and batch trials identify the schedule, but the sidecar and exact news transcript are not independently bound into the market hash chain. Operator must isolate manifest, information file and database; no built-in process sandbox or resumable controller.

Batch case optional information path uses same plan across entrants/seeds, preflights before workdir creation, records decision_protocol and information_sha256. Example examples/information-batch-plan.json uses reference agent compatible with both protocol versions. Tests exercise release/effect timing, passive fills, hidden schedule fields, wrong protocol, invalid horizon. Default quality 46638495054 at 8242ecac passed (344 passed/21 skips/1 warning); cross-platform v2 example verification pending.

## Trial-boundary recovery and operator status

Batch catalog v1 stores the ordered trial descriptors, canonical seeded scenario/information SHA-256 values and a plan fingerprint covering the configured argv, budgets and descriptors (no raw argv saved). Each attempted trial directory receives one atomically published result.json with file flush/fsync and replace, using the existing market DB and world report; trials.jsonl is a bounded derived view rebuilt from the terminal records. Final batch-report.json is also replaced atomically. Resume rejects plan or descriptor changes, invalid metrics, mismatched world-report state/metrics/hashes and missing DB files for completed trials; it also replays each completed database read-only and compares state and independently checked scores. Existing trial directory with no result becomes a terminal interrupted failure with null wall_seconds/metrics and retains all evidence; even a completed world without the final trial record is counted interrupted conservatively. No silent retry, no mid-trial process or model context restoration. Resume of an already completed batch regenerates the derived report without invoking entrants. Timing fields wall_seconds and known_trial_wall_seconds sum known trial durations, wall_seconds_this_invocation reports current invocation; interruption durations are unknown. This is process-interruption recovery, not a claim of full power-loss durability.
Batch operators can inspect status, request a cooperative stop, and explicitly resume pending trials:

```bash
python -m marketworld.scenarios.batch_status --workdir runtime/batch
python -m marketworld.scenarios.batch --cancel --workdir runtime/batch
python -m marketworld.scenarios.batch --plan examples/batch-plan.json --workdir runtime/batch --resume
```

Cancellation does not interrupt the active trial or entrant process. The runner completes and durably records that trial, then stops before starting another. If the active trial is the final planned trial, the batch completes normally because no pending work remains. A cancellation request made after every trial result is published is rejected even if the final summary report is still being written. Explicit resume archives the current cancellation signal in `.control-history` before continuing. A hard process termination can leave an operator lock; inspect the prior operator and Agent descendants before manually removing it.

Each trial samples the coordinator process RSS/working set and workspace file lengths approximately every 500 ms. Batch summaries report the maximum observed values and sample count. These are lower-bound observations, exclude Agent child-process memory, vary by OS, and do not enforce disk or memory quotas. They are not a substitute for operating-system isolation.

A cooperative exclusive .operator-lock directory prevents concurrent batch operators. On hard termination it can remain; remove only after verifying prior operator/agent descendants are stopped. No automatic stale-lock break. Private trusted workspace required; fingerprints are not signatures, actual model/binary/dependency/environment versions are not pinned by the plan hash, and OS isolation remains external. Old batches lacking a catalog do not silently migrate. batch_status CLI reports pending, started_without_result, and each terminal state without writing files or executing agents; concurrent reads are not a globally consistent snapshot.

Case comparisons in evaluation/comparison.py require identical seed matrices and scenario/manifest/information/time budget for each seed. Finite verified equity-v1 metrics only. Rank each independent metric by arithmetic mean across the common seeds only if every entrant has every seed scored, respecting direction and exact competition ties. Incomplete cohorts suppress all rankings, preserve coverage, and report signed favorable paired differences and win/tie/loss counts on jointly scored seeds only, with planned and actual pair counts. No composite, cross-case aggregation, missing-score imputation or statistical inference. These are descriptive case comparisons, not an official cross-batch leaderboard. Tests cover interrupted trial, no retries, repeated resume, lock, changed scenario, world-report mismatch, status and ranking direction/ties/coverage.

## Declared entrant build artifacts

An entrant may declare up to 16 non-secret local files (each at most 64 MiB):

```json
"artifacts": [{"path": "D:/entrant/agent.py", "sha256": "<64 lowercase hex digits>"}]
```

Use the program's exact absolute path in `command` (relative artifact paths are
resolved against the batch plan base), not a different copy. Compute the digest
from the delivered file bytes, e.g. PowerShell `Get-FileHash -Algorithm SHA256`.
The declared paths and digests are included in the private plan commitment;
only the digest list is present in trial/batch reports and holdout publications.
The runner checks bounded regular-file contents at plan admission, before each
launch, and before awarding a score. A mismatch before admission/resume fails
without starting a new trial; a mismatch during an attempted trial is a retained
failure without a score. An empty declaration preserves legacy batch fingerprints.

This verifies declared files at checkpoint boundaries only. It does not prove
that arbitrary commands load those files, lock a runtime/interpreter, authenticate
model weights or undeclared dependencies, detect transient modifications that
are reverted between checks, or replace an OS sandbox. Keep builds read-only and
private plans and files outside the entrant's access in formal evaluations.
Never declare credential files or other secrets; digests may be disclosed.
For two runnable illustrative policies, see [examples/entrants](../examples/entrants/README.md).

## Private seed splits

JSONL v1.1 and v2.1 replace v1 and v2. Update the echoed protocol and
start a new workspace. Trade receipts expose the entrant's side and local
order ID only. Rejections use a generic message. V2.1 reports fill counts
and sends private fills separately. The operator retains complete evidence.
Bare `python` selects the coordinator interpreter. Use an absolute executable
path for a separate environment.

From the repository root in PowerShell, with the package installed, use a
fresh operator-only directory. The sample agents are trusted.

```powershell
$private = Join-Path $env:TEMP ([guid]::NewGuid())
$hash = python -m marketworld.scenarios.holdout --base examples --private $private --prepare examples/batch-plan.json
if ($LASTEXITCODE) { throw "Preparation failed" }
$hash
```

Record the printed SHA-256 digest before starting. The plan includes fresh
256-bit seeds shared across entrants, excluding public template and manifest
seeds. The digest binds the plan, resolved seeded manifests, information
schedules and protocol. Archive the exact inputs and agent builds privately.
The digest binds the explicitly declared artifact digests (when present), not undeclared executable contents or environment values.

```powershell
python -m marketworld.scenarios.holdout --base examples --private $private --run $hash
```

Only the successful command's JSON output is designed for publication.
Use public entrant IDs. Failed trials have no invented score and cause
a nonzero exit. Keep stderr, plans, trial reports, databases and credentials
private. Small cohorts may reveal individual scores. This holds out seeds
only. For untrusted entrants use an isolated host with a JSONL relay and
restrict filesystem and network access before running any private trials.

## Standard-library entrant

Copy only `examples/decision_client.py` to the entrant machine. Replace
`choose` to implement the strategy. Run `python -I -S decision_client.py --agent`
with UTF-8 JSONL on stdin. Write one reply per decision to stdout. Log to
stderr only. The agent accepts v1.1 and v2.1 and does not need the package,
database, seed or operator files. Terminate on EOF or a completed message.
For a trusted local batch, use the absolute path to the script in the plan's
command array, for example
`["python", "-I", "-S", "D:/entrant/decision_client.py", "--agent"]`.
For untrusted code place a relay at the operator end of an isolated channel.
Python import isolation alone does not prevent access to host files.

The interactive completed message exposes protocol, rounds, entrant action
counts, own receipts, optional own fill updates and independent metrics.
The operator retains the complete report in the work directory. Keep the
operator's stderr and all local paths outside the participant channel.

## New local product batches (schema 2)

For new Windows product batches, use the same private plan format with
`"schema_version": 2`. V14 Lab is the default and only schema-2 engine.
The engine is included in the seed commitment and each private trial descriptor.
Omitting the engine in a historical schema-1 plan retains the earlier V8 world
and the exact historical fingerprint; schema 1 with explicit V14 Lab remains
readable. Do not change the saved plan to convert or retry a completed trial.
The product plan is private and only trusted local commands are supported.
Run a control host with `control.cmd --root ... serve --supervise` or use the
portable `ControlServer.cmd`; submit through authenticated
`POST /control/runs/batches` or the CLI `create-batch`.

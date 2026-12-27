# Control plane contract (multi-run)

The integration branch is `work/product-integration`. Use the runtime OpenAPI
document for client types. Only trusted operators may register commands.

## Local operator service

Set `MARKETWORLD_CONTROL_TOKEN` to a fresh high-entropy secret in the server
environment and run `marketworld-control --root ./data serve --port 8766`.
The server binds to 127.0.0.1 and requires a bearer token on all control routes.
The token grants command registration privileges. Never share it with entrants.
The HTTP process does not launch commands. To drain the queue separately, run
`marketworld-control --root ./data supervise --until-idle --max-parallel 2`.
A worker receives the documented environment allowlist without the control token.

The [TypeScript declarations](../examples/control-api.d.ts) come from this
service's OpenAPI schema. Generate them in PowerShell with the development
environment active. Generation uses Node only on the developer machine.

```powershell
$schema = Join-Path $env:TEMP "marketworld-control-openapi.json"
marketworld-control --root ./data openapi | Set-Content -Encoding utf8 $schema
npx --yes openapi-typescript@7.13.0 $schema -o examples/control-api.d.ts
npx --yes --package typescript@5.9.3 tsc --noEmit --strict examples/control-api.d.ts
```

## Registered independent batches

The trusted operator can register a private local batch plan without assembling
an arbitrary worker command. On Windows PowerShell:

```powershell
marketworld-control --root ./data create-batch --request-id comparison-1 --plan examples/batch-plan.json
marketworld-control --root ./data supervise --until-idle --max-parallel 2
marketworld-control --root ./data batch-status RUN_ID
```

The equivalent authenticated HTTP request is `POST /control/runs/batches`
with `{"request_id":"comparison-1","plan_path":"D:/private/plan.json"}`
(and optional `label`). Registration loads the strict plan, validates scenarios,
and checks declared artifact files. It records the plan fingerprint and planned
trial count. Retrying unchanged inputs is idempotent; modifying a plan under the
same request ID conflicts. The supervisor recognizes the typed run, constructs the
batch subprocess command with the exact expected fingerprint, and confines its
output to the run's `batch/` directory. The subprocess verifies the fingerprint
again before execution. Only the entrant plan's explicit environment allowlist
is forwarded; values are not recorded. The batch runner limits each entrant to
its own allowlist. Trusted operator inputs and programs remain mandatory.

`GET /control/runs/{run_id}/batch-status` returns control/batch states, planned
and terminal counts, and per-trial case ID, entrant ID and status without seed,
credential or artifact-path details. An empty queued run reports pending; a
failed launch with no catalog reports unavailable. A stale batch lock is not
interpreted as a live worker if the registry has failed/interrupted it. This is
best-effort progress, not authoritative scoring or an audit. Use the existing
read-only batch evidence tools for detailed checks. The batch worker's output
remains subject to the supervisor's lifecycle and Windows Job Object cleanup;
resume reuses an existing committed batch identity and refuses ambiguous stale
locks, never removing one implicitly.

## Independent batch evaluation

`marketworld-control --root ./data batch-evaluate RUN_ID` and authenticated
`GET /control/runs/{run_id}/batch-evaluation` recompute all completed trial
metrics using the existing read-only market DB replay and independent audit.
The registered catalog digest binds the complete private case/seed matrix;
world manifests and information digests must match each descriptor. Trial and
world reports are cross-checked but cannot supply the verified score; altered
metrics or catalog identities fail closed with an evaluation conflict. The
aggregate is recomputed from terminal records; changing the report alone cannot
alter the ranking. New registrations retain a catalog digest, so independent
evaluation remains possible even when the original operator plan is moved.
Older draft registrations without a catalog digest require the original matching
plan. The endpoint never reruns entrants or modifies the trial databases.

The result is a typed, seed-free view with separate metrics, descriptive paired
comparisons, counts of scored, failed, timeout, interrupted and unscored trials,
and the number independently replayed. Complete terminal batches with failed
trials can still return verified results for successful trials, but incomplete
case cohorts have no rankings. An active/partial batch, missing evidence, or
mismatched identity does not return a score. The authenticated operator API
is not a public leaderboard; do not expose private inputs or arbitrary artifacts.

## 1. Resource model

| Resource | Meaning | Where it lives |
|---|---|---|
| Registry | durable control metadata for every run | `<root>/control.sqlite3` |
| Run | one experiment attempt | row in the registry, `run_id` is stable |
| Workspace | files owned by exactly one run | `<root>/runs/<run_id>/` |
| Artifact manifest | size and SHA-256 of every file in a workspace | `<workspace>/artifact-manifest.json` |

`<root>` is chosen by the operator (`--root`, `MARKETWORLD_CONTROL_ROOT`, or the
HTTP server's data directory). Runs never share a workspace, and a workspace is
never reused after its run reaches a terminal state.

## 2. Run states

```
queued ──start──▶ running ──pause──▶ paused
  │                 │                  │
  │                 ├─complete─▶ completed
  │                 ├─fail─────▶ failed
  │                 └─cancel───▶ cancelled
  ├─fail──────▶ failed
  └─cancel────▶ cancelled

paused ─resume─▶ running
interrupted ─resume─▶ queued    (set by recovery or shutdown; a supervisor relaunches it)
running ─shutdown─▶ interrupted  (a clean shutdown terminates its workers)
interrupted ─cancel─▶ cancelled
```

`completed`, `failed` and `cancelled` are terminal. Transitions are
compare-and-set on the persisted state, so two clients racing on `start` produce
exactly one `running` run and one rejection.

Lifecycle requests can carry a `request_id` scoped to the run. An exact retry
returns the first transition receipt even after another transition or restart.
Reusing the ID for another action returns HTTP 409. Use a fresh GET for current
state. CLI example: `marketworld-control act RUN_ID pause --request-id pause-1`.
Registry v3 indexes these receipts in the existing audit events. Opening v2
preserves its event hashes and adds the index. Unknown future versions fail.

## 3. HTTP endpoints

All routes live under `/control/runs`. Bodies are JSON; timestamps are ISO-8601
UTC strings.

| Method | Path | Purpose | Success |
|---|---|---|---|
| POST | `/control/runs` | register a run, idempotent on `request_id` | 201 (200 when the request already existed) |
| POST | `/control/runs/batches` | register a preflighted private batch plan | 201 (200 on identical retry) |
| GET | `/control/runs/{run_id}/batch-status` | seed-free batch progress | 200 |
| GET | `/control/runs/{run_id}/batch-evaluation` | read-only independent scoring and comparison | 200 (409 if evidence fails) |
| GET | `/control/runs` | list runs, newest first; `state` (repeatable) and `limit` | 200 |
| GET | `/control/runs/summary` | count per state | 200 |
| GET | `/control/runs/audit` | verify the append-only audit chain | 200 (409 when broken) |
| GET | `/control/runs/{run_id}` | one run | 200 |
| POST | `/control/runs/{run_id}/actions` | one lifecycle action | 200 |
| GET | `/control/runs/{run_id}/events` | append-only event log | 200 |
| POST | `/control/runs/{run_id}/artifacts` | collect and record the manifest | 201 |
| GET | `/control/runs/{run_id}/artifacts` | read the stored manifest | 200 |
| GET | `/control/runs/{run_id}/artifacts/{name}` | download one recorded file | 200 |

`POST /control/runs` body:

```json
{"request_id": "exp-2026-12-08-001", "config": {"scenario": "default"}, "label": "pilot", "seed": 7}
```

`request_id` is the idempotency key. Repeating it with the same `config` returns
the existing run; repeating it with a different `config` returns **409**.

`POST /control/runs/{id}/actions` body: `{"action": "start" | "pause" | "resume" |
"cancel" | "complete" | "fail"}`.

Error codes: **400** malformed request or invalid artifact name, **401** missing or
wrong operator token when one is configured, **404** unknown run or missing
manifest/artifact, **409** configuration conflict, illegal transition or broken
audit chain, **422** schema violation.

The OpenAPI document is generated by the running application; clients should
generate their types from it rather than hard-coding shapes.

## 4. Run view

```json
{
  "run_id": "run-4f0c...", "request_id": "exp-...", "state": "running",
  "config": {...}, "config_fingerprint": "<sha256>", "workspace": "<abs path>",
  "owner_pid": 1234, "created_at": "...", "updated_at": "...",
  "started_at": "...", "finished_at": null, "heartbeat_at": "...",
  "failure_code": null, "label": "pilot", "seed": 7
}
```

`failure_code` is a short machine code, never free text. Current values:
`worker_exit_<n>`, `worker_timeout`, `worker_spec_invalid`, `worker_spawn_failed`,
`workspace_missing`, `workspace_busy`, `insufficient_space`,
`worker_heartbeat_lost`.

## 5. Recovery

A supervisor writes heartbeats every five seconds by default. HTTP service
startup checks running and paused records older than 300 seconds. The CLI
equivalent is `marketworld-control recover --stale-seconds 300`. A stale run
whose recorded process is still alive is left alone. Otherwise recovery marks
it interrupted. Explicit resume requeues it. A new supervisor starts the
configured command again, so workers must handle their own prior output.
A clean shutdown terminates active workers and marks them interrupted.
On Windows the supervisor starts the worker suspended and binds it to a
private kill-on-close Job Object before resuming execution. A supervisor
crash closes the handle, including for paused runs. Registry recovery still
requires a stale heartbeat and a dead worker. A host that disallows nested
jobs fails the launch. This does not provide a filesystem or network sandbox.
On other platforms verify the worker has exited before recovering a run.
Events record every change with
`created`, `transition:<action>`, and `recovered` kinds, and every event carries
`prev_hash` and `entry_hash` so the log is a hash chain. `verify_audit_chain()`
recomputes it and reports the first broken sequence instead of trusting the
stored hashes.

## 6. Artifacts

`POST .../artifacts` walks the workspace, hashes every regular file, and writes
the manifest atomically. Verification reports three classes of problem: missing
file, size/digest change, and file present but not recorded. Paths that resolve
outside the workspace are rejected. Symlinks are never followed.

Retention is operator-driven: `cleanup_candidates(older_than_seconds)` lists
terminal runs whose workspace is older than the window. Nothing deletes data
automatically.

## 6a. Mounting inside the application

The Application Factory can host the control plane next to the participant API:

```python
create_app(RunManager(), control_root=Path("./data"), control_operator_token="<32+ chars>")
```

Both arguments are required together; passing one alone raises at construction.
Without them the routes are absent (404) and the application behaves as before.
The registry is opened once, shared across requests, closed on shutdown, and
persists across restarts. The operator token follows the same rule as the
standalone router: at least 16 characters, constant-time comparison, and every
control route returns 401 without it.

## 6b. Resource observation

The supervisor samples each running child (Windows `GetProcessMemoryInfo` /
`GetProcessTimes`, Linux `/proc/<pid>/stat`) on every heartbeat tick and, when the
run finishes, appends one `resources` event to the audit chain containing
`peak_rss_bytes`, `cpu_seconds` and `samples`.

`measurement_unit` is `process-tree-working-set`: the child plus every descendant.
This matters because a virtual-environment `python.exe` on Windows is a launcher
that starts a second interpreter, so a single-process view measures and pauses the
wrong process.
`pause` and `cancel` act on the same tree: pause suspends every descendant
(`NtSuspendProcess` / `SIGSTOP`), resume continues them, and cancel terminates the
tree (`taskkill /T /F` / process-group signal) so a killed run leaves no worker
writing into its workspace.

These numbers are observation, not enforcement — nothing here throttles or kills
a worker, and no CPU, memory or disk quota exists yet.

## 6c. Platform notes for reviewers

`process.py` and `resources.py` branch on `sys.platform`, and a type check only
sees one platform at a time. Run both before pushing:

```bash
python -m mypy --platform linux src/marketworld/control
python -m mypy --platform win32 src/marketworld/control
```

Linux CPU time comes from `/proc/<pid>/schedstat` (nanoseconds) and RSS from
`/proc/<pid>/stat` pages times `mmap.PAGESIZE`; Windows uses
`GetProcessTimes` / `GetProcessMemoryInfo` with explicit ctypes prototypes,
because the default restype truncates 64-bit handles.

## 6d. HTTP walkthrough (verified)

The transcript below was produced against a live uvicorn server started as

```python
create_app(RunManager(), control_root=Path(".../control"), control_operator_token="http-token-0123456789")
```

```bash
H='Authorization: Bearer http-token-0123456789'; B=http://127.0.0.1:18099

curl -s -o /dev/null -w "%{http_code}
" $B/control/runs                       # 401
curl -s -o /dev/null -w "%{http_code}
" -H "Authorization: Bearer nope" $B/control/runs   # 401
curl -s -H "$H" $B/control/runs                                                  # []

curl -s -X POST -H "$H" -H "Content-Type: application/json"   -d '{"request_id":"http-demo","config":{"seed":7}}' $B/control/runs
# {"run_id":"run-f7a9...","state":"queued","config":{"seed":7}, ...}

curl -s -X POST -H "$H" -H "Content-Type: application/json"   -d '{"action":"start"}' $B/control/runs/run-f7a9.../actions
# {"state":"running","owner_pid":null, ...}

curl -s -o /dev/null -w "%{http_code}
" -X POST -H "$H"   -H "Content-Type: application/json" -d '{"action":"resume"}'   $B/control/runs/run-f7a9.../actions                                            # 409
curl -s -H "$H" $B/control/runs/run-f7a9.../events                              # created, transition:start
curl -s -H "$H" $B/control/runs/summary                                         # {"running":1}
curl -s -o /dev/null -w "%{http_code}
" -H "$H" $B/control/runs/run-absent    # 404
```

Lifecycle actions go to `POST /runs/{id}/actions`, not to a `/transition`
sub-route; an illegal action answers 409 and an unknown run 404, so a client can
tell "wrong order" from "wrong id" without parsing the message.

## 7. CLI

`marketworld-control` mirrors the HTTP surface and prints JSON:
`create`, `list`, `show`, `act`, `events`, `artifacts`, `status`, `prune`, `audit`, `supervise`.
`status` prints counts, active runs, audit state, free space, and the runs that
recovery or retention would touch, without changing anything.
`prune` lists finished runs past the retention window and only deletes when
`--apply` is given; it refuses runs that are not finished and workspaces that
do not live under the runs directory, and records one `pruned` event per run
with the bytes freed. The registry row survives, so the history stays readable.

```bash
marketworld-control --root ./data create --request-id exp-1 \
  --config '{"command": ["python", "-m", "marketworld.benchmarks.profile", "--help"]}'
marketworld-control --root ./data supervise --until-idle --worker-command python
```

A run's own `config.command` (list of strings) takes precedence; `--worker-command`
is the fallback used when a run does not declare one. The command runs with the
run workspace as its working directory.

## 8. Resource limits and independent evaluation

The CLI supervisor accepts these optional per-run configuration fields.

```json
{
  "timeout_seconds": 600,
  "limits": {
    "rss_bytes": 1000000000,
    "cpu_seconds": 300,
    "workspace_bytes": 1000000000
  },
  "result_database": "output/market.sqlite3"
}
```

The timeout covers elapsed time including pauses. Each polling cycle samples
the visible process tree. CPU time sums live processes, so children that exit
between samples can be missed. Shared pages can appear in multiple working
sets. Workspace usage counts regular files, including logs, without the
supervisor lock. Disk usage is checked again on successful worker exit.
Limit violations stop that worker and report `worker_rss_limit`,
`worker_cpu_limit` or `worker_workspace_limit`. Unreadable samples can produce
`worker_sample_unavailable` or `worker_workspace_unreadable`. These are sampled
limits and transient overruns are possible. No limits are enabled by default.

For a completed V10 run, `GET /control/runs/{run_id}/evaluation` or
`marketworld-control evaluate RUN_ID` opens the workspace database read-only,
recovers its single completed market, then recomputes the five metrics for
each participant. The response includes the configuration and state fingerprints
and timeline head sequence. The default database is `market.sqlite3` in the
workspace. Set `result_database` to the relative path in the example for a
worker running `marketworld demo --output output`. The evaluator ignores
worker-provided score files. An incomplete or invalid database returns HTTP 409.

The evaluator checks the five ratios separately from integer equity samples
using 50-digit decimal arithmetic and online population variance. Timing,
counts and endpoints must match exactly. Ratios use a relative tolerance
of 1e-12 and an absolute tolerance of 2e-16 for floating-point rounding.
The same check runs on JSONL world replay. This validates the scoring
formulas against recovered samples, without independently reconstructing
the matching engine or the equity valuation rules.

## Resource inspection

Use `GET /control/runs/{run_id}/resources` or
`marketworld-control --root ./data resources RUN_ID`. Both read the same
registry and process-tree counters. The service does not extend a lease,
write an audit event or hold a database transaction during the file scan.
Use `current.rss_bytes` for the instantaneous tree working set and
`current.cpu_seconds` for CPU time of the currently visible processes.
The latter can decrease when a child exits. A null current sample means
no live measurement is available. Workspace bytes exclude links and the
supervisor lock. A missing workspace returns null. The latest persisted
summary can describe a previous attempt. Its timestamp and the heartbeat
are Unix seconds. Reads are best-effort snapshots across OS and SQLite.
Avoid frequent scans of large workspaces.

## 9. Current limits

- Single operator, single machine. `build_control_router(operator_token=...)` can require
  `Authorization: Bearer <token>` on every route (compared in constant time, tokens
  shorter than 16 characters are refused at construction); without a token the router
  assumes a trusted local operator. There are still no sessions, no roles and no TLS.
- Sampling cannot enforce an operating-system-level hard quota.
- Process isolation is a separate process, a separate workspace, an explicit
  environment and no shell. It is not an OS sandbox.
- One supervisor per root; a second supervisor cannot start a run whose
  workspace lock is held, but there is no cluster-wide coordination.
- Untrusted remote participants must not be hosted behind this surface.

## Continuous trusted operator host

`marketworld-control --root data/control serve --supervise --generate-token`
runs the API and scheduler under one process lifetime. The default loopback
port is 8766; `--max-parallel` accepts 1 through 8 (default 1). An explicitly
configured `MARKETWORLD_CONTROL_TOKEN` remains supported. The generated
session token is printed only in the local console; it is not persisted or
inserted into any UI bundle. The authenticated `GET /control/health` contract
reports scheduler state and active worker count; a dispatch failure is a 503,
not a healthy idle queue. Ordinary `serve` remains an API-only entry point.
The continuous and manual CLI scheduling modes share a control-root ownership
lock. A clean stop interrupts owned active workers through the supervisor;
a hard process/OS crash retains evidence and still uses stale-worker recovery.
The HTTP API is for a trusted operator: it is not an untrusted execution or
network sandbox. The generated TypeScript contract includes host health.

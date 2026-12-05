# Backend Preview

## Purpose and boundary

Backend Preview is the first runnable product slice for the AI Agent benchmark. It demonstrates that a deterministic experiment can be initialized either by a trusted CLI or by the local browser Preview, accessed by separate participant clients over the published HTTP API, persisted in SQLite, independently recovered, and compared after a service restart.

The Preview implementation originated on `work/backend-preview`, based on the active `work/storage-next` head; the current next-stage work continues it on `work/next-stage-observatory`. V10 SQLite remains the single authoritative transaction store. V8 is still the correctness/performance reference; V14 and V16 remain unpromoted storage candidates. This work does not merge PR #6, change `main`, certify storage at million-action scale, or claim a public competition service.

## Release readiness snapshot (2026-12-05)

| Gate | Status | Evidence / boundary |
|---|---|---|
| Installable package and packaged default scenario | Passed on the Preview code and next-stage SHA `0f94260` | Quality workflows [#1150](https://github.com/111ignore6/marketworld/actions/runs/47432273770) and [#475090](https://github.com/111ignore6/marketworld/actions/runs/47509017926) checked wheel loading without the source checkout on Ubuntu and Windows. |
| Real HTTP Demo, two participant clients, trades, restart, independent recovery | Passed on the Preview code and next-stage SHA `0f94260` | Workflow #1150 ran the full default Demo; #475090 re-ran the Demo and recovery checks after this branch's changes. |
| Protocol, SDK, OpenAPI, participant-scoped receipts/fills and completed-run evaluation | Implemented for one initialized run | Contract details and compatibility warning are below and in [Frontend Integration](frontend-integration.md). |
| Local browser creates and starts one run | Implemented in the current worktree; not part of the cited CI snapshot | `marketworld preview --output PATH` provides same-origin single-run creation, simulation advance, and status/results. This is trusted-local functionality, not a hosted or multi-run control plane. |
| Multiple concurrent or queued runs | Not implemented | One process, one writer, one database and one run per service. |
| Public or untrusted entrant isolation | Not implemented | Loopback and trusted local processes only; there is no OS sandbox or hard process/disk quota. |
| Million-action storage/recovery certification | Not passed | See the [next-stage baseline audit](NEXT_STAGE_BASELINE.md); 100k screening and old million-scale reports do not certify the current storage branch. |

The Preview is suitable for trusted local evaluation of one run. `marketworld serve --database PATH` opens a pre-initialized run with its optional Bearer-protected operator API; `marketworld preview --output PATH` can create one run through the local browser UI. The Preview implementation holds a per-target service lock, uses the existing V10 gateway/SQLite writer, and provides a short-lived same-origin session with CSRF checks. This remains a development slice, not a complete frontend-managed Benchmark release: multi-run management, remote user/session security, full historical reports and contestant isolation remain outside its scope. The cited CI snapshot above predates the browser-created run path; it does not certify this newer implementation.

```bash
marketworld preview --output runtime/local-preview.sqlite3
```

The command prints the loopback page address and a separate one-time capability, binds to `127.0.0.1` with one worker, disables Uvicorn access logging, and holds its path lock for the service lifetime. It accepts an empty output path or a database created through Preview; it refuses to adopt an ordinary V10 database without the Preview request marker. The browser exchanges the pasted capability for a two-hour HttpOnly/SameSite Strict session; after refresh it recovers that session and rotates CSRF. Participant tokens are generated in the browser, returned from the create request, and stored in SQLite only as hashes. The page can advance to a target tick and fetch completed metrics. See the [frontend integration contract](frontend-integration.md#local-browser-preview) for exact routes and limits.

## One-command demo

```bash
python -m pip install ".[dev,storage-next]"
marketworld demo --output runtime/backend-preview
```

Python 3.12 or newer is required. The target directory must not already exist. The command creates a new directory and retains it on failure for diagnosis; inspect or move that directory before retrying.

The runner starts a single-process V10 service bound to an ephemeral `127.0.0.1` port. Two independent `MarketWorldClient` instances use their participant credentials through HTTP. The demo submits and cancels ordinary orders, produces real trades, reads participant-private fills and receipts, advances through every declared Agent decision round and logical scenario event, and completes the configured horizon. The report records the full ordered round schedule and scenario horizon.

The runner then stops the service, performs independent `recover_hybrid` verification and SQLite `integrity_check`, starts the service again, and compares participant observations, fills, action receipts, and evaluation results. It also checks that the two participants' private fill pages reconcile to every trade receipt. A success report is written only after these checks pass.

Expected artifacts include:

- `market.sqlite3`: standalone experiment database;
- `manifest.json` and `scenario.json`: initialization and canonical scenario inputs;
- `agents/*.jsonl`: each participant's HTTP observations, submitted actions, and own receipts;
- `metrics.json` and `report.json`: independent metric results and deterministic run summary;
- `evidence-summary.json`: chain head, integrity result, recovery fingerprint, and fill reconciliation;
- `lifecycle.json`: last completed or failed phase, updated atomically.

For the one-command Demo, participant and operator tokens exist only in process memory and are not written to the output bundle. The separate browser Preview prints its one-time bootstrap capability to the trusted CLI and keeps participant token strings only in page memory for manual copying; reloading the page clears them. Its SQLite file stores token hashes, not token strings. Agent transcripts are participant-scoped; they do not include the other participant's order identifiers or credentials. The Demo bundle still contains the complete scenario/manifest, metrics, global trade identifiers and evidence fingerprints. Treat the database and all run artifacts as operator-private evidence; do not send them to competing Agents or publish them as participant data.

## HTTP and SDK contract

`GET /api/v1/protocol` reports participant protocol `1.1`. FastAPI publishes the runtime OpenAPI schema at `/openapi.json`; generated frontend types should use that schema. Participant receipts and fill pages expose only the caller's own side and order ID. Internal SQLite records and the hash-chained timeline retain full trade evidence.

Protocol 1.1 keeps the `/api/v1` paths but changes participant response payloads from the earlier 1.0 shape: trade views omit buyer/seller identities and both order IDs, and rejected receipt messages are generalized. This is a breaking response change for clients that read those fields or exact rejection text. Clients must check `protocol_version` before trading and update their response handling; there is no 1.0 compatibility projection on this branch.

Successfully accepted order IDs are unique across the whole run and remain reserved after cancellation or fill. A duplicate-ID submission is observably rejected through `accepted` and `error_code`, so a participant who guesses an accepted ID can test whether it has been used. This Preview does not hide that existence signal. Generate stable, unpredictable order IDs using UUIDv4 or another opaque identifier with at least 128 bits of randomness; retain each ID with its logical action for idempotent retries, and avoid sequential or otherwise guessable IDs.

The participant views also retain global `trade_id` ordinals and run-wide timeline cursors. Their gaps can reveal approximate market-wide activity; omitting counterpart IDs does not make all trading metadata private. See the [SDK contract](entrant-sdk.md) and [frontend integration contract](frontend-integration.md) for the exact fields and limitations.

Participant authentication and local-operator authentication are separate. `marketworld serve` keeps its optional operator Bearer token for existing-run controls; the Preview browser does not receive that credential and uses its same-origin local session instead. Operator paths remain documented in OpenAPI, but return `404 operator_api_disabled` if no operator token is configured. The supported CLI service binds to loopback, uses one process and one worker, and serves one run.

The single-run API does not provide a Run Registry, batch-plan endpoints, user accounts or role management, remote browser sessions, SSE/WebSocket updates, public results, or leaderboard. The Preview session controls one trusted local run only; it is not an OS sandbox or a remote-access policy. These remain product work, not features hidden behind placeholder endpoints.

## Local batch controls

The independent batch runner keeps each trial in its own workspace and records trial results at trial boundaries. It supports read-only status inspection, cooperative cancellation after the current trial, and explicit resume of pending trials. Resume verifies the plan and saved result records; it does not rerun completed trials. A started trial with no terminal result is recorded as interrupted and is not silently retried.

```bash
python -m marketworld.scenarios.batch --plan examples/batch-plan.json --workdir runtime/batch-preview
python -m marketworld.scenarios.batch_status --workdir runtime/batch-preview
python -m marketworld.scenarios.batch --cancel --workdir runtime/batch-preview
python -m marketworld.scenarios.batch --plan examples/batch-plan.json --workdir runtime/batch-preview --resume
```

Cancellation is cooperative: the active trial and its Agent subprocess are allowed to finish. A later explicit `--resume` acknowledges and archives the cancel signal before continuing. A stale operator lock after a hard termination requires manual inspection; do not remove it until the prior operator and any descendants have stopped.

The batch resource fields are sampled approximately every 500 ms from the coordinator process and workspace file sizes. They exclude Agent child-process memory, can miss brief peaks, and are not hard memory/disk quotas. Process trees, filesystem access and network access remain unrestricted. The runner is for trusted local experiments, not untrusted entrant isolation.

## Acceptance record

The acceptance gate for this Preview is:

1. Build and install a wheel, then verify that the packaged default scenario can be loaded without reading from the source checkout.
2. Run the one-command demo through the real loopback HTTP API with two independent clients and at least one actual trade.
3. Reconcile private fills against trade receipts, verify chain and SQLite integrity, recover independently, restart the service, and compare visible state.
4. Verify deterministic result digests across repeated runs and refuse to overwrite an existing output directory.
5. Exercise API schema, authentication, error envelope, privacy, SDK behavior, batch cancellation and partial-resume behavior.
6. Pass the repository's quality workflow on both Windows and Linux.

Local Windows evidence on Python 3.12: `tests/test_demo.py` passes 2 cases in 115 seconds. The first completes the default 29 decision rounds and verifies all 53 trades, 212 participant actions, 106 private fill records, and 82 units of volume across independent recovery and restart. The repeatability case runs the same three-round scenario twice and verifies the digest and no-overwrite behavior. API/SDK contract tests pass 34 cases, batch-control tests pass 18 cases, and the CLI/V10 initialization set passed 8 cases. Ruff and Mypy pass; a temporary wheel check loaded the packaged scenario without the source checkout. A generated FastAPI OpenAPI document also produced TypeScript declarations with `openapi-typescript@7.13.0` in a temporary directory, including participant receipts/fills and operator paths. The final [quality workflow run 1150](https://github.com/111ignore6/marketworld/actions/runs/47432273770) for commit `3d3d147` passed on Ubuntu and Windows: wheel install and resource loading, Ruff, Mypy, full pytest, the installed full-scenario Demo, and recovery artifact checks. This validates the Preview gates only; it does not complete storage certification, validate million-scale performance, provide OS sandboxing, or make the benchmark competition-ready.

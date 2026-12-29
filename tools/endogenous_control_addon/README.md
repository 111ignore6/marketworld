# Optional owner-local endogenous ControlServer add-on (prototype)

This separate add-on is for frontend integration with the delivered Windows portable product. It **does not modify the existing package**, exact market runtime/source lock, researcher launch guards, old REST contracts, or the generic run registry. It is not included in the accepted portable ZIP until separately packaged and validated on Windows. Current tests exercise actual HTTP ASGI routing and a real short child process, not a new market run. The original delivered CLI remains the proven fallback.

## Start a combined local API server

Place this add-on's `owner_control_addon.py` outside the existing extracted package. Do not edit any of the package's existing files. Use the exact delivered runtime, not system Python. Example PowerShell, with paths adjusted:

```powershell
cd 'D:\MarketWorld-portable'
# Use the existing operator token (or generate a local one; never in a URL).
$env:MARKETWORLD_CONTROL_TOKEN = '<16+ printable non-space ASCII characters>'
.\endogenous-runtime\python.exe -I -B -X utf8 'D:\addon\owner_control_addon.py' `
  --package-root (Get-Location).Path `
  --control-root 'D:\MarketWorld-control' --port 8766 --supervise
```

The server binds only **127.0.0.1**, uses the existing mandatory operator bearer, and also checks direct loopback peer for the new routes. The old ControlServer API and optional old supervisor continue to work. Stop any other instance on the same port; do not run two old supervisors against the same control root. Omit `--supervise` for old manual registry mode. Existing default CORS behavior is unchanged: use a native frontend HTTP client or a carefully configured same-origin local proxy; no open cross-origin credential sharing.

All new API requests use `Authorization: Bearer <operator token>`. The participant bearer is not returned, accepted from this API, or passed to the arbitrary Agent's JSONL process. No server routes expose session paths, raw command manifest values, raw DB, raw traces, or generic owner artifact path downloads. The authenticated operator supplies a local regular Agent manifest path, not an arbitrary supervisor command. The bridge invokes one fixed hash-pinned delivered runner; the gateway still executes an explicitly trusted owner-declared command validated by that runner. Same-owner trust only, **not a hostile-process sandbox**.

## Frontend routes

Base: `/control/endogenous-sessions`

| Method/path | Meaning |
|---|---|
| GET base | List protected owner sessions (separate from `/control/runs`). |
| POST base | Asynchronous prepare; returns 202 and a session ID. |
| GET base/{id} | Read prepared identity, actual bounded progress and safe terminal status. |
| POST base/{id}/start | Start once with exact precommit and activation SHA256; returns 202. |
| POST base/{id}/stop | Request stop through the runner's committed atomic gate; returns 202, **not proof of completion of the stop**. |
| GET base/{id}/artifacts | Allowlisted status/result API references only. |
| GET base/{id}/result | Read the exact safe independently replayed result aggregate, only when verified. |

Prepare body, for example with the original product's `example-manifest` output file: 
```json
{"request_id":"my-trial-001","seed":123456789,"manifest_path":"D:\\MarketWorld\\example-agent.json"}
```

The manifest is read and canonicalized by the exact runner, snapshotted into a Windows owner/SYSTEM-protected index, and its SHA is bound to the frozen precommit. Input paths must be absolute local drive file paths, non-reparse, no UNC/mapped-network-disk/alternate-stream/traversal. Duplicate request ID and existing session are rejected. Use a unique new request for a new experiment. Poll GET until `state: "prepared"`; it returns exact `precommit_sha256` and `activation_sha256`.

Start and stop body:
```json
{"precommit_sha256":"<64 lowercase hex>","activation_sha256":"<64 lowercase hex>"}
```

Expected status envelope fields:

- `session_id`: opaque 32-hex ID; never use a filesystem path as an API ID.
- `state`: `preparing`, `prepared`, `starting`, `running`, `independent-replay-running`, `completed-unranked`, `stopped-retained`, `failed-retained`, `prepare-failed-retained`, `prepare-interrupted`, `interrupted-unverified`, or `unowned-active-observation`.
- `scope`: `owner-local-accelerated-unranked`, `actual_decision_budget_seconds`: 2, `ranking_eligible`/ `score_eligible`/ `selector_verified`: false.
- `seed`, `precommit_sha256`, `activation_sha256`: SHA values are null before verified preparation.
- `progress`: null until valid bounded owner progress exists. Includes `reported_phase`, `reported_completed_windows` (up to 720), `reported_completed_decisions` (up to 180), `reported_elapsed_ms`, phase/step timing and budget/resource diagnostics. This is trusted local operator progress, not independent completion evidence.
- `stop_requested`, `credential_cleanup_verified`, `actual_terminal_ack_verified`, `independent_actual_settlement_verified`, `result_available`: booleans. Only the completed state has independent settlement and ACK verified. `independent_result_sha256` present on independently completed session.

Poll at a modest interval (e.g. 2–5 seconds), not hundreds of requests per second. Successful state remains `completed-unranked` only after the original independent safe result hash, exact precommit/inventory/admission, actual ACK/720/180, protected completion gate and bearer cleanup are reconciled. The original primary result includes market liquidity, actual fee/cash/receipt-backed settlement and risk/mark/executable-exit distinctions; unsupported quantities may remain null. No independent arbitrary Agent selector proof, blind rank or remote-model performance qualification is claimed.

Errors: 401 missing/invalid bearer, 403 non-loopback peer, 404 unknown session, 409 stale/forged activation, duplicate, busy owner, unavailable or unverified evidence, 422 invalid request (redacted). Error details have controlled labels, never echo raw manifest paths. Returned status/result responses are no-store.

## Lifecycle and limitations

The generic RunRegistry is intentionally unchanged. Its resume/cancel/process exit behavior and recursive artifact manager would be wrong for this protected single-attempt owner mode. The add-on uses a separate owner-protected append/replace index and workspace lock, one active owner attempt at a time; legacy runs are independently controlled as before. The original runner owns the native suspended-child Job/resource limits and private cleanup. The bridge does not create another Job or bless process exit zero as completion.

A start issuance is persisted before spawning, and neither the add-on nor original runner retries it after an ambiguous crash. After restart, a terminal result may still be read if independently verified. A non-terminal previous attempt becomes an unowned active observation or interrupted/unverified; the server never claims a live PID from a stale record and never automatically restarts/adopts it. An orderly stop can still be requested with the exact activation if the runner reports a stoppable state. A prior unknown attempt blocks overlapping new owner work until it is confirmed terminal/cleaned. A hard termination may bypass cleanup; resolve locally rather than letting the API invent a completion or silently repeat the experiment.

Server shutdown requests an orderly native stop for any owned actual session and waits within a bounded time; if cleanup is unconfirmed, it does not hard-kill the original supervisor to bypass its own cleanup protocol. The runner's existing native Job, 1 GiB resource and wall limits remain authoritative. No changes to the economic model, 2-second accelerated deadline or prior research result.

Recommended separate native acceptance before product integration: extract the accepted ZIP, run this add-on with the exact runtime, exercise old health/runs routes and bearer auth; prepare a fresh owner manifest, reject forged/duplicate activation, start a real short paid Agent session, read actual progress, request stop through REST, verify native tree completion, protected bearer cleanup and absence of falsely published result. The full CLI market run is already verified separately; this prototype does not rerun it.

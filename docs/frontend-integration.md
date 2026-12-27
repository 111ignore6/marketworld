# Frontend Integration Contract

**Status:** implementation contract for the current single-run HTTP service. The existing participant and operator APIs serve one V10 run. `marketworld preview` adds a trusted local browser path to create and start one run, advance its simulation clock, and read its final metrics. Multi-run management, full historical reporting and remote deployment are not implemented.

## 1. Deployment and ownership

MarketWorld is a modular monolith with a separate frontend client. The frontend must not execute matching, accounting, valuation, scenario scheduling or scoring logic, and it must never write the SQLite database directly.

MarketWorld has two operator-facing single-run HTTP launch paths. `marketworld serve --database PATH` opens an existing supported V10 run; experiment creation remains a trusted CLI operation, and its optional operator API uses `MARKETWORLD_OPERATOR_TOKEN`. `marketworld preview --output PATH [--port PORT] [--codec CODEC]` starts a local browser control page and can create one run when the target is empty. It can reopen a database created through Preview, but it refuses to adopt an ordinary V10 database without Preview's durable local-control metadata. The Preview port defaults to `8000`; its codec defaults to `deflate` and accepts `zstd` or `lz4` as alternatives.

Both commands bind to `127.0.0.1` and use one Uvicorn worker. Preview prints the local page address and a separate one-time capability to the CLI, disables Uvicorn access logging, and holds a path-level Preview lock for the service lifetime. Once a run database exists, the V10 gateway also owns its exclusive writer lock. Keep SQLite as the run's sole authoritative store; do not start another writer for the same database. V8 remains a correctness reference.

FastAPI serves the runtime-generated OpenAPI schema at `GET /openapi.json`. `GET /api/v1/protocol` returns participant protocol version `1.1`. OpenAPI response schemas are the source for generated client types; the prose here documents operational rules and limits.

## 2. Implemented API planes

### System

| Method and path | Authentication | Success response |
|---|---|---|
| `GET /health` | none | `HealthResponse` |
| `GET /openapi.json` | none | FastAPI OpenAPI document |
| `GET /api/v1/protocol` | none | `ProtocolResponse` |

### Participant API — protocol 1.1

All participant paths are scoped to the exact `run_id` in the URL. They require a run-scoped Bearer token except for the public protocol descriptor.

| Method and path | Request | Success response |
|---|---|---|
| `GET /api/v1/runs/{run_id}/observation` | none | `ParticipantObservation`: run status/tick/revision, public instrument snapshots, caller's account |
| `GET /api/v1/runs/{run_id}/fills` | query: `sequence` (default 1), `trade_index` (default 0), `limit` (default 128, range 1–256) | `FillPage`: caller-only fills and inclusive next cursor |
| `POST /api/v1/runs/{run_id}/orders` | `SubmitOrderBody` and required `Idempotency-Key` header | participant-scoped `ActionReceiptResponse` |
| `GET /api/v1/runs/{run_id}/orders/{order_id}` | none | caller-owned `OwnOrderObservation` |
| `POST /api/v1/runs/{run_id}/orders/{order_id}/cancel` | optional `expected_revision` body and required `Idempotency-Key` header | participant-scoped `ActionReceiptResponse` |
| `GET /api/v1/runs/{run_id}/receipts/{action_id}` | none | participant-scoped `ActionReceiptResponse` for that participant's action |

`SubmitOrderBody` requires `order_id`, `instrument_id`, `side` (`buy` or `sell`), positive integer `price_ticks` and `quantity`; `expected_revision` is optional. Unknown body fields are rejected. Cancel requests use `{}` when no revision precondition is supplied.

An action receipt's `trades` list is a participant view. Each item contains `trade_id`, `instrument_id`, the caller's `side`, the caller's `order_id`, `price_ticks`, `quantity`, and `executed_at`. It omits `buyer_id`, `seller_id`, `buy_order_id`, and `sell_order_id`. The durable SQLite timeline and hash chain continue to store and verify the complete internal trade. `fills()` returns the same caller-side fields with the timeline cursor. A later fill of a resting order appears in `fills()` even when the original resting-order action receipt had no trade.

`trade_id` is currently a global increasing ordinal per instrument. Fill cursors `(sequence, trade_index)` are coordinates in the run-wide durable timeline. Neither is a participant-private counter; gaps may reveal approximate all-market activity. The API preserves them so a participant can correlate stable trade records across action receipts and fill pages. Do not describe these identifiers or cursors as hiding market-wide activity metadata.

Although the route prefix remains `/api/v1`, protocol version `1.1` is a breaking response change from the prior `1.0` payload: trade views remove buyer/seller identities and both order IDs, and rejected receipt messages are generalized. Check `GET /api/v1/protocol` and its `protocol_version` before sending actions. Clients that consumed the removed fields or exact rejection messages must migrate; the service does not expose a `1.0` compatibility view.

Successfully accepted order IDs are globally unique within a run and remain reserved after cancellation or fill. A duplicate-ID attempt yields a rejected receipt with distinguishable `accepted`/`error_code` fields, so a participant who guesses an accepted ID can probe whether it was previously used. This Preview does not eliminate that oracle. Client integrations should generate stable, unguessable IDs using UUIDv4 or another opaque identifier with at least 128 bits of randomness and persist them with their logical actions for retries; avoid sequential IDs.

Treat demo bundles, SQLite databases and evidence files as operator-private. They include the full scenario inputs and durable market evidence and must not be shared directly with competing participants. Participant-facing views omit counterpart identities and order IDs, but global trade IDs and timeline cursors can still reveal approximate market-wide activity.

Rejected action receipts return the stable `error_code` and the fixed public message `Action was rejected`; they do not expose the internal rejection text. The complete internal receipt remains in durable evidence. Request-level `422 invalid_action` errors use the fixed detail `Invalid action`, without returning the underlying `ValueError` text.

Participant writes are durable before an HTTP success receipt is returned. Repeating the same payload with the same idempotency key returns the original receipt. Reusing a key with a different payload returns HTTP 409 (`idempotency_conflict`). The server never automatically retries a write after a timeout. A client that cannot tell whether a write committed must retry the identical action with the same key.

### Single-run Operator API (`marketworld serve`)

| Method and path | Request | Success response |
|---|---|---|
| `GET /api/v1/operator/run` | none | `OperatorStatusResponse` with lifecycle state, tick, checkpoint and admission diagnostics |
| `POST /api/v1/operator/advance` | `AdvanceBody`: `until_tick`, optional `max_events` (default 1000, max 10000) | `AdvanceResult` |
| `POST /api/v1/operator/pause` | none | `{ "status": "paused" }` |
| `POST /api/v1/operator/resume` | none | `{ "status": "running" }` |
| `GET /api/v1/operator/evaluation/{participant_id}` | none | `EvaluationResponse` with independent metrics |
| `POST /api/v1/operator/checkpoint` | none | checkpoint sequence |
| `POST /api/v1/operator/seal` | none | verified seal/catalog summary |

Every operator operation uses a separate operator Bearer token. Set `MARKETWORLD_OPERATOR_TOKEN` for `marketworld serve`; it must be 32–512 characters. Operator paths remain present in OpenAPI when disabled, so generated types do not depend on a secret-bearing process environment. If no token is configured, requests return HTTP 404 with `operator_api_disabled`; if configured, a missing or invalid token returns HTTP 401 with `operator_authentication_required`. Do not put this long-lived token in JavaScript, source maps, browser local storage, or a frontend build artifact.

With `marketworld serve --database PATH`, a trusted operator creates a V10 run first, then starts the service against that existing database. The Bearer-protected operator API can pause and resume it and advance its clock; advancing through the configured duration moves `running → completed`. A run can also end in `failed` after a durable failure record. Restarting `serve` reconstructs the same run from durable evidence before serving requests.

With `marketworld preview --output PATH`, the browser submits one `InitManifest` and participant tokens to create and start the run (`running`). Preview advances the deterministic clock and returns current status; once complete, the UI reads participant metrics. Creation uses the manifest's `run_id` as its idempotency key and stores request/token digests with the run in SQLite. The browser receives participant tokens from its own create request; the page keeps pending retry data and displayed tokens in memory, while the database retains only token hashes. Retrying the identical request can recover a lost response while the page remains open. Reloading or closing the page discards those in-memory tokens, which cannot be reconstructed from the stored hashes.

In either path, participant actions use the same in-process V10 gateway and SQLite writer as the run's simulation state. The gateway has a bounded FIFO admission worker; its run transitions serialize with participant writes. A stale writer, storage uncertainty or failed recovery returns 503 and requires an operator restart/recovery. Preview's separate path lock prevents a second Preview service from claiming the same target during startup or creation. The service does not provide a multi-run registry or remote scheduling.

### Local browser Preview

The Preview UI is served by the same-origin FastAPI application at the URL printed by `marketworld preview` (by default `http://127.0.0.1:8000/local`). It creates and controls one local run; it does not expose the long-lived operator Bearer credential to the browser.

```bash
marketworld preview --output runtime/local-preview.sqlite3
```

Open the printed page, paste the one-time capability, edit the manifest if needed, and select **Create and start**. Copy the returned participant tokens to trusted local Agents. Use **Refresh status/results** to read current state and metrics, or set a target tick and select **Advance simulation clock**; the page refreshes status after advancing and reads results after completion.

| Method and path | Request | Success response |
|---|---|---|
| `GET /local` | none | Minimal same-origin control page with CSP and no-store headers |
| `POST /api/v1/local/session` | JSON one-time capability and exchange ID | Short-lived HttpOnly/SameSite Strict cookie plus CSRF token |
| `GET /api/v1/local/session` | Existing local session cookie | Rotated CSRF token for recovering a refreshed page |
| `POST /api/v1/local/runs` | `InitManifest`, participant tokens, CSRF header and matching `Idempotency-Key` | Run ID, state and the participant tokens from that same request |
| `GET /api/v1/local/runs/current` | local session cookie | Allowlisted current-run status |
| `POST /api/v1/local/runs/current/advance` | Strict JSON `{ "until_tick", "max_events" }` and CSRF header | Updated allowlisted run status |
| `GET /api/v1/local/runs/current/results` | local session cookie | Allowlisted participant results |

The CLI prints the one-time bootstrap capability separately from the page URL. The operator pastes it into the page; no route accepts credentials in a URL or query string. Bootstrap exchange creates a two-hour in-memory local session in an HttpOnly, SameSite Strict cookie. On page refresh, `GET /api/v1/local/session` recovers a valid cookie session and rotates its CSRF token; the old CSRF token then fails. After the session expires, restart Preview and use its newly printed capability; a process restart also requires its fresh capability. Mutating local-control requests require exact same-origin validation and a CSRF header. The router checks the configured `127.0.0.1:<port>` Host, ignores forwarded headers, adds no CORS policy and returns no-store responses.

Participant tokens are generated by the browser's cryptographic random-number generator and displayed through text-only DOM output. Participant credentials use the run-scoped Bearer API described above. The local session grants control over the single Preview run; it does not create user accounts, role separation or an OS/process sandbox for Agents. Preview is intended only for a trusted local operator and trusted local Agents.

## 3. Error envelope

Documented HTTP errors have a JSON envelope:

```json
{"detail":"human-readable explanation","code":"stable_machine_code"}
```

Participant and `serve` operator schema errors use `code: "request_validation_error"` and a `detail` array of `{loc, message, type}`. Local Preview control routes parse bounded JSON separately and return a fixed `invalid_request` envelope without echoing field values. The response does not echo request bodies or bearer credentials. Unexpected server errors use HTTP 500 / `internal_error` with generic detail; storage failures use HTTP 503 / `run_storage_unavailable`. Common domain codes include `participant_authentication_required`, `participant_authentication_failed`, `participant_scope_denied`, `run_not_found`, `receipt_not_found`, `live_order_not_found`, `idempotency_conflict`, `run_state_conflict`, `operator_api_disabled`, `operator_authentication_required`, `action_queue_full`, and `evaluation_unavailable`.

OpenAPI documents the success response model and the common `ApiError` schema for each route. Clients should branch on HTTP status and `code`, not parse English `detail` strings.

## 4. Frontend behavior and type generation

Use the generated FastAPI OpenAPI document as the only source of TypeScript request/response types. Generate from `marketworld preview` when the client also needs the local-control schemas; `marketworld serve` does not mount those routes. [`openapi-typescript`](https://openapi-ts.dev/cli) generates runtime-free types from an OpenAPI file. Pin an exact generator version in the frontend project's package manifest. Version 7.13.0 was verified against the generated OpenAPI document in a temporary Windows directory; no frontend dependency or generated artifact is committed in this backend-only Preview.

```bash
npm install --save-dev --save-exact openapi-typescript@7.13.0
npx openapi-typescript http://127.0.0.1:8000/openapi.json --output src/generated/marketworld-api.d.ts
```

The verified output includes the participant observation/fill/receipt schemas, the `serve` operator paths, and the Preview local-control request/response schemas. Regenerate types when the backend OpenAPI changes; do not hand-maintain duplicate interfaces. This generator emits types, not an HTTP client. Put HTTP/auth handling in one typed client layer, not in UI components.

There is no SSE or WebSocket endpoint. `marketworld serve` operators can poll `GET /api/v1/operator/run`; the Preview page reads `GET /api/v1/local/runs/current` when refreshed and after each clock advance. Entrants use the participant observation and fill cursor. Keep one request in flight per view, use a bounded interval with backoff on transient errors, and stop polling when the run is terminal or the API returns a non-retryable authorization/not-found error. Use the fills cursor instead of repeatedly downloading trade history. Large timelines, database files and archives are not exposed through a read/report API.

Preview has a narrowly scoped local browser session with same-origin and CSRF checks; `marketworld serve` retains its separate operator Bearer token and does not provide browser login. Neither path has user accounts, role management or a remote-origin policy. Both CLI commands bind to loopback. Do not expose them as remote services; remote deployment needs a separate authentication design, origin validation, TLS termination and operator authorization.

## 5. Multi-run operator host

The separately launched control host now supports real independent run
registration, lifecycle, resources, evidence and scores. It does not extend
the single-run Preview browser cookie. See [economic control](economic-control-v1.md)
and [control plane](CONTROL-PLANE.md). Windows portable `ControlServer.cmd`
is the operator API entry point; `Terminal.cmd` opens the same loopback host at
`/terminal` after bind. The operator token is printed in the console and manually
pasted into the local UI; it never appears in a URL or persistent browser storage.
The fixed public frontend assets hold no run data or credentials. OpenAPI from its
actual host is authoritative.
The backend also retains [the generated control schema](control-openapi-v1.json)
for offline frontend type generation; regenerate it on route changes.

| Operator path (under `/control/runs`) | Use |
|---|---|
| `POST /economic` | Typed economic settings, idempotent request ID; no arbitrary command |
| `POST /batches` | Register trusted local private batch plan |
| `POST /economic-matrix` | Register a bounded disjoint group from a frozen private matrix plan |
| `GET /{id}/economic-matrix-status` | Poll worker-reported coverage (not independently scored yet) |
| `POST /economic-matrix/evaluate` | Explicit terminal groups; independent five-dimension aggregate with missing/invalid counts |
| `GET /`, `GET /summary` | Select runs and aggregate lifecycle counts |
| `GET /{id}`, `GET /{id}/resources` | Poll active state and sample-based resources |
| `GET /{id}/events` | Read bounded registry events |
| `GET /{id}/economic-session` | Active scoped no-store participant handoff, not operator token |
| `GET /{id}/economic-market` | Optional intraday latest public quote cohort; bounded cursor, no-store |
| `GET /{id}/economic-progress` | Actual committed history, market and decision counts; sampled, no-store |
| `GET /{id}/economic-series` | Actual public prehistory bars or paged intraday quote samples; no-store |
| `POST /{id}/actions` | Guarded lifecycle action; typed economic and matrix operators can only cancel |
| `GET /{id}/economic-evaluation` | Read independently replayed formal-only result; only terminal completed runs |
| `GET /{id}/batch-status`, `/batch-evaluation` | Batch progress and verified independent completed scores |
| `GET /{id}/artifacts`, `/artifacts/{name}` | Manifest and verified retained artifact download |

Do not poll the independent economic evaluation endpoint every few seconds:
it intentionally reconstructs evidence and can be expensive. Poll metadata
and resources while running, then request evaluation once after completion;
cache by report/database digest and refresh only on explicit operator request.
Display failed/cancelled/incomplete runs as such, never as a zero return or
ranked score. Keep worker-reported resource/timing samples separate from
independently verified economic metrics. The optional live intraday market feed is available with the explicit
five-second tape mode; its separate real-hour acceptance is not implied
by the fast-forward standard scope. Do not expose private plan paths, tokens, or operator
credentials to browser participants.

The paged series accepts `symbol`, explicit `basis=prehistory-traded|intraday-quotes`,
`after` ordinal cursor (0 starts), and `limit` (1–128). The 120 predecessor
sessions expose actual nullable OHLCV; reference history is deliberately
unsupported. Intraday is an actual pre-entrant sampled quote series, not
period candles: OHLC and volume in each quote are run-lifetime counters,
and a null last-trade tick means no observed trade. Ordinary unpaced mode
has no formal quote tape. Follow `next_cursor` for catch-up; stop when
`has_more` is false. A terminal `report-digest-matched` result means the
returned artifact matches the reported digest, not a separate independent
financial score. Missing/unavailable data is never fabricated.

The [progress contract](economic-progress-v1.md) is typed-worker-only sampled
diagnostics. Registry state remains authoritative. Null counts indicate no
admitted sample; do not impute values. A completed matching schedule or
`report_written` is not an independent score, and stale samples must be shown
as stale rather than live.

## 6. Not implemented

The following are future capabilities, not hidden behind placeholder endpoints:

- scenario CRUD/validation through an API;
- standalone participant registration and credential issue/revocation APIs (Preview accepts initial participants and tokens as part of run creation);
- user accounts, role management, general browser-session management, remote access policy and audit log;
- SSE/WebSocket events, public leaderboard or certified cross-run ranking.

The Preview session still controls one local run only; the separate control host is not user/role management or an Agent sandbox. Batch trials are isolated local workspaces and remain trusted local processes; they are not an OS security sandbox for untrusted entrants.

## 7. Frontend boundary

- Keep the existing `/api/v1/runs/{run_id}/...` participant contract separate from operator routes.
- Do not use participant credentials for local operator actions or expose either credential to unrelated participants. Never provide the Preview bootstrap capability or local session to an Agent.
- The frontend may display backend-committed state only; matching, ledger settlement, scenario execution and metrics remain backend-owned.
- Treat the manifest, engine version, metric version and evidence digest as the identity of an immutable experiment result.
- Use bounded pagination/cursors for history when a read/report API is added; never return an entire database on each status poll.

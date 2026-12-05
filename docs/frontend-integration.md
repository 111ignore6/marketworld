# Frontend Integration Contract

**Status:** implementation contract for the current single-run HTTP service. The participant and operator paths below are implemented for a run initialized by a trusted operator. The frontend cannot create or start an experiment through HTTP; the multi-run control plane and full historical read/report plane are also not implemented.

## 1. Deployment and ownership

MarketWorld is a modular monolith with a separate frontend client. The frontend must not execute matching, accounting, valuation, scenario scheduling or scoring logic, and it must never write the SQLite database directly.

The Preview work is isolated on `work/backend-preview`, based on the current `work/storage-next` head plus this branch's integration contract. V10 is the normal CLI/HTTP backend; V8 remains a correctness reference. The service opens one V10 database, recovers one run, and owns one writer process. The `marketworld serve` command binds to `127.0.0.1` and uses one worker. Do not start a second writer or use multiple Uvicorn workers against the same database.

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

### Single-run Operator API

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

The current lifecycle is single-run: a trusted operator runs `marketworld init`, which creates and starts the run (`running`), then starts `marketworld serve` against that database. The operator can move `running → paused → running`; advancing through the configured duration moves `running → completed`. A run can also end in `failed` after a durable failure record. There is no HTTP create/start/cancel/resume-after-process-failure control-plane endpoint. Restarting the service reconstructs the same run from durable evidence before serving requests. Initialization returns participant tokens once; a browser-facing creator would need an explicit credential handoff and retry design before this boundary changes.

Writes go through one in-process V10 gateway and a bounded FIFO admission worker; operator transitions are serialized with gateway writes. A stale writer, storage uncertainty or failed recovery returns 503 and requires an operator restart/recovery. The service does not provide a multi-run registry, remote scheduling or cross-process lease.

## 3. Error envelope

Documented HTTP errors have a JSON envelope:

```json
{"detail":"human-readable explanation","code":"stable_machine_code"}
```

Request-schema errors use `code: "request_validation_error"` and a `detail` array of `{loc, message, type}`. The response does not echo request bodies or bearer credentials. Unexpected server errors use HTTP 500 / `internal_error` with generic detail; storage failures use HTTP 503 / `run_storage_unavailable`. Common domain codes include `participant_authentication_required`, `participant_authentication_failed`, `participant_scope_denied`, `run_not_found`, `receipt_not_found`, `live_order_not_found`, `idempotency_conflict`, `run_state_conflict`, `operator_api_disabled`, `operator_authentication_required`, `action_queue_full`, and `evaluation_unavailable`.

OpenAPI documents the success response model and the common `ApiError` schema for each route. Clients should branch on HTTP status and `code`, not parse English `detail` strings.

## 4. Frontend behavior and type generation

Use the generated FastAPI OpenAPI document as the only source of TypeScript request/response types. [`openapi-typescript`](https://openapi-ts.dev/cli) generates runtime-free types from an OpenAPI file. Pin an exact generator version in the frontend project's package manifest. Version 7.13.0 was verified against this branch's generated OpenAPI document in a temporary Windows directory; no frontend dependency or generated artifact is committed in this backend-only Preview.

```bash
npm install --save-dev --save-exact openapi-typescript@7.13.0
npx openapi-typescript http://127.0.0.1:8000/openapi.json --output src/generated/marketworld-api.d.ts
```

The verified output includes the participant observation/fill/receipt schemas and operator request/response paths. Regenerate types when the backend OpenAPI changes; do not hand-maintain duplicate interfaces. This generator emits types, not an HTTP client. Put HTTP/auth handling in one typed client layer, not in UI components.

There is no SSE or WebSocket endpoint. Poll `GET /api/v1/operator/run` for operator status and the participant observation/fill cursor for entrant views. Keep one request in flight per view, use a bounded interval with backoff on transient errors, and stop polling when the run is terminal or the API returns a non-retryable authorization/not-found error. Use the fills cursor instead of repeatedly downloading trade history. Large timelines, database files and archives are not exposed through a read/report API.

The API has no browser login, session cookies, role management, CSRF policy or remote-origin allowlist. The supported CLI service binds to loopback. A frontend must not obtain the operator secret by embedding it in browser code. A local same-origin backend-for-frontend or explicit short-lived local session flow can be designed later; neither is implemented now. Remote deployment must add authentication/session handling, origin validation, TLS termination and operator authorization before exposing operator routes.

## 5. Not implemented

The following are future capabilities, not hidden behind placeholder endpoints:

- multi-run creation, listing, inspection, archival and durable Run Registry;
- scenario CRUD/validation through an API;
- participant registration and credential issue/revocation through an API;
- batch-plan submission, progress, cancellation or recovery through an API;
- paginated run-event history, report/artifact catalog and downloads;
- user accounts, browser sessions, remote access policy and audit log;
- SSE/WebSocket events, public leaderboard or certified cross-run ranking.

Existing CLI and batch modules do not imply these service APIs exist. Batch trials are isolated local workspaces and remain trusted local processes; they are not an OS security sandbox for untrusted entrants.

## 6. Frontend boundary

- Keep the existing `/api/v1/runs/{run_id}/...` participant contract separate from operator routes.
- Do not use participant credentials for operator actions or expose either credential to unrelated participants.
- The frontend may display backend-committed state only; matching, ledger settlement, scenario execution and metrics remain backend-owned.
- Treat the manifest, engine version, metric version and evidence digest as the identity of an immutable experiment result.
- Use bounded pagination/cursors for history when a read/report API is added; never return an entire database on each status poll.

# Frontend Integration Contract and Extension Plan

**Status:** architecture note; this document records the current API surface and the proposed extension boundary. Proposed endpoints below are not implemented and must not be treated as available routes.

## 1. Current position

MarketWorld is a modular monolith. The frontend should be a separate client of the backend, not embedded into the market engine or allowed to mutate domain objects directly.

The current development branch is `work/storage-next`; the isolated backend-preview branch is based on the same commit. No frontend application currently exists in the repository root.

The current FastAPI service exposes a versioned participant API and a small single-run operator API. FastAPI publishes its OpenAPI schema at `/openapi.json`. The protocol descriptor is `GET /api/v1/protocol`.

The current service is intentionally single-run, loopback-bound, one process/one worker. It is not yet a multi-user control plane or a remote experiment-management service.

## 2. Implemented HTTP surface

### System

- `GET /health`
- `GET /openapi.json` (FastAPI-generated schema)

### Participant API — version 1.0

- `GET /api/v1/protocol`
- `GET /api/v1/runs/{run_id}/observation`
- `GET /api/v1/runs/{run_id}/fills`
- `POST /api/v1/runs/{run_id}/orders`
- `GET /api/v1/runs/{run_id}/orders/{order_id}`
- `POST /api/v1/runs/{run_id}/orders/{order_id}/cancel`
- `GET /api/v1/runs/{run_id}/receipts/{action_id}`

Participant operations use run-scoped bearer credentials. Mutating actions require an `Idempotency-Key`. The Python reference SDK is documented in [entrant-sdk.md](entrant-sdk.md). These routes are intended for participant systems and should remain stable within protocol v1.

### Operator API — implemented but limited to one active service/run

- `GET /api/v1/operator/run`
- `POST /api/v1/operator/advance`
- `POST /api/v1/operator/pause`
- `POST /api/v1/operator/resume`
- `GET /api/v1/operator/evaluation/{participant_id}`
- `POST /api/v1/operator/seal`
- `POST /api/v1/operator/checkpoint`

Operator routes require a separate operator bearer token. They are disabled when the operator token is not configured. The current service does not provide browser login, user/role management, or multi-tenant authorization.

## 3. What the frontend can build today

A first local operator console can be built against the existing routes for a single initialized run:

- service health and protocol version;
- run status, logical tick and pending events;
- pause/resume and bounded time advancement;
- participant evaluation after completion;
- checkpoint and seal actions;
- participant-facing observation, own orders, fills and receipts where a participant token is explicitly supplied.

The UI must treat the backend as the source of truth. It must not reproduce matching, accounting, valuation, scenario scheduling, or scoring logic in TypeScript.

The current API has no WebSocket or Server-Sent Events stream. A first console should use bounded polling with backoff and stop polling on terminal/error states. Do not build a fake real-time stream in the frontend.

## 4. Missing capabilities before a full product frontend

The following are not currently implemented as frontend-facing backend capabilities:

1. Create, list, inspect and archive multiple runs through one service.
2. Manage scenario manifests and validate them before run creation.
3. Create/revoke participant credentials and inspect participant registrations.
4. Submit, monitor, cancel and resume batch experiment plans through an API.
5. Retrieve structured run events, logs, progress and artifact metadata.
6. Browse historical experiment results and compare runs.
7. User accounts, roles, sessions, remote access policy and audit log.
8. Push updates (SSE/WebSocket); the current service only supports request/response.
9. Public leaderboard, cohort normalization policy and certified report export.

The CLI and existing batch modules provide some underlying capabilities, but that does not mean the capabilities are exposed through a stable service API.

## 5. Recommended extension boundary

Keep three API domains separate:

- **Participant plane:** existing `/api/v1/runs/{run_id}/...`; participant-scoped permissions and idempotent writes.
- **Control plane:** future run, scenario, participant, batch and artifact management. This is an operator-facing API, not a widening of participant permissions.
- **Read/report plane:** future paginated event summaries, metrics, comparisons and downloadable artifacts. Large evidence payloads should not be embedded in frequent status responses.

A provisional control-plane route family could be `/api/v1/control/...`, but route names and schemas must be finalized only after the multi-run lifecycle and authorization model are designed. Do not add endpoints that merely wrap internal Python objects.

### Proposed minimum control-plane capabilities

- capability/version discovery;
- create and validate a run from an immutable manifest;
- list/get run summaries with stable pagination;
- start, pause, resume and cancel with explicit state-transition rules;
- retrieve run progress and a cursor-based event feed;
- list participants and issue/revoke scoped credentials;
- launch and inspect batch plans;
- list reports/artifacts and retrieve their metadata.

Every mutating operation needs an idempotency and concurrency policy. Every response should have a documented Pydantic schema and stable machine-readable error code. Run state transitions must remain owned by the backend orchestrator.

## 6. Frontend integration rules

1. Generate TypeScript types from the backend OpenAPI schema (for example, with `openapi-typescript`). Do not hand-maintain duplicate API interfaces.
2. Keep API calls in a typed client layer; components should not construct URLs or auth headers independently.
3. Keep participant and operator credentials separate. Never embed server-side secrets in the frontend bundle, source maps, repository, or report artifacts.
4. For local development, bind the service to loopback. For remote deployment, add an explicit session/authentication boundary and origin/CSRF policy before exposing operator actions.
5. Use stable run IDs, event cursors and pagination. Avoid loading full timelines or archives into the browser.
6. Treat reports as immutable artifacts tied to a run manifest, engine version, metric version and evidence digest.
7. The frontend may display provisional progress, but only backend-committed state can be presented as durable.

## 7. Recommended delivery order

1. Finish the single-run backend demo and document its exact API contract.
2. Add a thin local operator console against the existing operator routes only.
3. Implement the multi-run control plane and durable run registry.
4. Add batch lifecycle APIs, progress/event cursors and artifact metadata.
5. Add authentication/session management and remote deployment controls.
6. Add SSE only when polling is demonstrably insufficient.
7. Add historical comparison and leaderboard APIs after scenario and scoring policies are calibrated.

This order lets a frontend developer start useful work early without forcing the backend to pretend that multi-run scheduling, remote identity, sandboxing or leaderboard services already exist.

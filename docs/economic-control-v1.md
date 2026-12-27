# Typed economic operator control

The existing authenticated control host can register and supervise a real
economic trial without the frontend constructing an arbitrary command string.
The typed endpoint `POST /control/runs/economic` accepts a request ID, optional
label and a strict settings object. For example:

```json
{
  "request_id": "engineering-window-01",
  "label": "Continuous economic smoke",
  "settings": {
    "seed": 42,
    "profile": "phase4",
    "scenario": "information_noise",
    "entrant": "http",
    "history_mode": "continuous-v1",
    "maker_policy": "inventory-v1",
    "liquidity_profile": "notional-v1",
    "public_information_http": true,
    "public_statements_http": true
  }
}
```

The normal supervisor owns the worker, its private workspace and sampled
resource limits. The operator receives the ordinary run ID, can inspect
health/resources and cancel using the existing lifecycle routes. Typed
economic runs reject pause/resume because pausing an externally timed
participant could change a fixed decision deadline. Use a new run for a
different timing or world configuration. The worker reports failure with no
score if a committed limit or deadline is missed.

For `entrant: "http"`, the operator fetches the active handoff from
`GET /control/runs/{run_id}/economic-session`: a loopback URL and run-specific
participant credential. It is not a trading administrator credential. The
endpoint uses the control host's operator authentication and a no-store
response; the private handoff file is excluded from ordinary artifact
collection/download and the worker removes it on ordinary exit.

`GET /control/runs/{run_id}/economic-evaluation` is the independently
replayed result for a completed economic run. It checks operator settings,
public projection, actual ledger action counts, continuous prehistory
boundary and retained bars when applicable, formal-only equity metrics,
terminal liquidation, and SHA-256 before/after read-only verification.
If financial statements were enabled, their released projection is
independently regenerated and checked. Worker-reported timing and storage
are explicitly labeled and are not independently measured by this endpoint.
The legacy generic equity evaluator rejects typed economic runs rather than
silently including historical equity samples or misleading the frontend.

This is local operator control, not a remote hosted competition gateway,
multi-tenant sandbox, or a finalized frontend.

## Explicit network accounting v2

The optional typed `world_model` field selects
`economic-network-accounting-v2`; omit it for the default v1. The independent
evaluation response adds an optional `world_model` and safe
`network_accounting` aggregate only for the explicit v2 setting. It
regenerates actual settlement and the T+2 v2 statement ledger, verifies the
retained private ledger bytes and the formal security-exchange score, and
refuses a different/tampered ledger. The raw private network ledger is not
listed or downloadable as an ordinary artifact, including through the
operator API. See [network accounting v2](network-accounting-v2.md) for the
finite model and its limitations. The v1 request, persisted config and
evaluation response shape are unchanged.

The optional `paced-intraday` timing mode exposes
`GET /control/runs/{run_id}/economic-market?after_window=N` as a typed
authenticated no-store latest public quote cohort. Live or failed runs
are diagnostic only; a completed snapshot is bound to the committed
report tape digest and final cohort, while
`GET /economic-evaluation` is the full independent semantic replay.
Intraday evaluation includes explicit market (720) and decision (180)
window counts and a checked public tape digest, including when explicitly
combined with network-v2. The original six-window result omits these
intraday-only fields. See [intraday mode](economic-intraday-v1.md).

## Live artifact collection

An active economic worker owns a mutable SQLite database, sidecars and live
quote tape. Collecting the active workspace returns a diagnostic
`snapshot_scope: active-stable-files-only` manifest with a count of deferred
mutable/vanishing/temporarily locked entries. It is not terminal score
evidence. Active mutable files cannot be downloaded as stable artifacts;
poll the dedicated market feed or resource API instead. Persistent access
errors still fail collection. Once the worker stops, recollect the terminal
workspace and verify its complete manifest; missing, changed or unreadable
terminal files are never waived. Private handoff and raw network truth remain
excluded in both states.

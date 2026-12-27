# Local HTTP entrant transport

The operator can explicitly start an economic trial with a real HTTP entrant
instead of launching a local JSONL command. Both use the same decision model,
matching engine, timing policy, durable ledger and independent recovery. A
separate local HTTP participant can be any implementation able to poll and
submit JSON. It cannot directly mutate the exchange or bypass a complete
decision deadline.

On Windows extracted package:

```powershell
.\economic.cmd --profile phase4 --output experiment-http --history-mode continuous-v1 --maker-policy inventory-v1 --liquidity-profile notional-v1 --public-info-http --timing-mode budgeted --decision-timeout 10 --http-entrant-session operator-session.json
```

In another local terminal:

```powershell
.\runtime\python.exe -I -S .\entrants\economic_http_entrant.py --session operator-session.json --strategy equal-weight --check-information
```

The operator creates a **new** private session file outside the run directory.
It contains a loopback URL and run-scoped entrant credential; do not share it
with untrusted processes or publish it. The sample authenticates to POST
`/ready`, then polls GET `/window` and sends one POST `/decision` with matching
protocol, round and revision. Requests use Authorization Bearer header.
A future or stale decision is rejected; duplicate identical receipt while
pending does not cause a second action, and a conflicting decision is rejected.
The operator waits for readiness before the timing anchor, bounded by the
explicit readiness timeout (default 30 seconds). 204 means no currently
available decision; missed readiness/deadline or incomplete execution produces
failure evidence rather than an empty or successful score.

The read-only information endpoint is separately authenticated and optional.
Its current URL/token and release ordinal are sent only in the public decision
request, not stored in the report. The sample queries it every round and checks
the visible release. Both listeners are loopback only, not TLS or an OS sandbox;
the credential is scoped to one run and becomes unusable when the listener
closes. External processes are responsible for their own lifecycle. No side
channel can submit unrestricted orders, and no database transaction is held
while waiting for an HTTP decision.

Actual integrated Linux acceptance: five firms, ten background participants,
120 continuous historical daily sessions, 180 formal windows, notional-v1,
budgeted 10s, separate standard-library equal-weight process connecting over
actual HTTP and checking the information endpoint. The single independently
recovered V14 database retained 544,768 bytes; 8,314 durable submitted/cancelled
actions across history and formal phase, 135 accepted entrant actions; 3,191
historical actions, 176 historical fills and 424 no-trade bars. The catalog
published 300 windows and 4,947 records. Wall 13.82s, formal processing 8.20s
and completed decision waits 4.88s; sampled peak workspace 6,129,487 bytes.
This is one bounded real acceptance, not a real-model contest and not full
360-second or 3600-second paced certification.

An additional actual CLI acceptance used the original Phase 4 minimum of
12 firms, 50 background participants, 120 continuous predecessor days and
180 formal windows. The operator and separately launched external HTTP entrant
both exited normally. All 303 entrant actions were accepted; total durable
submit/cancel count was 31,545 (12,484 historical), with 2,157 actual
historical fills. The single verified database retained 1,953,792 bytes,
sampled peak workspace 22,463,611 bytes and sampled peak RSS 83,951,616 bytes.
The run took 51.41 seconds including 9.55 seconds preformal setup, 23.80 seconds
formal execution, 0.85 seconds terminal finalization and 17.20 seconds
sealing/independent replay. Public catalog held 8,930 records and 300 windows.
See the [retained public evidence](economic-http-phase4-cli-2026-12-27.json).
This is a bounded-budget, not a real-time paced, sample.

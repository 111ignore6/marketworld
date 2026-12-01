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

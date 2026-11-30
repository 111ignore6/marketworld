# Backend architecture review

Review baseline: `work/clean-foundation` at the first green CI revision containing the initial equity-curve evaluator.

This document is a backend engineering plan. The operator UI is deliberately outside the current implementation scope.

## 1. Current architecture

MarketWorld is appropriately structured as a modular monolith. The existing package boundaries are useful and should be preserved:

- `simulation`: logical time and stable event ordering.
- `market`: instrument constraints, order books, exchange, shared portfolio ledger, fees and settlement.
- `participants`: run-scoped identity, permissions, observations, actions, idempotency and receipts.
- `runs`: experiment lifecycle and orchestration.
- `scenarios`: seeded random streams; typed, durable scenario definitions are still pending.
- `storage`: SQLite schema, WAL transactions, timeline, normalized fills and replay.
- `evaluation`: initial equity-curve metrics; portfolio valuation and scheduled equity capture are not yet connected.
- `api` and `cli`: external participant protocol and local operator controls.

Do not split these packages into network services without measured throughput or deployment requirements. A single-writer SQLite deployment is a reasonable first operating model.

## 2. Findings that affect correctness or scale

### 2.1 Scenario callbacks are not durable

`ExperimentRun.schedule_event` accepts Python callables. A callable closure cannot be reconstructed from the persisted run configuration or timeline. The run manager does not currently persist a typed event definition or pending-event queue.

This is acceptable for isolated unit tests, but it is not a production scenario contract. A persisted experiment must never depend on an in-memory closure for an event that can affect its result.

**Required direction:** replace production scheduling with immutable event records containing an event ID, event type, schema version, logical tick, stable sequence, and canonical payload. Dispatch them through a versioned handler registry. Persist both the event definition and its execution evidence. Keep arbitrary callback scheduling test-only or explicitly non-durable.

### 2.2 Action mutation currently precedes durable recording

The participant service executes an action against the in-memory run and then calls `SQLiteStore.record_action`. The database transaction atomically stores the timeline event, receipt, and normalized fills, but it does not include the in-memory market mutation.

A process crash before the database commit loses the unrecorded in-memory mutation. A storage failure after mutation can leave the current process with state that has no corresponding durable action record.

**Required direction:** move to a plan-record-apply command boundary:

1. Validate and calculate an immutable action plan without mutating authoritative state.
2. In one SQLite transaction, resolve the idempotency key and append the accepted/rejected command, receipt, and fills.
3. After commit, apply the committed event to in-memory state.
4. On restart, rebuild by applying committed events. If the process stops after commit but before apply, replay completes the state transition.
5. If the idempotency key already exists, return its durable receipt without applying the command again.

The plan must be generated and committed under the run's serialization lock so that the book cannot change between preview and apply. Add fault-injection tests at each boundary.

### 2.3 Concurrent participant arrival order is an implicit market rule

The manager serializes actions with a process lock. Consequently, two orders arriving at the same logical tick are prioritized by the order in which the server receives and handles them. That order can vary with network latency and process scheduling.

The resulting timeline is replayable, but the same seed and participant strategies do not necessarily produce the same outcome on a fresh run.

**Decision required before tournament use:** define the competition's action-arbitration mode.

- **Arrival-order mode:** server receipt order is authoritative and recorded. This is suitable when latency and real-time interaction are intentionally part of the benchmark.
- **Decision-round mode:** all participants receive the same observation revision, actions are collected for a logical decision window, then resolved by a published deterministic tie-break rule. Missing or late actions have a defined timeout policy. This is preferable when comparing decision quality independently of network jitter.

Do not silently mix these modes in one leaderboard category.

### 2.4 Evaluation has no authoritative valuation input yet

The initial evaluator accepts an equity curve supplied by its caller. The market currently exposes last, open, high and low trade prices, but there is no versioned portfolio mark policy or scheduled equity recorder.

**Required direction:** create a valuation layer that calculates:

`equity = settled_cash + marked_position_value - liabilities`

The valuation policy must specify, at minimum:
- which market/reference price is used for each instrument;
- fallback when no trade has occurred;
- treatment of stale or missing marks;
- whether reserved cash and reserved inventory remain included in equity (they should remain assets, not be subtracted twice);
- end-of-run treatment of open positions and transaction costs;
- the exact logical ticks at which equity is sampled.

A mark-to-market return and a hypothetical liquidation value answer different questions. Keep them separate if both are eventually scored. The scoring layer must not invent missing prices.

The current `price_ticks * quantity` calculation implicitly treats one price tick as one currency minor unit. Make that unit convention explicit in the instrument contract, or add a versioned tick-value field before introducing instruments with different tick scales.

### 2.5 Replay and integrity verification have unbounded working sets

The current timeline reader and hash-chain verifier materialize complete result sets. Recovery also iterates a materialized timeline. In addition, the in-memory ledger journal, seen-order ID sets, and receipt cache grow with activity.

This can become a larger memory problem than the SQLite file itself in long experiments.

**Required direction:**
- stream hash-chain verification in sequence order, including normalized trade rows, rather than building a full timeline/trade map;
- stream replay from a checkpoint plus a bounded tail;
- avoid caching every receipt in memory when the durable store can answer receipt lookups;
- stop retaining the entire accounting journal in RAM once durable journal/evidence semantics are established;
- measure the memory cost of historical order-ID tracking and remove duplicated tracking where possible without weakening uniqueness guarantees.

### 2.6 Checkpoint schema exists, but checkpoint recovery is not implemented

The SQLite schema can store a compressed state blob and hash, but the runtime does not yet export/import a complete, versioned state image.

A valid checkpoint must include all state needed to continue deterministically:
- market books and remaining order quantities;
- settled balances, reservations, and fee/accounting state;
- logical clock and event queue, including stable ordering counters;
- random stream state or a versioned counter-based random scheme;
- scenario and handler schema versions;
- run status, market revision, and sequence positions.

Checkpoint restore must validate the blob hash, schema compatibility, referenced timeline position, and replay equivalence. A checkpoint is an acceleration mechanism, not a replacement for the evidence timeline.

### 2.7 Hash chaining needs a durable head anchor

The hash chain detects modified or removed events in the middle of a timeline. A plain chain does not independently detect truncation of its final suffix if no trusted final hash is stored elsewhere.

**Required direction:** store the latest sequence and chain-head hash in the run record in the same transaction as every append. Verify that anchor during recovery. For stronger tamper evidence against an actor able to edit the whole local database, export or sign the final run manifest outside the database. A local hash chain is tamper-evident, not a digital signature.

## 3. Target backend boundaries

The next architecture should remain a modular monolith, with the following explicit flows:

`Participant command -> Command planner -> Durable event append -> State applier -> Receipt`

`Scenario manifest -> Typed event scheduler -> Versioned handler -> Durable event evidence`

`Ledger + market marks -> Portfolio valuation -> Scheduled equity observations -> Metric evaluator`

`Checkpoint + verified timeline tail -> State recovery`

Keep HTTP handlers thin. Domain validation, command planning, matching, accounting, event dispatch, valuation and scoring must remain testable without FastAPI.

## 4. Recommended implementation sequence

### M4.1 — Durable typed scenario events

- Define a versioned scenario manifest and typed event envelope.
- Add a handler registry with explicit event-type and schema-version support.
- Persist scheduled events and applied-event evidence.
- Define same-tick ordering and deterministic follow-up scheduling.
- Add restart tests with pending events, same-tick events, and event-handler failure.
- Ensure scenario random state can be reproduced after restart.

**Acceptance:** a run with pending scenario events produces the same event sequence, market state and receipts before and after process restart.

### M4.2 — Portfolio valuation and equity recording

- Define instrument price units and a versioned mark policy.
- Calculate cash, marked positions and total equity using integer currency units.
- Define stale/missing mark behavior and terminal open-position policy.
- Record equity at a fixed logical sampling schedule, independent of participant action frequency.
- Feed only recorded, validated equity observations into the metric evaluator.

**Acceptance:** identical ledger and market state always produce identical valuation output; valuation is auditable to its marks and policy version.

### M4.3 — Durable command boundary

- Split order/cancel handling into plan, persist and apply stages.
- Make the SQLite event append the authoritative commit point.
- Preserve idempotent retry behavior across crashes.
- Add fault-injection tests before append, after append, before apply and after apply.
- Apply the same boundary to run transitions and scenario events.

**Acceptance:** every committed command is applied exactly once during recovery; every uncommitted command has no effect after recovery.

### M4.4 — Bounded-memory recovery and evidence

- Stream timeline and trade verification.
- Stream replay from the latest verified checkpoint.
- Add versioned checkpoint export/import.
- Bound or remove unbounded in-memory history caches.
- Anchor the timeline head in run metadata and support a signed/exported final manifest.

**Acceptance:** recovery memory is bounded by checkpoint size plus a configurable replay window, not total run length.

### M4.5 — Performance and storage certification

- Create deterministic reference workloads with fixed participants, instruments, action rates and scenario intensity.
- Measure actions/sec, event throughput, wall-clock duration, peak RSS, database bytes, WAL growth, checkpoint size and recovery time.
- Include stress workloads with many resting orders, many fills, sparse trading, and many participants.
- Validate the 30-simulation-day / approximately one-hour target using recorded measurements, not estimates.
- Keep raw evidence compact and separate active runtime data from immutable archives.

**Acceptance:** publish a reproducible benchmark report and demonstrate that the selected workload remains within the storage and memory budget.

### M4.6 — Formal scoring and leaderboard data

- Finalize metric definitions, mark policy and observation cadence.
- Preserve independent metric values and directions.
- Define optional composite-score versioning separately from raw metrics.
- Define scenario-family aggregation before publishing robustness scores.
- Keep trading return distinct from decision quality and robustness.

**Acceptance:** every published score can be recomputed from a run manifest, valuation observations and versioned metric definitions.

## 5. Explicit non-goals for this phase

- No frontend or operator UI implementation.
- No premature microservices, Redis, Kafka or Kubernetes.
- No mandatory single composite score.
- No claims that the 30-day/one-hour target is achieved until measured.
- No scoring based on unversioned or caller-invented valuation data.

The next code milestone should be M4.1, but M4.2's valuation contract and M4.3's durable command boundary must be designed alongside it so that scenario events do not create another non-transactional state path.


## 6. M4.1 implementation update

The first durable scenario-event slice is now implemented:

- Typed immutable event envelope with event ID, namespaced event type, schema version, logical tick, and canonical JSON payload.
- Explicit handler registry keyed by event type and schema version; unsupported types/versions fail closed.
- Scheduling is recorded in the existing hash-chained timeline before the in-memory event queue is changed.
- Restart recovery reconstructs scheduled events from timeline order and replays their dispatch at the original logical tick.
- Built-in `market.trading_halt` v1 event is visible in market snapshots, blocks new orders, and leaves cancellation available.
- Rejected participant actions that drain due scenario events are replayed as attempted actions, so event side effects are not lost during recovery.

The current durability boundary remains intentionally limited: event definitions are durable before enqueue, while event effects are represented by the later action/advance timeline record. The broader plan-record-apply boundary, independent event-execution receipts, and durable state checkpointing remain open work. Scenario handlers must remain deterministic, avoid external side effects, and preserve old schema semantics.

The implementation passed CI with Ruff clean, Mypy clean across 25 source files, and 81 tests passing (one upstream deprecation warning).


## 7. Streaming verification and recovery update

The timeline reader now exposes a bounded-batch iterator. Recovery consumes this iterator directly and merges normalized fills from an ordered cursor when receipts need to be reconstructed. Hash-chain verification now walks timeline and trade cursors in sequence, retaining only fills attached to the current action rather than materializing every timeline row and a run-wide trade map.

Recovery no longer performs a separate `action_record` lookup for each action and no longer caches every historical receipt in the in-memory receipt dictionary. Historical receipts remain durable and are loaded on demand through the existing receipt API.

This changes recovery's auxiliary verification/replay memory from run-history-proportional collections toward bounded cursor batches plus the actual reconstructed market state and participant registry. It does not make the market's authoritative state itself constant-memory: order IDs, participants, reservations, and active market state still scale with the simulated world.


## Local head anchor and failure containment

Schema v4 maintains the sequence and digest of the last committed timeline row in the run record. The INSERT trigger updates the anchor inside the append transaction and rejects noncontiguous appends; verification checks the final sequence and digest. This detects suffix loss relative to intact run metadata, not coordinated database rewriting. Migration anchors the extant legacy history, not a retroactive proof of its completeness. No extra history row is required, but each append modifies run metadata and must be profiled.

Durable receipt queries and retries use SQLite rather than an unbounded duplicate Python dictionary. On an uncertain persistence outcome the manager quarantines that run from subsequent observations and new mutations until restart/replay; existing durable receipt retrieval remains available. This is failure containment, not yet the full plan-record-apply design, nor multi-process ownership. The in-memory-only manager retains receipts for idempotency.

# Architecture — current implementation and Storage Next target

**Current branch state (2026-12-04):** `work/storage-next` uses V10 as its normal CLI/HTTP backend. V8 remains the compatibility and correctness reference. SQLite is the sole authoritative transaction store. V14/V16 and dictionary checkpoint formats remain candidates; V10 release certification and any merge to `main` remain incomplete. This file keeps dated design notes, so read the [current state audit](marketworld-state-audit-2026-12-04.md) and [Storage Next gates](storage-next.md) for current status.

MarketWorld is a modular monolith. Package boundaries are domain boundaries, not deployment boundaries.

- `simulation`: integer logical clock and deterministic discrete-event kernel.
- `market`: per-instrument order books, shared participant portfolios, matching, settlement and ledgers.
- `participants`: run-scoped identity, scopes, observations, actions, idempotency and receipts.
- `scenarios`: deterministic domain-isolated random streams, exogenous events, information channels and shocks.
- `evidence`: interaction journal, hashes, run manifests and verification.
- `storage`: SQLite schema, WAL transactions, replay timeline, checkpoints and archive lifecycle.
- `evaluation`: versioned independent metrics and optional composite score.
- `api`: versioned external protocol; domain rules do not belong in handlers.

### Optional HTTP request observations

The API can opt in to per-request JSONL observations; with observation mode
off, the middleware is not installed. Synchronous mode writes from the request
path, while batched mode sends bounded writes to a shared fixed-size thread
pool. The log is diagnostic evidence, not authoritative market state or a
durability guarantee: write completion does not imply an fsync, and a hard
process kill can lose queued observations. Keep this instrumentation outside
the normal request path unless a run explicitly enables it. The three-mode
overhead measurement and its limits are recorded in
[`performance-baseline.md`](performance-baseline.md#http-request-observation-overhead-2026-12-06).

## Determinism

All simulation ordering uses integer logical ticks and explicit sequence numbers. Random streams are derived from the experiment seed and a stable namespace using SHA-256, not Python's process-randomized hash. Scenario subsystems must not share a global RNG. Financial values use integer price ticks and currency minor units, never binary floating-point.

## Market and accounting

The current market core uses a heap-backed price-time order book with lazy cancellation and bounded stale-entry compaction. Each instrument has its own book; all books in one exchange share the same participant cash and inventory ledger. Order matching is previewed without mutation, then ledger preflight copies only accounts and reservations touched by the action. The historical journal is append-only and is not copied per order. Its in-memory representation is columnar: account and asset identifiers are dictionary-encoded, while posting references and common signed 64-bit deltas use compact numeric arrays. `JournalEntry`/`JournalPosting` views are materialized lazily for callers and exports; arbitrary-precision deltas retain an overflow path, so compact storage does not narrow ledger arithmetic.

## Persistence and recovery

SQLite remains the single-node authoritative transaction store on the active V10 branch. WAL mode, foreign keys, bounded cache settings, and incremental vacuum are configured centrally. Participant actions and their receipts are committed in one database transaction with normalized trade rows and a SHA-256 hash-chained timeline. A repeated idempotency key is resolved from the durable timeline before the action is executed again. V8 is retained as the reference and migration baseline, not as the active branch default.

On restart, the run manager verifies the timeline hash chain, rebuilds the run from its immutable configuration and initial participant allocations, then restores registrations in original timeline order and replays state transitions and both accepted and rejected actions in sequence. Live action execution and replay share the same executor. Recovery recomputes request fingerprints, verifies participant registration and trade scope, compares complete action receipts (including ordered fills, cancellation quantities, released cash and rejection details), and checks advance results and logical ticks. This is deterministic replay, not a full-state snapshot per action.

Persistent scenario events use a typed envelope (event ID, event type, schema version, logical tick, canonical JSON payload) and an explicit handler registry. Scheduling is appended to the hash-chained timeline before the event is enqueued. Recovery rebuilds the event queue from those schedule records and deterministically dispatches handlers when the replay reaches the corresponding logical tick. The first built-in event is an instrument-level trading halt; it is visible in market snapshots, blocks new orders, and leaves cancellation available. Opaque callback closures remain non-durable and are retained only for isolated in-process tests. Handler semantics must remain deterministic and schema changes must increment the event schema version. Checkpoint acceleration and offline SQLite archive/restore are implemented; Storage Next full logical V8 archive and standalone restore are implemented; scale certification and online sealing remain future work.

## Lifecycle command boundary and failed-command recovery

Start, pause and resume now follow a plan-record-apply boundary under the
RunManager lock. Start constructs an immutable StartPlan containing the
initial equity samples and validated participant/revision preconditions;
pause/resume preflight their expected status. The planned status transition
is committed with the expected timeline head before in-memory application.
A write or post-commit apply exception quarantines the manager's local run.
On restart the durable record determines which transition occurred; a
committed transition is replayed even if its caller did not receive success.
No full-market copy or additional per-command record is required.

Advance and trading actions still mutate the in-memory simulation before
committing their result. If an unexpected execution exception leaves partial
state, the manager records a failure at the last committed logical tick,
not the attempted tick. The failure_policy last-committed-prefix-v1 and
attempted_tick are diagnostic evidence; replay reconstructs the last durable
prefix and marks it failed without re-executing the uncommitted attempt.
The live run is quarantined. This is not transaction rollback within memory
and is not yet a full plan-record-apply implementation for trading or advance.
Failed experiments must not be certified as completed runs.

Replay is semantic verification of the local evidence, not proof of an
externally anchored archive. The current recovery path fails closed on
inconsistent receipts or transition results.

### Isolated V16 storage experiment

Schema 16 is an opt-in single-run online Locator candidate. Its derived
`sealed_action_fingerprint_single` table stores only fingerprint and sequence
under a composite `WITHOUT ROWID` key; the single Run and sealed prefix in
database metadata define ownership. It has no per-row owner, compatibility
view, or locator trigger, and rejects multi-run databases. It remains a
benchmark candidate: V10 stays the only normal storage route until the same
durability, exact-evidence, full-recovery, 80% file-family, and Windows/Linux
scale gates pass. See [Storage Next](storage-next.md#isolated-schema-16-single-run-row-locator)
for the format and API contract.

## Versioned state checkpoints

`ExperimentRun.export_state()` and `ExperimentRun.from_state()` implement
checkpoint schema v1 using canonical JSON; pickle is not used. Historical
SQLite checkpoints retain the zlib codec (`zlib-json-v1`). When the optional
Storage Next Zstandard package is available, new durable checkpoints use
`zstd-json-v1` at level 3. The Zstandard frame has a checksum and a bounded
versioned header; the writer declares the exact JSON input size so Zstandard
can select a matching frame window, and readers enforce the 64 MiB
expansion/window limit and reject trailing data.
Both codecs remain readable. If Zstandard is absent, new
checkpoints use zlib and older Zstandard snapshots can be skipped in favor of
an earlier usable snapshot or verified full replay. The in-memory public
export remains self-contained and includes the balanced accounting journal.
Durable SQLite checkpoints use a compact variant:
they persist instrument marks and halts, order-book state, historical order-ID
deduplication, current ledger accounts and reservations, market revision,
logical clock and pending typed scenario events, Python RNG stream states,
lifecycle status, closed equity samples, and a canonical SHA-256 digest of the
journal, but omit the repeated journal records themselves.

During durable recovery, the journal is reconstructed by streaming original
participant-registration allocations and normalized trade rows from SQLite in
timeline order. Each opening allocation and settlement is rebuilt as its
original balanced posting sequence. The reconstructed journal is stored in the
columnar in-memory representation and its canonical digest must match the
checkpoint before the snapshot is accepted. This avoids materializing the
historical journal as a large JSON object tree while preserving the full
accounting history and balance reconciliation. A missing source, malformed
trade, unbalanced entry, or digest mismatch rejects that checkpoint candidate
and causes recovery to try an earlier valid snapshot or full replay. This
externalized representation is for durable checkpoints; standalone
`from_state` exports remain self-contained unless a reconstruction source
is explicitly supplied.

Opaque callback events cannot be checkpointed; failed/quarantined runs cannot
be checkpointed. Restore validates account balances against the journal,
reservation totals against accounts, live-order indexes against books, and
pending events against the registered schema before accepting the state.

`marketworld checkpoint-run --run-id RUN_ID` creates an operator-triggered
checkpoint. In one SQLite transaction, the store appends a `checkpoint_created`
timeline event and writes the compressed blob. The marker binds the checkpoint
to the preceding timeline sequence/hash, lifecycle status, tick, compression
format, and SHA-256 blob digest. The blob also carries its base sequence/hash.

Automatic cadence is an operational policy, not part of the experiment's
economic configuration. The default threshold is 1,000 durable timeline records
after the latest checkpoint marker. Configure it with
`MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS`; set it to `0`, `off`, `disabled`
or `none` to disable automatic snapshots. Programmatic users can pass
`checkpoint_interval_events` to `RunManager`.

A due checkpoint is created only after `advance_run` has durably recorded its
clock-advance transition. Participant order and cancellation requests never
perform snapshot serialization or compression. If participant actions cross
the threshold, the checkpoint remains due until the next advance boundary.
The operator CLI's `status` output reports the interval, last marker, records
since the marker, due state and any deferred serialization error. Unsupported
or oversized snapshots are logged and retried at the next advance boundary;
uncertain SQLite write failures still quarantine the run.

Recovery always verifies the complete timeline hash chain first. It then tries
the two newest retained checkpoint blobs, newest first. A candidate is accepted
only when its blob digest, timeline marker, base sequence/hash, configuration,
state invariants and registration prefix agree; recovery then replays only the
timeline suffix. If the newest blob is corrupt or inconsistent, recovery tries
the previous retained checkpoint. If neither candidate is valid, it falls back
to full deterministic replay. Checkpoint markers remain in the hash-chained
timeline even when their old state blobs are pruned.

Checkpoint insertion and retention are transactional: the newest two state
blobs are kept by default, and older blobs are deleted in the same transaction
as a new checkpoint write. This bounds duplicate snapshot storage while
preserving the complete timeline evidence. Manual `checkpoint-run` remains
available for an operator-selected stable boundary. Automatic checkpoints are
serviced at committed advance boundaries according to the event-count policy
above. Pruned pages enter SQLite's freelist and are reusable immediately;
file shrinkage is incremental rather than guaranteed at deletion time.

Checkpoint recovery uses a consuming restore path for freshly decoded
checkpoint payloads. Large JSON record lists are converted in order and their
decoded source records are released as they are consumed; the restored ledger
retains the complete journal in compact columnar memory. The public in-memory
`from_state` path remains non-consuming. Recovery fetches checkpoint sequence
numbers first and loads one blob at a time, rather than materializing both
retained blobs. Checkpoint encoding feeds canonical JSON chunks directly into
zlib instead of first allocating a second complete uncompressed byte string.

Checkpoints accelerate simulation reconstruction but do not eliminate the full
hash-chain scan or prefix validation. Durable checkpoint size no longer grows
linearly with historical journal JSON; the journal digest is computed
incrementally and the source evidence is streamed during restore. Current
snapshot size still grows with live accounts, reservations, order books,
pending events and equity samples. The uncompressed checkpoint budget remains
64 MiB and is still enforced. External archive signatures and multi-process
ownership remain future work.

## Storage lifecycle

- Runtime: active run configuration, participant credential digests, action/receipt timeline, and normalized fills.
- Checkpoints: periodic compressed state images, introduced after state export/import is certified.
- Archive: existing verified whole-database and terminal single-run ZIP archives. Explicit offline reclamation requires two matching copies, full row equality, confirmation, and a retained archived-run catalog entry. No automatic deletion.
- Maintenance: run `marketworld optimize-db` during an offline maintenance window to refresh planner statistics, drain incremental vacuum in bounded 2,000-page batches until exhausted or no progress, and truncate WAL. Do not run maintenance concurrently with another writer.
- Scratch: disposable derived data and test workspaces.

## Write fencing and process boundaries

The current deployment model remains one business writer per database file.
SQLite WAL serializes transactions, but that alone does not protect two
independently recovered in-memory simulations from committing conflicting actions.

The run manager records the durable timeline head sequence when it creates or
recovers a run. Recovery rejects a changed head at the end of replay. Each
managed registration, scenario schedule, action, transition and failure record
carries its expected head into the same BEGIN IMMEDIATE transaction as the
append. The next sequence lookup checks that expectation before accepting an
append or resolving an action duplicate. A stale writer cannot append a
speculative receipt; registration changes roll back with the transaction.
The manager quarantines uncertain in-memory state rather than serving it.
Observations and get_run check for a changed durable head before returning;
that is a point-in-time freshness check, not a cross-process snapshot lease.
Historical durable receipt lookups remain available for resolving retries.

No new schema column or per-event fencing record is required: the existing
timeline sequence and transactionally maintained anchor are reused. Low-level
storage methods retain optional expected_head for maintenance/tests; production
state changes must use the manager, not those primitives. Direct database
edits, rollback to a prior database image, and mutation through a previously
returned ExperimentRun object are outside this fencing contract.

A stale process must recover from durable evidence before accepting further
writes. The participant HTTP API reports persistence errors as 503, without
returning speculative success or internal storage error details. Do not retry
with a different idempotency key if a prior outcome is uncertain.

Do not run multiple Uvicorn workers or issue mutating offline CLI commands
against the database while an API process owns it. Stop the API before
offline CLI administration and restart it afterwards. The head check is a
safety net, not a lease, scheduler, automatic takeover mechanism, or full
plan-record-apply command protocol. Those remain explicit roadmap items.

## Target: Storage Next

Retain SQLite for active authoritative transactions, identity, idempotency, expected-head fencing and catalogs during migration. Move immutable committed history into versioned lossless blocks after independent restoration is certified. Use adaptive column encoding and Zstandard as the initial cold-storage candidate, with row/Deflate/LZ4 and mature columnar formats as comparative baselines. A block is not authoritative just because its file exists. Sealing must commit a verified reference and logical range atomically with the hot-store transition, with crash-safe recovery and no gap/overlap. The first online design to evaluate is SQLite-owned sealed blobs plus a transactional range catalog, avoiding cross-file dual-write consistency; external immutable files are a subsequent candidate, not an implemented protocol. Analytics are derived and read-only with respect to authoritative evidence. See storage-next.md for acceptance gates, versioning and migration boundaries.

### SN1 implemented archive

The archive-next/restore-next path is offline; the existing reclaim command now has an explicit Storage Next candidate format, retaining the legacy ZIP default. A stored ZIP container carries a frozen versioned column stream and per-table logical digests/counts; restore reconstructs the six V8 tables, rebuilds constraints and indexes, checks original timeline heads and checkpoint digests, validates normal recovery, and publishes only a verified new file. Archive creation also compares every original row and storage class against the independent restore. Archived-run catalog rows are references, not recursively bundled files. Input block budgets and total decoded scalar budgets are not hard RSS/disk ceilings. See storage-next-format-v1.md. No online storage switch.

### Optional native computation boundary

The default reference remains Python. Storage Next now includes an independently built Rust/PyO3 candidate for v1 integer bit packing and unpacking only. Explicit MARKETWORLD_BLOCK_KERNEL=rust selects it; failure does not silently switch algorithms. The Python encoder computes exact candidate lengths before building the chosen representation, with unchanged tie order and v1 bytes. Native compilation is not required in default deployments. Cross-language equivalence and paired performance certification precede promotion; the online SQLite gateway and recovery semantics remain unchanged.

Native computation boundary extension: an optional Rust whole-column block encoder/decoder (kernel ABI 2) replaces per-scalar Python encoding loops for explicit rust mode. The original rust-bit mode remains a measurement control. The format, manifest, database transaction, compression codec, hash verification and market engine contracts are unchanged. Python remains default.

Full logical restore now reads and verifies the compressed stream once while constructing a disposable transaction, batches insertions under row/byte thresholds, keeps independent pre/post recovery logical evidence digests, and exposes stage timing. The latest Linux single-sample measurements locate the dominant cost in combined integrity/recovery; subsequent work must preserve deterministic replay and original chain validation. No production-format switch.

Recovery reuses immutable per-participant principals and decodes compact revision receipts directly. Historical semantic-v4 hash compatibility does not rewrite existing hashes. Detailed timings distinguish integrity/FK, chain and other recovery. Controlled comparisons pin the previous code and compare exported states including journal; independent profiling samples are excluded from timed medians.

Accounting snapshots and touched-state preflight now use explicit detached copies of typed records (copy both mutable position maps, copy scalar reservation fields). The preflight still executes the identical reservation/settlement/journal logic on isolated state; no speculative live mutations are introduced. Full-state differential and late multi-fill rejection tests are required.

The exchange uses a private prepared ledger post-state (only touched accounts/reservations, ordered balanced journal entries). The book preview is validated and committed before publishing prepared ledger changes under the existing lock. A runtime-only mutation epoch fences stale or foreign plans; this is not a persisted version or an independent ACID transaction. The full settlement executes once, while all preflight validation remains. No change to event storage, checkpoints or market rules.


Terminal-run Storage Next archive creation reuses the isolated V8 snapshot and full six-table encoder; the source schema is checked in the snapshot transaction. Explicit next-format reclaim restores a separate archive database, verifies both distinct archive files have identical bytes, compares every original field and SQLite value type under the live transaction and rejects nonterminal runs or foreign archive catalog records. Catalog insertion and run deletion share one SQLite transaction. Preview is read-only; actual deletion requires explicit confirmation; physical compaction is separate. No new authoritative hot schema, no automatic cleanup. Candidate awaits Linux/Windows and scale acceptance.

### SN3.0 candidate: sealed prefix shadow catalog

`sealed_range` losslessly encodes bounded contiguous timeline/trade ranges with original typed rows and predecessor/head anchors; `sealed_catalog` atomically inserts each verified block and advances its contiguous prefix cursor. Build against a read snapshot, independently compare every row and publish a fresh scratch database only after verification. The scratch file is never authoritative and no original rows are removed. It is not a distributed two-file transaction. Existing V8 readers, idempotency and checkpoint foreign keys remain unchanged. SN3.1 must first define an evidence-reader abstraction and exact idempotency locator with version fencing before any hot-row removal; test cross-boundary reads and crash recovery. See storage-next.md for scope and gates.

### SN3.1 candidate: single-file hybrid storage

Offline build_hybrid copies one consistent V8 snapshot and atomically installs a sealed-prefix directory, compressed blocks and exact historical action locators, removes duplicate prefix timeline/trade rows, retains checkpoints and run head, and fences the result with version 9. VACUUM and exact source evidence checks precede publication. Original V8 is retained. EvidenceReader exposes raw typed ranges and point/receipt/registration/trade lookup; not yet the production semantic storage interface. Offline rehydrate_hybrid reconstructs a separate V8 database and runs existing recovery. Direct hybrid replay, repeated online sealing, live append/idempotency arbitration and migration are still gated. Legacy V8 remains authoritative.

### Reference-world runner and ongoing optimization

The private strict ScenarioManifest v1 and standalone quoted-noise-v1 reference runner produce a deterministic multi-tick market via RunManager, ordinary participant identities, submit/cancel commands and scheduled typed events; initial reference funding is bounded and no external model is called. The completed run is replay-certified by the existing engine and exported as a private manifest plus independent metrics and public market summaries. This is a synthetic reference environment, not an interactive competition runner. Entropy diagnostics inspect bounded V8 column samples without raw data export. Isolated V9 point reads cache at most one bounded verified range and compare the full block identity; no production authority change.

### External participant windows and merged evidence reads

The isolated stdio JSONL controller drives one seeded quote-provider market and one arbitrary entrant, validates the complete reply schema/round/revision before ordered participant gateway actions, and retains all committed evidence. No private operator data is included in decision requests. The host process and private file access must be isolated by the operator; no built-in security sandbox, hard deadline or session resume yet. Market semantics and original V8 persistence remain authoritative. Merged hybrid evidence iteration reads timeline and fills together per sealed block and the offline restoration bridge uses FK-safe bounded batches; direct V9 recovery remains pending.

### Read-only hybrid semantic recovery and batch experiments

Internal _HybridReadStore adapts raw typed V9/V10 evidence to the original SQLiteStore read contract, sharing event hash verification with V8 and feeding unmodified RunManager semantic replay/checkpoints. All reads occur in a read-only snapshot. The production writer remains V8. Compact V10 uses a collision-checked fingerprint-to-sequence locator; original identity remains in block payload, with full locator validation on recovery. Both layouts are explicitly fenced and rehydratable. Initial measurements show real space gains with slower direct recovery/lookup, so no automatic promotion.

ProcessDecider launches operator-specified argv without a shell, bounded request/reply and per-window timeout; no model restrictions or process sandbox. Batch runner creates independent markets and child processes for each case/seed/entrant, equal time budgets, retains all trial outcomes and independent metrics. Child-process isolation, private workspace security, automated resume and actual fairness certification remain necessary before competition use.

### Private execution read path

HTTP V1 durable fill polling uses the original normalized action_trades primary key, a fixed 2048-sequence search window and bounded result count; the gateway fixes its known committed head under the existing lock and freshness check. Return only own order-side projection and next inclusive (sequence,trade_index) cursor. No duplicated journal, new index, or writer path change. This provides passive execution visibility to HTTP clients, not asynchronous delivery or a JSONL protocol extension.

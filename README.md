# MarketWorld

MarketWorld is a reproducible benchmark for complete AI systems operating inside a controlled economic environment.

Participants may use any internal architecture, tools, Harnesses, or sub-agents. MarketWorld standardizes the external protocol, permissions, market rules, experiment conditions, evidence, and scoring—not how a participant thinks or computes.

## Current engineering status (2026-12-27)

The active Windows-first development line is `work/economic-market-foundation`
([PR #23](https://github.com/111ignore6/marketworld/pull/23)); `main` is not changed by this
development handoff. The exact backend stage `fea78e1` passed all seven Windows workflows:
1,873 passed / 51 skipped in the complete regression, ordinary and optional native
portable packages, product scope, typed matrix, original extreme and both real
million-action trials. The immutable-source copy experiment retained both databases
while completing 1,086,713 durable submit/cancel operations in 596.31 seconds at
442.13 MiB total workspace peak. See the [exact backend evidence and limits](docs/backend-stage-acceptance-2026-12-27.md).
Earlier exact Windows builds separately completed the 3,600-second 720-market-window /
180-decision pace and 175/175 original-scale engineering matrix. They are not formal
model rankings or a claim of the owner's physical-PC validation.

**Windows operator terminal.** The new same-origin interface is served locally by
`Terminal.cmd` (opens the loopback address after bind), or `ControlServer.cmd` and
the printed `/terminal` URL. Paste the separately printed session token. Create and
monitor actual typed experiments, inspect historical trades and explicitly released
intraday quote samples, reveal an external entrant connection, cancel a worker and
request independent terminal evaluation. Matrix planning remains CLI-driven; the UI
can compare registered terminal groups. No web service, system Python, Node or network
asset download is needed after downloading the portable ZIP. The terminal is a new
candidate undergoing browser/portable user-flow acceptance, not a completed release.
See the [UI/read contracts](docs/frontend-integration.md).

The normal experiment route uses V14 Lab; V10 remains an explicit historical
reference. The opt-in immutable-source compact candidate is a separate direct CLI
path, never an automatic source replacement. Full correctness, recovery, actual
resource evidence and truthful scoring remain requirements, not optional optimizations.

## Historical engineering status snapshot (2026-12-10; superseded)

**Active development line:** `work/compact-order-book`, integrated locally with the
control plane and the Windows product work. `main` has not been changed.

**What a user can run today.** `marketworld-doctor` checks the environment (python,
packages, codecs, worker, sqlite, data, space). `marketworld-smoke` writes a small
run, checkpoints it, builds a hybrid candidate, recovers it independently, reopens
it and compares the three state fingerprints. `marketworld-benchmark-suite` runs the
certification stages at laptop scale and prints one table per workload. All three
are documented in [docs/WINDOWS-PRODUCT.md](docs/WINDOWS-PRODUCT.md).

**Multi-run control plane.** Registry with compare-and-set lifecycle, append-only
hash-chained events, subprocess supervisor with process-tree control, workspace
locks, artifact manifests, retention pruning, a FastAPI router and a
`marketworld-control` CLI. 110 tests, green on Windows and Ubuntu. It is a control
plane, not an OS sandbox: resource sampling is observation, there are no hard
quotas.

**Storage candidates.** The reservation-history checkpoint codec wins wherever a
checkpoint exists (86.5% against 81.4% file-family reduction at 1M matched, 20/20
screen groups against 13/20). At 1M resting neither layout can checkpoint inside the
64 MiB budget. Columnar in-memory candidates are implemented and interchangeable:
120.1 B/order for the book against 535.8, 116.0 for the ledger against 231.2, and a
whole run uses them behind `use_compact_backends` with identical trades, identical
exported state and identical recovery. See
[docs/STORAGE-ARCHITECTURE-DECISION.md](docs/STORAGE-ARCHITECTURE-DECISION.md).

**The million-action certification is not complete.** The engine's own write path
fits the 1 GB budget: 0.76 KB per action on the reference structures and about
0.43 KB with the columnar ones, so roughly 430-790 MB at one million actions. The
certification harness does not fit, because each seal phase recovers a full run
state by design and the phases run one after another in one process. At 200k
resting the harness peaks at 319.8 MB against 118.5 MB for the same work through a
plain manager, which projects to about 1.4 GB at one million. Getting under the gate
needs a decision about what the gate is scoped to, not more engine work.

**Four measurements were counting the instrument.** `_profile_persistent` runs
`tracemalloc`, whose overhead turned 0.76 KB/action into a reported 2.40 KB/action;
`_deterministic_clock` used a `Mock` that logged every call (75% of the reference
generator's peak at 200k); the group writer and the manager opened for the advance
each stayed referenced and held an extra run state. All four are fixed, and no RSS
number recorded before them is comparable with one recorded after. The full account
is in [docs/V14-MILLION-PILOT-RESULT.md](docs/V14-MILLION-PILOT-RESULT.md).

**Delivery boundary:** trusted single-run and multi-run local operation, on Windows
first. No installer, no OS-level isolation or hard quotas, no hosted participant
service, no leaderboard service. The V14/V16 promotion decision is still open.

## Historical engineering status snapshot (earlier 2026-12-04; superseded)

**V8 is the correctness and performance reference baseline. V10 is the only normal CLI/HTTP backend on `work/storage-next`.** V10 is the active development-branch route; it is not a release certification or a merge to `main`. V14 and V16 are measured storage candidates, not promoted formats. Legacy V8 tools and V9 comparison code remain isolated for migration/export and regression work. There is no automatic conversion, deletion, dual write or implicit V8 fallback.

On the 100k `resting / long-ID / Zstd 5` weak cell, the isolated `lab-reservation-history-v1` V14 checkpoint candidate repeated on Linux and Windows: it produces an 18,550,784 B file family (74.33% smaller than V8), 38.36% smaller than default V14, but remains 4.10 MB over the 80% reduction ceiling. Its full candidate chain, semantic business evidence and independent recovered state pass; the changed checkpoint marker explains why raw evidence equality is false. The reverse-order default repeat [47348473576](https://github.com/111ignore6/marketworld/actions/runs/47348473576) passed on both platforms. Run-to-run and cross-platform timing variance is too large for a stable speed ranking. Current-head full matrix [47351570020](https://github.com/111ignore6/marketworld/actions/runs/47351570020) is queued behind earlier full-screen runs; the prior million finalist matrix remains incomplete (4/8 matched-only reports, one long-ID workspace over 1 GB). Quality CI for commit `70a1fae` passed on Linux/Windows; runs for current documentation/trigger commit `1e27b91` are in progress. Quality CI does not constitute storage certification. See the [current state audit](docs/marketworld-state-audit-2026-12-04.md), [storage attribution report](docs/storage-attribution-focus-2026-12-04.md), and [performance baseline](docs/performance-baseline.md).

## Current implementation

The original product targets, later Phase 4/4.1 acceptance criteria and larger
pressure profiles are tracked in [PRODUCT-TARGETS.md](docs/PRODUCT-TARGETS.md).
The causal economic world and real background accounts enter through the new
`marketworld-economic-trial` / Windows `economic.cmd` candidate; this is a
foundation, not proof of complete traded prehistory, every market regime, or
formal benchmark calibration.

This is a clean implementation. No source code, database, archive, or generated artifact from the previous implementation has been imported.

**Developer handoff:** read [AGENTS.md](AGENTS.md) before making changes. It contains the Chinese project brief, source map, invariants, local setup, verification commands and prioritized next tasks. The current Windows product candidate is `work/windows-control-host`, building on the stacked product integration and the existing V14 engine research; the frozen certification branch remains separate. See [Storage Next architecture and delivery gates](docs/storage-next.md) and [Backend Preview](docs/backend-preview.md).

Implemented backend foundations:

- Deterministic integer-tick clock and event kernel.
- Seeded, namespace-isolated random streams.
- Multi-instrument continuous limit order books with price-time priority.
- Shared cash/inventory reservation, accounting journal, fees, settlement, and cancellation.
- Experiment lifecycle and accelerated logical-time control.
- Scoped participant credentials, permission-filtered observations, order/cancel API.
- Idempotency keys, durable receipts, hash-chained timeline, and restart replay.
- SQLite WAL persistence with normalized trade rows and compact event records.
- Typed scenario events, trading halts and deterministic event replay.
- Provisional live portfolio valuation, optional fixed-cadence equity curves, and independent return/risk evaluation.
- Transactional expected-head write fencing and stale-state quarantine.
- Versioned JSON/zlib checkpoints with hash-chained anchors, bounded retention, suffix-only replay and automatic safe-boundary cadence; corrupt snapshots fall back to the previous valid snapshot or full replay.
- Semantic replay verification of full action receipts and transition results.
- Record-before-apply lifecycle commands and last-committed-prefix recovery on unexpected execution failure.

The single-run browser Preview remains separate from the multi-run operator terminal. The full scenario library, formal model/holdout scoring calibration and leaderboard service are not complete. Refer to the current engineering status above for the measured one-hour and million-action evidence.

## Quick start: deterministic local demo

Requires Python 3.12. Install the project and run the self-contained demo:

```bash
python -m pip install ".[dev,storage-next]"
marketworld demo --output runtime/backend-preview
```

New CLI demo, init, and preview experiments default to schema 14 with Lab checkpoints.
Use `--engine v10` for an explicit regression baseline. Existing databases are opened
by their actual supported schema and are not converted. Batch plan schema 2 selects
V14 Lab; historical schema 1 without an engine preserves its original identity and
execution. This is a development-branch product candidate pending Windows CI, not a
claim of full million-action certification. See [V14 product integration](docs/V14-PRODUCT-INTEGRATION.md).

The output directory must not already exist. The command starts one local V14 Lab HTTP service on an ephemeral loopback port and connects two separate `MarketWorldClient` instances through the participant API. The runner retains the scenario manifest, per-Agent JSONL transcripts, lifecycle and metric reports, and the SQLite database. It performs an independent recovery and SQLite integrity check before restarting the service and comparing the recovered results. Review `manifest.json`, `report.json`, and `agents/` under the output directory. On failure, the command retains diagnostic artifacts in the new output directory. The demo is deterministic and local; it does not launch untrusted Agent code or expose a remote service.

The demo executes all configured HTTP decision rounds, advances the logical clock across the full duration, and dispatches every scheduled event. Its output records the complete round schedule.

## Quick start: multi-run local control host

The portable Windows ZIP includes `ControlServer.cmd`, which starts the API and
continuous scheduler in one trusted loopback process. For a source installation:

```powershell
marketworld-control --root runtime/control serve --supervise --generate-token
```

Use the printed private operator session token with the control API. See
[control-plane guide](docs/CONTROL-PLANE.md).

## Quick start: browser-managed local Preview

To create and control one local run from a browser, use the separate Preview command:

```bash
marketworld preview --output runtime/local-preview.sqlite3
```

The command binds to `127.0.0.1:8000` by default, prints the page address and a separate one-time capability, disables Uvicorn access logging, and holds a per-target Preview lock for the service lifetime. Open the printed `/local` page, paste the capability, edit the manifest, and create the run. The page generates participant tokens with the browser CSPRNG, keeps them in memory, and displays them for trusted local Agents. It can refresh status, advance the logical clock, and read metrics after completion; it does not expose the long-lived `marketworld serve` operator token.

Preview uses a two-hour in-memory local session in an HttpOnly, SameSite Strict cookie. A page refresh recovers that session and rotates its CSRF token; after expiry or service restart, restart Preview and paste the new capability. Preview accepts an empty output path or a database previously created by this Preview flow; it refuses to adopt an ordinary V10 database without local-control metadata. It and the existing participant API use the same V10 gateway and SQLite writer. This flow is for trusted local processes and does not sandbox Agent code. For an already initialized run with the separate Bearer-protected operator API, continue using `marketworld serve --database PATH` as described below. See the [frontend integration contract](docs/frontend-integration.md#local-browser-preview).

## Manual single-run service setup

Requires Python 3.12.

```bash
python -m pip install -e ".[dev]"
```

Save this experiment manifest as `run.json`:

```json
{
  "run_id": "demo",
  "seed": 42,
  "duration_ticks": 30,
  "equity_sample_interval_ticks": 1,
  "instruments": [
    {"instrument_id": "ACME", "name": "Acme", "initial_price_ticks": 100}
  ],
  "participants": [
    {"participant_id": "buyer", "cash_minor": 10000},
    {"participant_id": "seller", "positions": {"ACME": 10}}
  ]
}
```

```powershell
marketworld init --manifest run.json --output runtime/run.db
$env:MARKETWORLD_OPERATOR_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
marketworld serve --database runtime/run.db
```

Save the participant tokens returned at initialization; only their hashes are
stored in the database. Keep the independent operator token secure. The
server listens on loopback, one process and one worker. Ordinary participant
requests use the existing v1 HTTP protocol; operator requests use the separate
token for status, advance, pause/resume, checkpoint, seal and evaluation.
Operator routes are disabled without an operator token.

Normal CLI commands: `init`, `serve`, `preview`, `inspect`, `verify`, `checkpoint`,
`seal`, `build` (explicit V8 import) and `export-v8`. Offline modifying
commands require the server to be stopped. Online `POST /api/v1/operator/seal`
seals the committed head in the live session without copying the database.
SQLite free pages are reusable; sealing is not a guarantee of immediate
physical file shrinkage. See [V10 usage and boundaries](docs/storage-next.md).
No parallel V8 service, automatic migration, multi-worker or automatic
maintenance scheduler. Legacy V8 commands, when explicitly needed, are
available through `python -m marketworld.legacy_cli`.

The general performance profiler supports four deterministic market shapes:

```bash
python -m marketworld.benchmarks.profile --pairs 1000 --workload matched
python -m marketworld.benchmarks.profile --pairs 1000 --workload resting
python -m marketworld.benchmarks.profile --pairs 1000 --workload cancel
python -m marketworld.benchmarks.profile --pairs 1000 --workload multi
```

- `matched`: one ask and one crossing bid per pair.
- `resting`: all asks remain open, measuring live-book and reservation growth.
- `cancel`: post all asks, then cancel them in a second pass.
- `multi`: matched pairs distributed across four instruments.

Each shape is measured through the in-memory engine and SQLite gateway, then hash-verified and recovered. These are shape-specific smoke profiles; the long-cycle stress workflows remain the scale-certification gates.

To compare opt-in HTTP request observation overhead, use the real Uvicorn loopback harness (not `TestClient`):

```bash
python -m marketworld.benchmarks.request_observations run --output-dir runtime/request-observations --requests 500 --pairs 3
```

It runs low-load, sequential `/api/v1/protocol` requests in balanced paired orders with the bounded batch writer enabled, and writes raw per-run JSON plus a summary. Pass `--observation-mode synchronous` to reproduce the preserved per-request-wait baseline for an equivalent control run in a new output directory. Results do not represent remote network or concurrent production traffic; current resource limits and evidence boundaries are in [the HTTP observations benchmark note](docs/http-request-observations-benchmark.md). The command is opt-in and performance measurements are not run by tests.

```bash
python -m marketworld.benchmarks.checkpoints --pairs 50000
```

### Full Storage Next archive scale certification

Install the optional codecs, then create a new synthetic workspace (never point at a real run):

```bash
python -m pip install -e ".[dev,storage-next]"
python -m marketworld.benchmarks.archive_scale --workdir runtime/scale-100k --pairs 50000 --codec zstd
python -m marketworld.benchmarks.archive_scale --workdir runtime/scale-1m --pairs 500000 --codec zstd
```

Use `--workload multi`, `resting` or `cancel` for the other supported shapes. Matched/multi/cancel produce two actions per pair; resting produces one. The harness creates and retains the source DB, full .mwn, restored DB and JSON reports. Four fresh subprocesses isolate generation, archive creation (including its verification restore), standalone restore and independent state-fingerprint comparison. Stage reports include RSS where supported and sampled logical workspace file sizes including staging and sidecars. Sampled peaks are lower bounds, not hard quotas or filesystem allocated size. See [Storage Next](docs/storage-next.md) for gates; no production reclaim, migration or million-action success is implied.

The `storage-next-scale` CI workflow schedules 100k matched, 100k multi, 20k resting and 20k cancellation actions. The 1m run stays explicit (local or manual dispatch when available).

The one-million-action stress workflow is intentionally manual-only because it is a long-running certification gate. GitHub exposes `workflow_dispatch` after the workflow is present on the repository's default branch; until then, run the local command below.

```bash
python -m marketworld.benchmarks.checkpoints --pairs 500000
```

The current uncompressed checkpoint budget is 64 MiB. Profile v8 completed one million durable actions on product baseline 272fade: 500,000 fills, approximately 369.64 MB of database bytes reported by recovery, and a 6.28 MB uncompressed checkpoint. Both recovery paths matched exactly. This paragraph is the historical V6 baseline; later V8/V9/V10 million-scale results are documented in performance-baseline.md. That workload uses one instrument and two participants, so it does not certify more complex market shapes. Do not weaken the size limit without measuring restore memory.

For local evaluation, enable `--equity-sample-interval-ticks` when creating a run (it must divide the duration), complete the run with `advance-run`, then use `marketworld evaluate-run --run-id demo --participant-id buyer --include-curve`. See [evaluation contract](docs/evaluation.md).

## Participant protocol

- `GET /api/v1/runs/{run_id}/observation`
- `POST /api/v1/runs/{run_id}/orders`
- `POST /api/v1/runs/{run_id}/orders/{order_id}/cancel`
- `GET /api/v1/runs/{run_id}/receipts/{action_id}`

Mutating requests require a run-scoped Bearer token and a unique `Idempotency-Key`. An optional `expected_revision` rejects actions based on stale observations. A repeated key with the same request returns the original receipt; reusing it with a different payload returns HTTP 409.

## Design principles

- **Determinism:** integer logical ticks, stable event ordering, seeded random streams, replayable transitions.
- **Modular monolith:** domain boundaries without premature microservices.
- **Accounting correctness:** integer currency minor units, reservations, atomic preflight/commit, balanced journal.
- **Evidence integrity:** compact normalized records, content hashes, and a hash-chained timeline.
- **Storage discipline:** no full market snapshot copied per action; runtime data is separate from archives and scratch.
- **Independent evaluation:** multiple independent metrics; composite score remains optional.

## Technology

- Python 3.12, FastAPI, Pydantic v2, Uvicorn
- SQLite (stdlib `sqlite3`) with WAL and replayable timeline
- Pytest, Ruff, Mypy
- React + TypeScript planned for the operator interface

Redis, Kafka, Kubernetes, SQLAlchemy, and microservices are deliberately not introduced without measured need.

## Repository hygiene

Never commit credentials, local databases, run archives, caches, virtual environments, or generated benchmark outputs. Use `.env.example` as a configuration template and keep real secrets outside Git.


## Offline archive and restore (v1)

Stop the API and other database writers before archiving. These commands take a consistent SQLite backup, validate the database and recover all runs before publishing a compressed ZIP. No source files are deleted. The archive includes all runs and participant token hashes; treat it as private experimental evidence.

```bash
marketworld archive-db --output archives/experiment.zip
marketworld restore-db --archive archives/experiment.zip --output runtime/restored.sqlite3
```

`archive-db` reads `MARKETWORLD_DATABASE_PATH` (default `runtime/marketworld.sqlite3`). Restore always targets a new filename; neither command overwrites an existing file. Restore has a default 2 GiB uncompressed database limit, adjustable via `--max-bytes`. Use a local filesystem supporting hard links, such as NTFS or ext4. Temporary staging requires approximately one additional database copy plus the compressed archive during creation. Only use trusted archives; internal SHA-256 is corruption detection, not a signature or proof against coordinated tampering. Automatic retention and remote archive storage are not provided. Explicit offline reclamation is available below. See the current iteration report for verification and measurements.

### Archive a single terminal run

```bash
marketworld archive-run --run-id experiment-001 --output archives/experiment-001.zip
marketworld restore-db --archive archives/experiment-001.zip --output runtime/experiment-001.sqlite3
```

This requires the current schema (v8) and a completed or failed run. Stop database writers first. The exporter streams only the selected run's raw records into a fresh database inside one consistent source read transaction, then checks its original timeline head and uses the normal archive/recovery verification path. It does not regenerate hashes, include other runs, or remove the source. Restore publishes a new standalone database, not a merge into the active database. The isolated trade dictionary benchmark is experimental, not a product schema change:

```bash
python -m marketworld.benchmarks.storage_dictionary --database runtime/experiment-001.sqlite3 --json-output dictionary-profile.json
```

### Explicit offline archive-backed reclamation (schema v8)

Keep two independent trusted archive copies, preferably on separate physical devices. Stop all writers. Preview first:

```bash
marketworld reclaim-run --run-id experiment-001 --archive archives/experiment-001.zip --backup backups/experiment-001.zip
```

Only adding `--apply --confirm-run-id experiment-001` removes hot rows in a transaction. Both archive byte checksums must match; a standalone restore must validate; every original field must match under the source lock. `marketworld list-archived` lists local archive references and prevents reuse of reclaimed IDs. Run `marketworld optimize-db` separately to reclaim pages. Two distinct files on one device do not protect against device failure. Keep both copies after reclamation. No automatic deletion is scheduled. Archive/restore requires staging disk space, trusted offline files and the documented restore size limit. Windows and million-action reclaim remain unverified.

### Isolated timeline and index layout comparison

```bash
python -m marketworld.benchmarks.storage_layout --database runtime/experiment-001.sqlite3 --json-output layout.json
```

Stop writers first. Three repeated, rotated-order physical layouts compare TEXT, dictionary IDs, and dictionary IDs plus timestamp dictionary. Includes normalized trades, original idempotency unique index, symbol table and its index. All rows must decode identically, indexed receipts must match, and duplicate action IDs must fail. Bulk-load and scan timings are not production gateway throughput. Production schema stays v8.

### Storage Next — primary storage development line

Storage Next is the approved storage development direction. Its first delivered component compares adaptive column encoding and typed row encoding with Deflate, Zstandard and LZ4 on the same SQLite timeline/trade evidence. SN1 adds full logical database archives and standalone verified restoration; that archive format remains a candidate for production reclamation. On `work/storage-next`, V10 is the normal CLI/HTTP backend, while V8 remains the compatibility and correctness reference. V10 release certification and migration promotion remain incomplete; V14/V16 are not promoted. Zstandard is the initial preferred cold codec, with other codecs retained as measured comparisons. See [docs/storage-next.md](docs/storage-next.md) for the current gates.

```bash
python -m pip install -e ".[storage-next]"
python -m marketworld.benchmarks.event_blocks --database runtime/marketworld.sqlite3 --json-output blocks.json
```

Stop writers before running. Use a disposable test database or a verified standalone archive restore. See [the iteration handoff](docs/iteration-storage-next-2026-12-01.md) for limitations, validation and next gates. The default installation does not require either optional codec.

### Storage Next full logical archive (SN1)

Stop all writers. Use a schema-v8 database and a local filesystem supporting hard links.

```bash
marketworld archive-next --output archives/full.mwn
marketworld restore-next --archive archives/full.mwn --output runtime/restored-next.sqlite3
```

The default codec is Zstd (install the storage-next extra); `--codec deflate` requires no optional dependency. `archive-next` reads MARKETWORLD_DATABASE_PATH. The versioned .mwn container preserves all six logical V8 tables, checks every raw field against a fresh reconstructed database, and retains the source. The archive directory entries reference external old archives; their contents are not bundled. The new format can be selected explicitly for terminal-run reclamation via `reclaim-run --format next`; the candidate requires Linux/Windows and scale acceptance before production use. Legacy ZIP remains the default. Restore always publishes to a new filename. Default input block budget 8 MiB and 4096 rows; adjust --block-bytes (up to 64 MiB) and --block-rows. The default --max-bytes 2 GiB caps the stored stream and conservative decoded scalar bytes, not physical SQLite/WAL or total process RAM. Staging requires a restored database and its temporary files. Treat archives as private trusted evidence, not signed proof. See [wire format](docs/storage-next-format-v1.md) and [SN1 handoff](docs/iteration-storage-next-sn1-2026-12-01.md).


### Optional native block kernel

The Python reference remains the default. For developers measuring the Rust candidate:
```bash
python -m pip install maturin
maturin build --manifest-path native/block-kernel/Cargo.toml --release --out dist
```
Install the resulting wheel with pip. Set MARKETWORLD_BLOCK_KERNEL=rust explicitly to select it (missing/incompatible native module fails closed). No native compiler or wheel is required for the default installation. Kernel 0.2 supports whole-column block encoding/decoding; MARKETWORLD_BLOCK_KERNEL=rust-bit selects the earlier bit-only comparison. Python owns archive orchestration, constraints and verification. Install the matching 0.2 wheel for the rust backend. Build artifacts and Rust target directories are not product data. Compare using python -m marketworld.benchmarks.native_blocks --database runtime/marketworld.sqlite3 --json-output native.json. See the current iteration report for actual CI results.

Storage Next restore results now report `restore_stage_seconds` for manifest, verified decode/insertion/commit, pre-recovery evidence, integrity/recovery and post-recovery evidence. The compressed stream is hashed during decoding and checked before the staging transaction commits; no second compressed-stream read. Insertion uses bounded batches, preserves timeline trigger order and does not bypass constraints. Restore refuses existing SQLite sidecars. Continue stopping all writers; stage/disk and peak memory are not hard-capped by batch limits.

Archive restore additionally reports `recovery_detail_seconds` (SQLite integrity/FK, hash chain, other recovery). The recovery comparison workflow pins the prior code SHA and checks full exported state across fresh processes on the same offline synthetic source; timing excludes database open and state hashing.

The matching engine now stages touched ledger state and balanced journal entries once per order, applies the prepared result under the exchange lock and retains all existing validations. This does not change durable SQLite semantics. See the latest iteration handoff for verification status and limitations.


### Storage Next terminal-run archive and reclaim (candidate)

Stop all writers before archiving or reclaiming. Create a new isolated terminal-run archive:

```bash
marketworld archive-next --run-id experiment-001 --output archives/experiment-001.mwn
```

Copy it to a distinct trusted backup file (preferably another device). Preview:

```bash
marketworld reclaim-run --format next --run-id experiment-001 --archive archives/experiment-001.mwn --backup backups/experiment-001.mwn
```

Only after acceptance and independent backup retention, append `--apply --confirm-run-id experiment-001` to the same command to delete that run's hot rows. Use `marketworld optimize-db` separately to reclaim physical pages. Existing archives remain untouched. Restore either .mwn copy to a new database with `restore-next`. File equality is not a guarantee against later deletion, device failure or filesystem crash; never use hard links as the two copies.

Synthetic end-to-end measurement (new workspace only):

```bash
python -m marketworld.benchmarks.reclaim_next --workdir runtime/reclaim-lab --pairs 5000 --codec zstd
```

This reports hot database/WAL/SHM sizes before reclaim and after physical optimization, both cold copies' sizes, and recovery equivalence from the backup. It intentionally retains the restored verification database and reports; the reported steady-state hot+cold total excludes those artifacts. No automatic production cleanup.

### Storage Next online-sealing development candidate

The first SN3 component is a bounded, versioned, single-run sealed range and a transactional shadow catalog. It is **not** the authoritative online store. Existing V8 writes, reads, checkpoints and idempotency are unchanged. Measure the candidate with a new synthetic directory:

```bash
python -m marketworld.benchmarks.seal_profile --workdir runtime/seal-lab --pairs 5000 --workload multi --codec zstd
```

The report compares the complete shadow SQLite file (including block metadata) with source timeline/trade/index pages where SQLite dbstat is available. It verifies every original typed row and contiguous range boundaries. Source evidence remains intact. The result is a projection, not actual online space reclaimed: the sealed idempotency index, checkpoint anchors and unified read path are not yet implemented. See [SN3 design](docs/storage-next.md).

### Isolated V9 hybrid storage candidate (SN3.1)

```bash
python -m marketworld.benchmarks.hybrid_profile --workdir runtime/hybrid-lab --pairs 5000 --workload multi --codec zstd --seal-percent 90
```

This creates a new synthetic V8 source, a physically compacted V9 candidate and a reconstructed V8 verification database. The candidate transaction retains compressed timeline/trade blocks and exact action locators, removes duplicate historical rows only from the copy, and retains the hot tail and checkpoints. The raw reader spans both ranges. A separate reconstruction restores all V8 evidence and invokes normal semantic recovery; the benchmark requires matching six-table digests, journal-inclusive state fingerprints and unchanged source bytes. The file-size comparison includes the locator and physical VACUUM, but excludes temporary peak disk and the retained verification copies.

Do not point the existing API or SQLiteStore at V9: current V8 production code rejects it. No in-place migration, live V9 writer, direct V9 replay or automatic sealing has been enabled. New tests and CI are configured, acceptance pending.

### Reference market and scenario pack v1

Run an isolated scripted reference market (not an AI competition):

```bash
python -m marketworld.scenarios.reference --manifest scenarios/reference-liquidity-halt-v1.json --workdir runtime/reference-demo
```

The strict versioned manifest declares instruments, logical duration, fees, equity sampling, seed, typed trading-halt events and the quoted-noise-v1 policy. The reference provider and taker use the normal participant gateway and ordinary durable submit/cancel receipts. A seeded bounded integer midpoint walk and independent side stream generate trades. The completed world is verified on restart and reports independent equity metrics, market summaries, action/fill counts, elapsed time and database size. It retains canonical manifest and evidence; plaintext credentials are not exported. Use a new workspace. This is an initial reference workload, not a calibrated market, externally paced participant runner or certified leaderboard.

### Information-theoretic storage diagnostics

```bash
python -m marketworld.benchmarks.entropy_profile --database runtime/reference-demo/market.sqlite3 --run-id reference --codec zstd --json-output runtime/reference-entropy.json
```

Use the storage-next extra for Zstd. This reads a bounded ordered sample of each event table and reports per-field empirical value entropy, first-order conditional entropy, integer-delta entropy, byte entropy, cardinality and measured independent scalar/column compression costs. No raw values are exported. Sample entropy is biased for high-cardinality fields and excludes model/format/index overhead; it is not a guarantee of compression ratios. Existing v1 wire format is unchanged.

### Interactive entrant decision windows v1

The first external integration uses synchronous JSONL over stdin/stdout. Run the example client:

For HTTP participants, the standard-library [`MarketWorldClient` reference SDK](docs/entrant-sdk.md) covers observation, order submit/cancel, private fills, live orders, and durable receipts. The SDK uses HTTPS off loopback and requires callers to reuse the same idempotency key after an uncertain write outcome.

```bash
python examples/decision_client.py --manifest scenarios/reference-liquidity-halt-v1.json --workdir runtime/interactive-demo
```

Replace the example's decision policy with any AI/Harness or tools. The market process can also be started directly with `python -m marketworld.scenarios.windows --manifest ... --workdir ...`. Each request provides a protocol version, round, logical tick, action budget, participant observation and prior own receipts; reply with matching round/revision and a list of submit/cancel commands (empty means hold). Up to 16 actions per window; replies are bounded to 65,536 characters. The operator controls the process and private workspace, not the entrant's model architecture. The isolated quote provider is not a realistic calibrated market or a multi-entrant market. No hard wall-clock deadline, restartable window controller, external sandbox or formal leaderboard acceptance yet. A malformed reply aborts before executing its entrant actions; already committed background evidence remains. Do not expose the operator manifest or DB to contestants. See [decision protocol](docs/scenario-events.md).

### Hybrid single-pass read comparison

```bash
python -m marketworld.benchmarks.hybrid_read_compare --database runtime/hybrid-lab/hybrid.sqlite3 --run-id profile-persisted --json-output runtime/hybrid-lab/read-compare.json
```

The isolated V9 evidence reader now streams events and associated fills in a single traversal. The offline V8 reconstruction uses FK-safe insert batches with combined row/byte budgets; it still verifies original recovery and table digests. The paired profiler alternates separate scans and merged scans on the same read snapshot, reports actual decode counts and median time, and checks exact typed stream digests. It does not measure direct V9 market replay, and new measurements are pending.

### Independent batch experiments

Activate the installed Python environment, then run the included two-policy/two-seed example:

```bash
python -m marketworld.scenarios.batch --plan examples/batch-plan.json --workdir runtime/batch-demo
```

A batch plan declares cases, explicit seeds and arbitrary operator-supplied argv arrays. Replace the reference-agent commands with your Harness adapters; use an absolute interpreter path if the installed Python is not on PATH. Each trial launches one fresh process in its own agent working directory, uses a fresh independent market, applies an equal per-window wall-clock deadline, and saves its own world evidence. By default, the child receives a minimal launch environment and private HOME/temp paths; it does not inherit operator credentials. To pass a contestant's own provider key, add only its variable name to that entrant's `environment_allowlist` (for example `OPENAI_API_KEY`) and keep the value in the operator environment or secret store. Set a safe `environment_revision` label (for example `v1`) whenever the allowlist is nonempty, and bump it after rotating credentials or changing provider configuration. The runner fingerprints and reports this operator-supplied label, but cannot detect a secret/configuration change if the operator leaves the label unchanged; use an immutable secret-store version or other controlled revision and update the label on every change. Secret values are never hashed or written. Never put a key value in the plan. The allowlist cannot pass `MARKETWORLD_*` or reserved launch variables. This reduces accidental environment leakage; it does not restrict file access, create an OS sandbox, or contain child processes. The operator must enforce actual OS isolation and private manifest/DB access before using untrusted entrants. Commands are never taken from contestant replies, never passed through a shell, and not copied to the report. No implicit retry. The batch report and incremental trials.jsonl retain all statuses and independent metric summaries. Undefined/failed/timed-out trials receive no fabricated score; CLI returns nonzero if any is unscored. No leaderboard rank, calibrated fairness or production process-tree resource limit yet.

### Direct hybrid recovery and exact compact locator comparison

```bash
python -m marketworld.benchmarks.hybrid_advanced --workdir runtime/advanced-short --pairs 5000 --identifiers short
python -m marketworld.benchmarks.hybrid_advanced --workdir runtime/advanced-long --pairs 5000 --identifiers long
```

The V9 read-only semantic adapter reuses the current RunManager, checkpoint restoration and original event hash rules without creating a V8 DB. The V10 fingerprint-locator research variant stores eight-byte BLAKE2b fingerprints plus sequence numbers, always verifies complete original IDs, and independently certifies collision buckets. It is explicitly version-fenced and not a replacement for V8 or a default V9 index. Both layouts can be rehydrated to V8. See performance-baseline.md for actual results: V10 is substantially smaller for long IDs, but the initial random point path and direct hybrid recovery were slower than the V8/text-index comparators. A duplicate-read fix was submitted after measurement; its benefit requires same-scope retest. No production migration.

### Million-action single-source certification

```bash
python -m marketworld.benchmarks.million_certification --workdir runtime/million-lab --pairs 500000 --codec zstd
```

One million durable actions means 500,000 matched pairs/fills over four instruments. Generate once; archive and independently restore V8, build V9 and V10, recover each representation in a fresh subprocess, and compare every recovered state with the live source fingerprint including journal digest. Report stage wall time, sampled gateway latency and throughput without tracemalloc, process RSS, exact table digests, retained file lengths, sampled workspace peaks, and independent correctness/performance gates. Fresh exclusive workspace only; synthetic source and all candidate/verification files retained. Workspace peak includes multiple representations and staging, not normal retained experiment cost. CI uploads JSON only. The initial one-million-action run is [46614923134](https://github.com/111ignore6/marketworld/actions/runs/46614923134), pinned to e8a51855; quality completed successfully, scale job in progress at handoff. No million-scale result is claimed before the final report exists.

### Private live-order lookup

`GET /api/v1/runs/{run_id}/orders/{order_id}` uses the existing observation scope and bearer authentication. Returns only the authenticated participant's live reservation: instrument, side, limit price, remaining quantity, reserved cash, logical tick and market revision. A filled/cancelled/missing or other participant's order returns the same 404. Historical action receipts remain available through the existing receipt endpoint. Exact lookup reuses the existing reservation dictionary; no new persistent index, full-book scan or per-order duplication. Existing JSONL decision protocol is unchanged.

First million-action run passed correctness; actual capacity and timing in [performance-baseline.md](docs/performance-baseline.md#first-completed-one-million-action-certification). Storage passed core targets, throughput/recovery/lab peak did not. Direct single-run V9 build candidate and same-source comparison:

```bash
python -m marketworld.benchmarks.direct_build_compare --workdir runtime/direct-build --pairs 50000
```

No original file deletion or production migration. Direct build does not create a full source clone and does not VACUUM; current comparison is experimental. Private restore staging uses rollback journal with full sync, not production WAL.

### Optimized million-action retest

```bash
python -m marketworld.benchmarks.million_certification --workdir runtime/million-direct-lab --pairs 500000 --codec zstd --construction direct
```

The direct mode constructs V9 and V10 independently from the original V8 source, retains the same archive/restore and fingerprint checks, and avoids clone/conversion VACUUM stages. Original clone mode is still the CLI default for comparison. All synthetic representations retained in the fresh workspace. Second pinned run [46636191125](https://github.com/111ignore6/marketworld/actions/runs/46636191125) completed; its V10 query-plan regression was fixed and the third million run verified recovery in 47.10s. First 100k direct build comparison saved ~79% additional sampled build disk, but final file ~6% larger. See performance-baseline.md.

### Private execution feed (HTTP v1)

`GET /api/v1/runs/{run_id}/fills?sequence=1&trade_index=0&limit=128` returns only the authenticated participant's own fills (including passive resting-order execution), with own order ID, side, instrument, price, quantity, execution tick and durable event/trade coordinates. Requires persistent V8 storage and the observation scope. No counterparty IDs or counterparty order IDs in this feed. Use the returned next_sequence and next_trade_index together for the next request; a page can be empty while has_more is true because each request scans at most 2048 timeline sequences. At the current head, retain the returned cursor and poll later. Limit 1..256, one additional matching row used to detect pagination. No new stored notifications, secondary index, or per-participant history copy. This is polling, not server push; the existing JSONL decision protocol is unchanged.

### Information-aware external experiments (opt-in JSONL v2)

```bash
python -m marketworld.scenarios.batch --plan examples/information-batch-plan.json --workdir runtime/information-batch-demo
```

An optional case information file selects `marketworld-decision-window-v2.1` instead of v1.1. The operator-only information plan separates scheduled release time from quote-midpoint effect time, including public or entrant-tagged synthetic messages. A window receives only due messages, plus private own-side execution updates from the existing durable fill cursor (up to 256 per window, with backlog cursor and has_more). Reply with the exact protocol, round and observed revision. Both revisions restrict receipts to own-side fields. Start a fresh batch after upgrading from v1 or v2. No future schedule, numeric effect or full information file is sent over the protocol. The private information sidecar and its hash in the report support inspection; the market hash chain certifies market actions, not independently the exact news delivery transcript. The isolated single-entrant synthetic quote world is not a calibrated market, multi-entrant information-asymmetry test or security sandbox.

### Verify independent entrant builds

Trusted operator batch plans may declare non-secret local entrant build files
and their SHA-256 digests in `artifacts`. The commitment binds the declarations;
file contents are checked before admission, each launch, and scoring. Reports
include digests, not private paths. This is not code sandboxing or model/runtime
attestation. See the [entrant contract](docs/scenario-events.md#declared-entrant-build-artifacts)
and two independently authored [demonstration entrants](examples/entrants/README.md).

### Queue independent batches through the control service

On Windows, `marketworld-control --root ./data create-batch --request-id test-1
--plan examples/batch-plan.json` registers a preflighted private plan rather
than a custom command. Start the supervisor with `--until-idle`, and inspect
`marketworld-control --root ./data batch-status RUN_ID` or the authenticated
HTTP batch endpoints. For a terminal batch use `marketworld-control --root ./data
batch-evaluate RUN_ID` to recompute scores from durable market evidence, not the
entrant report. See [control-plane contract](docs/CONTROL-PLANE.md#registered-independent-batches).

### Operate, inspect and resume an independent batch

Run from the installed Python environment in the repository:

```bash
python -m marketworld.scenarios.batch --plan examples/information-batch-plan.json --workdir runtime/operator-demo
python -m marketworld.scenarios.batch_status --workdir runtime/operator-demo
python -m marketworld.scenarios.batch --plan examples/information-batch-plan.json --workdir runtime/operator-demo --resume
```

New workspaces contain an operator-only batch-identity.json, one atomic result.json per attempted trial, a derived trials.jsonl and final batch-report.json. Resume requires the identical plan and canonical seeded manifest/information fingerprints. Completed/failed/timed-out trials are retained; an existing trial directory without a terminal result becomes interrupted (unknown elapsed time, no metrics), and only unstarted trials execute. Completed result records are cross-checked against the saved world report and DB existence, not a new full semantic verification. No recovery of a running agent's internal state or automatic retry. Legacy workspaces without this catalog cannot resume. A leftover .operator-lock requires operator confirmation that prior controller and descendants have exited before manual removal; never remove it to start competing controllers. The directory must be private and operator-trusted.

The final report adds case_comparisons: five independent metric rankings by mean over the same seeds only when the entire case cohort is scored; ties share competition rank. Incomplete cohorts retain coverage and descriptive jointly scored paired differences/wins/ties/losses but receive no ranking. No composite or cross-case rank, inference, or official competition certification. status is a read-only best-effort snapshot and can be used while a batch runs.

### Incremental sealing (offline candidate only)

The existing isolated V9/V10 candidate can advance its sealed prefix against the exact same committed single-run V8 source using `marketworld.storage.hybrid_incremental.extend_sealed_prefix`. This is an explicit research API, not a production writer: a single rollback-safe transaction preserves the old compressed blocks, builds only newly sealed ranges, compares original hot evidence before deletion, validates all raw evidence, exact locator mappings, metadata, catalog coverage and FK/integrity before committing. No V8 mutation, clone, VACUUM or automatic migration. Freed pages remain reusable inside SQLite; file length need not decrease. Compare against a fresh direct build:

```bash
python -m marketworld.benchmarks.incremental_seal_compare --workdir runtime/incremental-v10 --pairs 50000 --compact
```

Use only offline operator-owned candidate files. Full verification remains O(history); live append and delta-only certification are future work.

### Committed-source hybrid replica sync

An offline single-run V9/V10 candidate can now follow new committed V8 evidence via `marketworld.storage.hybrid_sync.sync_hybrid_suffix`, then extend its sealed prefix. Source and candidate must be different files; participant/archive metadata fixed, historical checkpoint overlap exact, old head must be an ancestor. Full source-snapshot equality and rollback checks before candidate commit. Existing sealed blocks retained. This is a research replica path, not an online hybrid writer. Incremental extension defaults to per-block hot page reclamation within one transaction. Second million revealed and reproduced V10 locator query-plan regression; fixed join order, third full run [46703524748](https://github.com/111ignore6/marketworld/actions/runs/46703524748) completed with exact state and evidence equality. See performance-baseline.md for actual measurements and limitations.

### Experimental independent hybrid writer

After explicitly building a V9/V10 candidate for one existing run, use the operator-only context-managed API. Do not use a production file or allow another writer to open the same candidate.

```python
from pathlib import Path
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot

with open_hybrid_manager(Path("candidate.sqlite3")) as manager:
    # Authenticate with the existing participant token, then use RunManager.
    # New orders and checkpoints no longer require the original V8 source.
    head = manager.checkpoint_run("your-run-id")

seal_hybrid_hot(Path("candidate.sqlite3"), "your-run-id", through_sequence=head)
```

The separate seal operation uses full verification and rollback, not concurrent live compaction. Experimental DELETE/FULL durability; V8 remains the production default. No automatic migration, no new run creation in the hybrid session. Cooperative lock does not protect against other raw SQLite/maintenance tools. To compare three independent write/restart/seal cycles:

```bash
python -m marketworld.benchmarks.hybrid_writer_compare --workdir runtime/writer-lab --pairs 2000 --cycles 3
```

Third million-action full run recovered V10 in 47.10s (previous 1233.61s); all evidence/state gates passed. See performance-baseline.md for still-unmet performance gates and the new candidate limitations.

### Experimental explicit atomic action groups

```python
from pathlib import Path
from marketworld.market.models import Side
from marketworld.storage.group_commit import Submit, open_group_writer

with open_group_writer(Path("candidate.sqlite3"), "your-run-id") as writer:
    receipts = writer.commit((
        Submit("participant-token", "action-1", "order-1", "ACME", Side.BUY, 100, 1),
    ))
    head = writer.checkpoint()
```

Group 1..256 ordered actions, one FULL-sync rollback-journal transaction. Receipts returned only after successful commit. After failed/uncertain group close and recover; retry original action IDs, not a new identity. Ordinary rejected orders are durable receipts. This is an operator-controlled explicit group, not automatic HTTP batching, and requires an existing isolated candidate and cooperative exclusive writer session. No production migration. Benchmark:

```bash
python -m marketworld.benchmarks.group_commit_compare --workdir runtime/group-lab --pairs 2000 --repeats 3
```


### Optional StorageLab research

`python -m marketworld.benchmarks.storage_lab --workdir runtime/lab-local --pairs 5000` compares a fresh SQLite lab import against the verified source. Optional `.[storage-lab,storage-next]` enables PostgreSQL, MySQL and DuckDB; the server engines require dedicated empty mwlab_* databases, never production. CI starts disposable server containers for S0/S1. Default installation and portable distribution policy remain server-free. See [StorageLab contract](docs/storage-lab.md). No results claimed before complete verification.

See [Storage Next locator range and historical authentication results](docs/iteration-storage-depth-2026-12-02.md) for the opt-in index, block proofs and external anchor publication.

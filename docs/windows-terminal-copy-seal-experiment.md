# Immutable-source compact terminal seal research

The current terminal seal rewrites and removes hot rows inside one FULL/DELETE
transaction. SQLite must retain original changed pages in the rollback journal
until commit; journal_size_limit or a smaller cache cannot safely cap a live
rollback journal. Repeating the existing standalone seal in small transactions
would repeat complete semantic recovery and full chain/locator audits, increasing
time with the number of chunks. This separate candidate instead streams a new
compact file from the old authoritative **read-only** source. It does not change
any production path or existing benchmark resource/score barrier.

## Safety boundary

- Explicit standalone V14 exact known schema only (no extra metadata/table or
  schema migration); completed sole run, actual nonempty hot suffix, DELETE
  journal, incremental auto-vacuum. Reject symlink input, SQLite sidecars,
  unsupported schema or missing/invalid/out-of-range evidence. Source cooperative
  operator lock and pinned query-only snapshot; all other writers/file
  replacement must be excluded, same boundary as existing hybrid writers.
- Complete source semantic recovery and chain/catalog/locator validation before
  construction. Fresh empty schema; switch to FULL/DELETE **before** copying any
  authoritative rows. Copy exact non-event metadata and previous sealed blocks.
  Encode hot rows one bounded 1024-row block at a time using existing typed
  byte-exact source round-trip and same incremental k-way locator algorithm.
  No old hot-row clone inside target; no large old-page rollback journal.
- Compare every metadata field/type and original sealed block bytes. Verify
  zero hot timeline/trades and zero freelist; independently reopen candidate
  and fully recover/verify state, journal digest/count, checkpoint, balances,
  complete hash/locator and head against original. No shared evidence cache.
- Only then atomically **publish a new file without overwriting** via existing
  same-directory fsynced hard-link routine. Original stays authoritative;
  no replacement/rename/deletion. A normal failure removes private staging;
  hard process death may leave an unpublished private directory but cannot
  publish a partial file or alter source. Test actually exits child process 77
  during target transaction, verifies raw source/recovery, cleans only its own
  unpublished staging and retries a new independent build.
- Keeping both source and candidate deliberately consumes more *retained* disk
  until a separate, explicitly authorized and verified replacement policy.
  This experiment evaluates **peak** workspace, not final-retained improvement.

## Windows actual acceptance

Dedicated branch experiment/windows-terminal-copy-seal-pair generates one
actual 100-company/1000-background supply_crisis seed42 world. It declares
a short diagnostic terminal tick 121 **at genesis**, executes all 120 real
causal windows (original 360-window world's prefix), with genuine cash-only
participant observations, finite background matching, group256, inventory-v1
depth4, zstd-9, FULL/DELETE, exact equity-history checkpoints and one actual
terminal advance. No jump, score or claim about a formal 360/600-window trial.

Source hot SQL submit/cancel and fill counts must match execution receipts,
and source complete terminal state and journal digest/count are retained.
Both independent arms start from identical immutable input clones generated
once. Ordinary seal+incremental compaction+independent final recovery vs copy
seal+independent candidate recovery. Strict parity of source SHA, complete
state/journal/head, exact raw typed SQL metadata, **all** compressed block
fields/payload bytes, k-way locator metadata/payload bytes, zero hot/free
pages, original retained/unmodified. No action counts inferred from head.

Parent monitors each arm's total directory (including source AND candidate and
all SQLite sidecars), working set and sidecars every 100ms. Separately monitor
whole experiment including extra master fixture, enforce 1GiB for
both; child fixture cap420s, each arm cap300s, all attempted once, aggregate
1020s child budget (~17min), job cap28min. Completed arm directory removed
only after retaining aggregate evidence; source master stays until both complete.
Input clone setup outside timed seal but its bytes always included in arm
footprint. No retries, only summary.json uploaded; no raw DB or credentials.
Local smoke uses six real 100/1000 windows and cannot establish native pass.

## First actual Linux evidence

One identical completed source from the earlier 30-window sustained matching
diagnostic (46,466 real actions/7594 fills, then explicit end jump, not a formal
trial): input 17,125,376 B, exact head47,530/journal8595, final target DB
3,510,272 B for both. All 11 parity gates, exact compressed block digest and
locator bytes matched. Sampled total workspace 32,238,832→20,635,648 B
(-36.0%); sidecar 15,113,456→34,304 B; RSS206,974,976→212,684,800 B.
Measured seal/compaction/recovery wall25.174→28.874s (+14.7%); separate kept
source17,125,376 B makes final retained pair20,635,648 B. No inference about
million-action peak or end-to-end speed. Native true 120-window pair required.

The final native harness additionally reconciles exact hot submit/cancel SQL
counts and hot fill rows from the live fixture against independently verified
sealed locator identity cardinality and sealed fill cardinality. The fixture
has only registration genesis before the first formal window. The copy
candidate checks the exact original hot event-type/identity scope and
validated locator growth; it never treats a sequence number as an action.

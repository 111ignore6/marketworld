# Endogenous local participant active replay source correction v1

Base exact 7f7a5beed4af0a8c42a8d1e3096720893ec3455b. The actual first hosted
Windows participant block 52465101195 remains RED: HOLD completed actual
180 decisions and ACK; A host and client exited 1 after 1263.8138652 seconds,
while HOLD host took 916.8141332 seconds. External primary and selector were
never launched for A; B and RANDOM remained unattempted. The safe archive
does not expose A's actual internal host/client failure phase or category.
**These source corrections do not diagnose that actual failure or authorize
an actual rerun.** No seed, nominal world, market, DB, CI, or participant
policy changes occurred here.

Two active-only avoidable replay costs were identified in the exact source:

1. `_actual_own_orders` queried every historically submitted ID at each
   observation (each lookup checks the committed durable head). The old
   qualification/default path remains unchanged. Only the new trusted-local
   profile prunes a candidate *after* its actual scoped
   `OpenOrderNotFoundError`; all live/partial/unresolved-cancel orders remain.
   If any other scoped lookup fails, candidate mutation is not performed.
   The transport accepted-submit-ID registry and formal engine consumed-ID
   registry stay permanent and unchanged, so a pruned inactive identifier
   cannot later be legitimately reused/reactivated. All newly submitted
   IDs, including rejected ones, are still checked at the following cut.
   This is a candidate lookup optimization, not a guessed order state.

   Pure synthetic parity preserves the exact sorted own-order wire across
   partial fills, valid/invalid cancellations, rejected submits, complete
   fills and terminal. Five immediate-inactive synthetic submits per round
   over 180 decisions + terminal produced 81,450 old lookup calls and 900
   pruned calls. It is an upper-envelope lookup-count fixture, **not actual
   A activity, latency, speedup or performance qualification**.

2. `_verify_live_fee_pages` formerly invoked the independent sealed
   arbitrary-cursor API once per own receipt page of 256, repeating a
   complete immutable timeline reduction per page. The new local-only
   stream uses the exact separately reviewed helper and parity tests from
   165a3674c3ee278709549f5f2ae8cc343e4d5a7b, one terminal snapshot scan with
   bounded receipt-page buffer, same inclusive durable cursor and exact
   independent final cut. Host exhausts the iterator, requires increasing
   cursor, bounded page count and actual final page, then checks exactly
   equal independently reconstructed receipt list against all emitted 181
   cuts and exact final cursor. The original arbitrary-cursor method and
   default/qualification host loop remain untouched.

Pure tests: three own-order candidate parity/fail-closed/lookup-count tests
and four independently authored exact stream parity/auth/snapshot/buffer
tests passed in-memory against coordinated source on Python 3.12.16. Stream
fixtures cover 0/1/255/256/257/512/513/1025 own receipts, mid-event cursor
and a contradictory terminal cut. They do not substitute for actual
Windows source-runtime attestation, paid participant execution, terminal ACK,
independent actor replay or an observed end-to-end performance result.

No increase to the original host/decision/ACK budgets. Existing frozen
participant A/B, hold/random controls, source profile, market mechanism,
fee/carry law, free simulator, old portable and wire identities are not
modified. A next actual run requires separately reviewed exact composed
source, independent failure diagnostics, and a fresh authorized evidence
plan; preserve original RED and unattempted arms.

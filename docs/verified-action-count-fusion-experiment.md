# Opt-in verified action count projection during independent recovery

This is a separate experimental candidate after the externalized equity
history marker selective projection. It is **not** a default gate change.
The ordinary economy still independently scans normalized action records
after recovering the completed run. The opt-in keyword
experimental_verified_count_fusion=True on run_economic_trial arms
an internal read-only projection instead; no ordinary CLI, matrix settings or
participant API is changed. No source database mutation or write transaction
is added, and a failed audit cannot create a score.

A fresh, owned, query-only _HybridReadStore pins its read transaction from
admission through proof. The immutable expected roster and formal cutoff come
from the operator's existing world manifest (which is then independently
reconciled against restored genesis). Only the full catalog/hash/locator
verifier's actual normalized raw rows and fills contribute to fixed,
per-participant O(roster) counters. Every submission/cancellation, acceptance,
rejection derived from acceptance, and attached trade count is preserved;
preformal rows at or before the committed cutoff are excluded. Any entrant
action in prehistory, unknown participant, malformed tick or acceptance
fails. No cached sealed-prefix shortcut is permitted in this mode.

Counters become available only after all chain, catalog, locator, collision,
row coverage and committed head checks succeed. They are consumed once and
only on the same admitted reader, same pinned transaction, same SQLite data
version and head/hash. Transaction/savepoint changes are denied via a private
connection authorizer during the armed audit, and the guard is removed on
proof consumption or close. Non-owned/shared/writer snapshots are refused.
Subsequent verification invalidates any prior result; chain failure exposes
no counts.

RunManager still independently restores every required checkpoint, journal,
assets and state, with the existing fallback to older snapshots or complete
genesis replay. The operator still independently checks genesis allocations,
scope, score, terminal liquidation and continuous historical evidence,
and reconciles all durable action counts against live results. The count-only
optimization avoids a second decoded semantic timeline traversal on that
same verified snapshot; it is not a shortcut around state, accounting or chain
proof.

Tests use mixed sealed and hot actual fills/rejections, cutoff at successive
ticks, current/older/checkpoint-deleted genesis replay paths, explicit stale
transaction/data-version rejection, corrupt hot payload and sealed block/
locator, unknown participant and actual entrant prehistory rejection.
A real 120-day continuous prehistory + 180-window market is independently
replayed on the same completed DB both ways; a separate complete actual
180-window equity-history run verifies the opt-in path and unchanged results.
Native Windows timing and future adoption require independent measured evidence.

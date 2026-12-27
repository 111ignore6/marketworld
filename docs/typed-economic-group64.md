# Typed economic group default, versioned admission

The exact native full-quality shard4 failed a phase4 continuous 120-history
plus 180-formal cash control trial after 139/180 formal windows: 2,329
FULL DELETE commits consumed 170.025s wall / 2.031s CPU, under the fixed
180s trial budget. The matching CPU was only 8.47s; there was no concurrent
test contention within this isolated native shard. The candidate reduces
the number of per-window background transaction groups by resolving the
new typed registration default to the already supported group64, rather
than weakening SQLite durability or raising the deadline.

The previous default16 was serialized in every typed registry row at
registration. To preserve idempotency, new typed rows explicitly record
the top-level immutable economic_settings_defaults=group64-v1 version and
the resolved background_group_traders. Replaying an existing row with no
version uses the previous default16 for an omitted group; all other fields,
including the exact resolved group, still pass the registry's unchanged
configuration-fingerprint comparison. An old explicit 64 row with an
omitted group retry remains a conflict (because its original omission rule
was 16), and the same is true of new explicit16 rows retried with the new
omission rule64. Explicit groups in the existing 1..64 range remain
supported. Old sparse settings, if encountered during recovery, retain
the historical 16; a new-version row without its resolved group or with
an unknown version fails closed. No old row/fingerprint is rewritten.

The typed independent evaluation also checks the worker's reported group
against the immutable resolved settings, rather than silently admitting a
report with a different grouping. The committed v1–v3 matrix plans, ordinary
non-control CLI defaults and existing portable launchers are not changed.
The OpenAPI default is explicit in the regenerated TypeScript declarations.

The isolated native experiment branch/manual workflow attempts two actual
short-path clean registry worlds on the same runner: explicit group16
then omitted group64. Both use original phase4 12/50, continuous 120-day
traded history, 180 formal windows, normal cash, authenticated information
and T+2 statements, fixed 180s trial budget and 190s registry polling
guard. A separate 310s process guard includes the bounded independent
evaluation and proof; a stuck reference process is killed with its process
tree and does not prevent the other arm from being attempted. No retries,
no relaxed trial deadline, FULL DELETE remains unchanged. The underlying
economic matching connection explicitly asserts synchronous=FULL and
journal_mode=DELETE before starting ordinary as well as experimental matching.
Each completed arm must pass actual authenticated typed evaluation and the
read-only durable business/receipt/action/fill/checkpoint evidence audit.
Parity is only asserted when BOTH arms complete and all submitted metrics,
history and independent state digests match exactly; the actual FULL
commit count must decrease. If one arm times out it stays failed/unscored,
the other is still attempted and its independent outcome is retained,
but the pair is incomplete rather than a parity or speed claim.
Only the safe public aggregate is uploaded, not raw DBs or token/log data.


## Native Windows paired acceptance

The [native exact 16→64 comparison](https://github.com/111ignore6/marketworld/actions/runs/52124655876)
passed both separately hosted typed cash phase4 continuous 180-window
workers under unchanged 180s trial/190s poll bounds and FULL/DELETE.
Both had 31,205 durable operations, 5,374 fills, 32 equal checkpoint
markers, and all 13 independent semantic parity checks. SQLite commit
calls 2,697→1,287 (-52.3%), commit wall 3.661→2.434s; full trial
21.423→19.065s. These actual Windows arms had comparatively fast I/O,
not the earlier 170s sync-dominated host. The commit-count reduction is
stable across the local and native comparisons; no universal wall gain
or guarantee of every slow host is claimed.
[Public proof](economic-native-typed-group64-pair-2026-12-27.json).
The versioned resolution is integrated for new typed registrations,
explicit groups remain supported and earlier persisted fingerprints
are unchanged. The separate original matrix plan and ordinary direct
economic CLI defaults remain unchanged.

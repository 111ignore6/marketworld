# Exact grouped background action prefetch

This optimization does not change the economic world, roster, order-intent
algorithm, prices/quantities, decisions, accepted/rejected action semantics,
fee rules, checkpoint cadence, group size or transaction durability.

The V14 write store already supports transaction-local, one-shot exact negative
action probes. Each background cancellation group prefetches its exact action
IDs; each submission group prefetches candidate action IDs derived solely from
immutable trader ID/role and window (makers bid/ask; others act). Only absent
keys proven in the same active write group can skip a repeated exact lookup,
with the store's existing expected-head checks. Present/unprobed keys still
take the ordinary exact idempotency path. No market snapshot or action outcome
is cached; actual intentions are calculated sequentially against live state.

Previous-window order cancellation preserves the original three candidate slot
checks for every trader, even if a nonstandard caller changes roles. The
bounded internal RunManager lookup checks the current head before and after
reading the group (maximum 192 candidate pairs), validates observation scope,
run ID and actual private ownership; it does not disclose another participant's
order ID. Results retain exact candidate order. Mutations still require all
ordinary accepted-action and expected-head checks.

## Linux evidence: bounded real 100/1000 matching diagnostic

The identical 100-company / 1000-background, seed42 supply_crisis, depth4
inventory-v1, group64, V14 Lab, zstd-9 run executed only six real formal
windows then jumped to the configured terminal clock for replay and cash
baseline score reconciliation. **Not a completed 360-window benchmark.**
No new extreme was dispatched.

Both arms (profiled and unprofiled) independently recovered identical 5,520
submissions + 3,237 cancellations, 1,528 actual fills, zero rejected actions,
head 9,773, DB bytes 3,743,744; identical final state fingerprint
`c8311d445be0096157ee332abac255bf445e9941aee1fd31fb81229b56e0b197`
and canonical durable action/fill digest
`48f28aa98553ed5ab31ba22e4f17ee4bbacecf67f5a1cdf8c37e2446f5fffbf1`.
Cash-baseline equity metrics and liquidation were compared after reconstruction.

- Profiled matching+advance wall 14.741 vs 9.371 s; CPU 12.975 vs 8.243 s.
- Background execute cumulative 9.062 vs 4.911 s; SQLite execute calls
  51,066 vs 12,661; action_record 8,757 calls, 1.844 vs 0.120 s.
- Identical checkpoint encoding code also varied (5.297 vs 4.138 s),
  indicating shared-machine timing variation.
- Separate unprofiled pair matching+advance wall 7.555 vs 3.873 s;
  CPU 5.567 vs 2.702 s. Single paired diagnostic, not a Windows performance
  certification or extrapolation to the full extreme.

Automated full 30-day small economic A/B test disables the two optimizations in
its control arm and compares every durable submit/cancel record including
response and trades, state fingerprint, metrics, liquidation, and recovery.
Additional private-order test checks wrong scope, wrong run, hidden ownership,
bounds and stale-head refusal. 24 targeted tests passed.

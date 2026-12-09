# Storage architecture: what the evidence supports

This records the state of the storage decision after the memory investigation. Every
number here is measured locally unless marked as a projection.

## The candidates

| Layout | What it changes | Measured |
|---|---|---|
| V8 reference | the compatibility baseline: one table set, full rows | file family 559.6 MB at 1M resting/long |
| V14 default | block-packed timeline with a locator | 81.4% family reduction at 1M matched, 69.6% at 1M resting/long |
| V14 lab | reservation-history checkpoint codec on top | 86.5% at 1M matched, 69.6% at 1M resting/long; 20/20 screen groups clear 80% |
| Compact book | columnar book, slot heap, open-addressing id table | 120.1 B/order against 535.8 |
| Compact ledger | columnar reservations, same accounting rules | 116.0 B/order against 231.2 |
| Both together | — | 304.3 B/order against 697.7 through the real submit path |

## What is decided

1. **The lab codec stays the checkpoint candidate.** It wins wherever a checkpoint
   exists: 86.5% against 81.4% at 1M matched, 20/20 screen groups against 13/20. At
   1M resting neither layout can checkpoint inside the 64 MiB budget, so that
   workload does not distinguish them.
2. **The compact backends are the in-memory layout to adopt.** A whole run uses
   them behind `use_compact_backends`, produces identical trades and identical
   exported state, and recovers to the same state. Through a plain manager a
   resting run costs 30.6% less at 200k; through the certification arm, 13.6%.

## What is not decided, and why

Whether one million resting orders must fit the 1 GB gate in a single process. The
engine now fits: 0.76 KB per action on the reference structures, about 0.48 KB with
the compact ones, so roughly 500-790 MB at one million. The certification harness
does not, because it holds one full state after another and peaks near twice the
engine. At 200k that is 325.9 MB against 183.4 MB for the same work through a plain
manager.

The seal phases are why. `open_group_writer` recovers a full run state, and
`GroupWriter.seal` re-reads the run after sealing as an integrity check. Both are
deliberate: the seal verification is part of what the certification certifies.
Removing them would weaken the check, so the harness peak cannot be brought down by
loading less - only by not holding two phases' worth of state in one process.

Getting the arm under 1 GB at one million needs one of:

- split the online stage into a write process and a finalize process, so each holds
  one state (a change to what the stage means);
- reduce the state by another factor of two, which the compact backends have
  already spent most of;
- keep the 1 GB gate scoped to the engine and record the harness separately.

That is a product decision, not an engineering one.

## Measurement corrections that came out of this

Four separate measurements were counting the instrument:

1. `_profile_persistent` runs `tracemalloc`; its overhead turned 0.76 KB/action into
   a reported 2.40 KB/action.
2. `_deterministic_clock` used a `Mock`, which logged every call: 70,301 live `_Call`
   objects at 20k pairs, 75% of the reference generator's peak at 200k.
3. The group writer stayed referenced after its block, holding a second run state.
4. The manager opened for the advance stayed referenced, so each seal writer
   recovered a third.

All four are fixed. Any RSS number recorded before them is not comparable with one
recorded after.

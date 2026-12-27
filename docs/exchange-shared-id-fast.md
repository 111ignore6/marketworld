# Shared reference order-ID lookup

An exchange built with exactly the reference OrderBook constructor passes the
same historical ID set to every instrument. Missing global order IDs formerly
required a duplicate per-book lookup of that same shared set. The new
constructor-local flag eliminates the redundant O(instruments) scan only for
that known backend. Explicit alternative/compact factories still probe
independent book histories. Checkpoint recovery rebinds every reference book to
the restored shared set; no new persisted field or state/receipt change.

Native finite tests cover owner history and cross-instrument duplicate after
cancel, explicit compact fallback, and checkpoint restoration/persistence.
64 focused tests passed. A real six-window 100/1000 exact-input cash diagnostic
recovered identical 8,757 actions, 1,528 fills, 8,769 hot event hashes, two
retained checkpoint BLOBs, head hash, account state, score and liquidation.
Sequential timing under other concurrent diagnostic work was 5.130→5.319s
wall, CPU3.474→3.588s: no measured whole-run gain claimed. In an isolated
100-instrument 100,000-ID 25%-hit lookup microbench, three repetitions gave
median 0.954→0.0418s with identical 25,000 hits. The patch removes an obvious
asymptotic redundancy; it is not the late checkpoint CPU bottleneck.

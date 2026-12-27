# Opt-in Rust batch absence probes against admitted V14 locator

Actual combined 100/1000 late-profile data found remaining CPU expenditure
in sealed locator absence prefetch. The prior implementation calls
`sealed_action_sequence` and a SQLite hot-key lookup individually for
each requested candidate, even though the optional Rust packed locator
implements bounded `candidates_many`. The new explicit native path
batches fingerprints for one admitted immutable locator, resolves every
nonempty bucket against original exact action identity (including actual
32-bit collisions), then issues one exact SQL hot-key absence batch.
Existing transaction/append-only prefetch ownership and 128-key bound
remain unchanged. Python default stays on the original path; no silent
fallback if a native query fails. No change to storage format, matching
order, hash, failure handling or persistence.

On a locally retained independently verified actual 120-window 100/1000
sealed prefix (205,998 durable events), the candidate batch helper's returned
absence sets exactly matched the Python reference for 4,096 negative
queries and a 64-positive/64-negative mixed batch, five alternating
repetitions. The source and copied DB SHA256 remained identical before and
after. Python batching alone did not improve the measured component:
negative-only median wall .158→.160s, mixed 1.539→1.644s. That is why the
default Python path remains unchanged and the Rust path must earn the
performance claim. Collision tests include a genuine short-hash
collision, a missing identity sharing that hash, a matching hot row and
duplicate probes. No score or native performance claim from the local test.

A dedicated native Windows workflow builds the existing Rust kernel,
executes actual original-size continuous 20/100 V14 source with real
background matching and deterministic in-process trading, then measures
the same sealed database queries through Python reference, Python batch,
and the actual Rust batch path; full exact absence sets and source
immutability are mandatory. Only public aggregate evidence is uploaded.

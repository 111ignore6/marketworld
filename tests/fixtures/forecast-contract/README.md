# Optional forecast contract, engineering evidence only

The frozen question specification binds ID, original public observation round, last
accepted decision round, future target round, symbol and the strict down predicate.
The spec digest commits no outcome. The host presents only already-public questions
and current observations. Submit integer bps 0 through 10000, exact originally
published round/revision/projection SHA, and a scoped idempotency key. Exact retries
return the same receipt even after closure; a changed request or fresh late submission
fails. Receipt includes edition digest, **unique world-and-entrant scoped identity**
(selected by the authenticated host), admitted round/revision, prior and current SHA.
No receipt should be acknowledged until the host durably stores it and the new
authoritative head. Host owns atomic close-before-advance and transaction/locking;
this in-memory module is neither a production route nor a durable store. Do not
reuse a scope across worlds. A SHA chain does not establish trusted time by itself.

An independent evaluator reconstructs the public tape from an independently verified
sealed world and authenticates the terminal receipt head; it passes the verified
tape through a callback. The reducer rejects unknown, duplicate, wrong-scope,
inconsistent-observation, late, or chain/head-mismatched receipts. A missing target
or prediction is null, and submission, target, and scored coverage are separate
from conditional mean Brier. Neutral .5 uses the same scored set. Use exact
fractions internally. This is an optional exam dimension: no mandatory participant
forecast, ranking or simulator modifications, no market fill or price changes.

The four compressed files preserve original actual public observation/forecast
receipt sequences of the already-completed known-seed experiment from
[forecast-slice-v1](https://github.com/111ignore6/marketworld/tree/evidence/forecast-slice-v1/docs/research/forecast-slice-v1).
Its exact PR35 source was f516b1805401a6e2ae4f43676f887b4afdbdd415.
These are synthetic public participant observations, no tokens or hidden state.
Manifest contains original JSONL hashes. The tests check old chain/timestamps,
replay the prior submissions through the reusable seam and reproduce the four known
Brier diagnostics. This is compatibility proof on prior verified evidence,
not a new world replay, native Windows run, LLM experiment, or formal ranking.
Actual original study's independent world verification is in its prior archive.
The experimental target is the published reference index, NOT executable security
price. Zero down outcomes in the rumor cell warn that a trivial direction target
does not establish skill. Keep target definitions predeclared; no threshold tuning.

Integration still required: bind edition digest to the trusted exam plan/run
manifest, persist ordered receipt and clock cutoff in existing durable host
transaction, verify authenticated per-world terminal head independently, expose
optional participant route and typed outcome after close, and exercise product-level
failure/restart, forgery, stale, late, and Windows acceptance. Until these gates
pass, this seam is not a formal ranking metric.

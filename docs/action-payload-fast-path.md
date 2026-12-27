# Bounded common compact action encoding

The reference compact timeline v4 wire/hash rules remain unchanged. The
existing general encoder handles every noncommon mapping as before. An
exact shape check selects the usual submit or cancel with built-in string
IDs, integer price/quantity and no explicit expected revision. It emits the
same v1 compact flags, UTF-8 lengths, values and trailing zero revision. A
bounded one/two-byte uvarint construction avoids temporary buffers, and on
the revision-only receipt the already validated integer directly constructs
the same canonical JSON for hashing. Read-side validation remains unchanged.
Malformed inputs, unusual mappings, explicit revisions, wrong keys/types,
integer overflow and arbitrary Unicode remain on the reference path.
No cache, speculative ID probe, transaction, checkpoint, hash algorithm,
synchronous or replay requirement is removed.

## Linux engineering evidence (not Windows/native performance)

The exact unified base cb413074 and isolated SQLite candidate each executed
120 actual matching windows of the 100-company/1,000-background reference
history, supply-crisis seed42/inventory-depth4/256-trader grouped FULL DELETE,
zstd9/equity-history opt-in fixture with the real external execution probe.
The operator stopped before background matching of window121 after its
advance, so neither prefix has a completed score. Both produced 206,748
actual submit/cancel actions (114 from entrant), 40,587 fills, and all
119 required checkpoints. Independent reopened state and every business
action/receipt/trade, public evidence and raw request/payload/response byte
digest were identical; each database digest remained unchanged on replay.
The independent fixture used its own genesis tokens/timestamps, so whole
physical DB SHA is not the semantic identity.

Both arms cProfiled only background windows101–120, with the same
36,124 background actions. Measured reference to candidate:

- Whole prefix wall 103.992 to 100.097s (-3.7%); matching main-thread CPU
  84.744 to 80.935s (-4.5%).
- Nested SQLite transaction body CPU 47.710 to 44.957s (-5.8%).
- FULL commit wall 21.447 to 21.349s (essentially unchanged).
- Late profiled compact payload 0.866 to 0.513s, base record-action
  3.432 to 2.890s. Redundant response self-decode 21,953 to 0 calls.
- Actual-input encoding microbenchmark: 36,143 persisted late-window
  actions, 1,080,401 payload bytes, eight alternating repetitions per arm,
  CPU median 0.132888 to 0.057189s (2.32x). Every output blob matched
  the exact retained SQLite bytes and each repetition's SHA.

These measurements are an engineering sample, not host-independent
throughput guarantees; cProfile changes timing and the partial trial does
not include terminal sealing. No storage or native whole-trial speed claim.

## Native paired gate

The isolated experiment/windows-action-payload-pair workflow requires a
single exact commit over its chosen reference parent, with SQLite as the
only runtime source delta. Two clean source trees share one Python and
dependency installation. Reference then candidate run 60 windows of the
same actual 100/1000 fixture; each matching arm keeps the precommitted
300s wall, 1GiB RSS/workspace and 10s external decision guards, and explicitly
checks the actual FULL DELETE writer. Both arms are attempted, no automatic
retry. Each successful prefix is independently reopened in a separate
process, under a separate bounded 180s proof allowance, for exact raw
request/payload/response, canonical business action/receipt/trade, state,
public evidence, checkpoint/action/fill and unchanged database SHA proofs.
The actual same-input encoder component uses the reference DB's final
20 retained windows, capped at 50,000 rows/16MiB payload, with alternating
reference-candidate-candidate-reference subprocesses and two CPU repetitions
each. All outputs must be exact original stored bytes; timing differences
are reported, not a speed gate. Only the public aggregate is uploaded,
including any failed/missing arm. No terminal completion or score is
claimed by either prefix. Native performance remains pending this run.

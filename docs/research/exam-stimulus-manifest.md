# Precommitted scripted exam stimulus contract (engineering, unranked)

Exact PR45 base source `3d3d62372dedb30d8da13854183c10a8849643fb`. This is an isolated immutable data contract,
**not** a new market engine or official score/leaderboard admission. It limits only
explicitly selected `scripted-exam-demo`, not the simulator's discretionary controls,
other existing economic scenarios/profiles, participant manual choices or default modes.

`ExamStimulusPlan.from_bytes(raw, expected_sha256)` / `load_exam_plan(path, expected_sha256)`
require exact canonical sorted compact UTF-8 JSON plus LF bytes and trusted precommitted
SHA256; no unknown fields, noncanonical whitespace/duplicates, changed derived hashes
or silently coerced types. `plan.commitment` is digest of the exact full bytes. Both
`edition_sha256` and `script_sha256` are independently derived: edition binds canonical
V2 standard config/options (20 firms, 100 backgrounds, 120+180 continuous, authenticated
external HTTP, 30s decision budget) and exact base source; script binds every event,
physical command and fact grant. Seed commitment binds actual known engineering seed
and nonce. The fixture discloses only **public known seed314159265**; it is not hidden
or a cryptographically hiding secret challenge. Later actual merged host source/module
and participant invocation commitments must be separately verified.

`plan.identity()` and `script()` are PRIVATE trusted operator/final audit views; do
not send them, raw seed, nonce, grant or future schedule to a participant during play.
`public_commitment()` is optional limited pre-exam identity metadata only, not proof
of secrecy (hashes of known low-entropy fixtures can be guessed).
The immutable tuple `events` and fresh `compiled_events()` use exact established
public rumor/correction semantics (unverified signal, generated retraction; unique
director IDs; correction only a prior released same-scope rumor and once; max64/8
per boundary). No arbitrary typed truth claims or private realized future outcomes.
Physical command uses actual previously validated D5 boundary, independent ledger
proof and causal future effects; optional D6 entrant grant permits only factual
immutable committed future action, not realized future income/price. Grant cannot
exist without action, nor leak before/after exact release. Public disclosure remains
normal D10 for this fixture.

The trial host must verify the digest before admitting any entrant, use only exact
compiled stimuli and preauthorized physical command through trusted engine path,
deny live discretionary operator commands in scripted exam (keep simulator separate),
verify actual recipient receipt/ledger/action tape, and attest actual host/solver
module and invocation/relevant endpoint/budget hashes. `require_same_plan(expected,
*plans)` checks identical complete commitments across independent entrant worlds;
does not make a world/result rank eligible or replace actual replay/evidence. Product
integration and later calibrated hidden/shuffled scenario cohorts are separate.

Known inert fixture `tools/exam_stimulus_known_demo.json` (no actual market launched
by this module):

- plan SHA256 `2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5`
- script SHA256 `db615a56669c5370773badfba930055e0ebf0731caca7ccbfd1956c13ea27eb0`
- edition SHA256 `5968a1992ea1fad6c5e7d0b32d1a058c685a37e45713dc437cafbd1fdc0eac70`
- seed commitment `eee7b83d5b64ad2b2ab20a4a8f7057f55d3e43f3950ba3b0e701d9bc617e97b7`
- public rumor round3, correction round5, precommitted physical action received
  completed D5 (effect D8–17, capacity60%/demand80%/service150% materials), D6/w0
  exact authorized entrant fact, ordinary D10 public physical disclosure.

Read-only exact source/in-memory fixture tests exercised 19/19 cases locally; this
does not constitute actual market validation. Native focused manifest-only workflow
(no matching run, no secret seed, no official results) separately checks tests/static
source.

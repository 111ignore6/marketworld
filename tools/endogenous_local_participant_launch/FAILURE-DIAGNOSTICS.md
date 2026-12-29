# Source-only native failure diagnostics v2

The prior actual participant run 52465101195 remains immutable: HOLD independently
verified; A technical RED (host exit1, participant exit1, external verifiers
unattempted); B/RANDOM unattempted by fixed wave gate. Safe readback commit
2fcbe9d7389c3de1e269002c0f92189c54eef531. The precise failing condition is not
known: old safe artifacts did not retain protected operator or SDK metadata.
This source change neither claims a cause nor reruns that frozen block.

A next, independently preregistered native runner can include
`failure_diagnostics` in its v2 safe slot status only on technical RED. Native
process exits, actual clock/resources and previous independently accepted safe
primary result (if any) are unchanged. A fixed failure boundary distinguishes
host/participant, host evidence validation, independent primary process/output
validation, and independent selector process/output validation.

The supervisor reads only three exact regular ACL-protected metadata paths after
the child exits: operator/private-operator-failure.json (canonical+LF),
participant/private-sdk-status.json and private-launch-status.json (canonical
without LF). Each file must have bounded size ≤16 KiB, no reparse path, exact
owner/SYSTEM inherited ACL, exact schema, and applicable frozen admission,
policy or precommit binding. Missing or invalid/unreadable records are explicitly
null. Only allowlisted phase/class and booleans, bounded last admitted decisions
(0–180) and row counts, recovery/ACK claims, callback/cleanup flags are projected.
Unknown syntactically bounded exception type names become fixed OtherException;
raw exception text, arbitrary class names, paths, observations, trace data,
credentials or raw logs/DB are never emitted. The diagnostic claims are not
independent evidence of market execution or terminal ACK.

Source-only fixtures exercise the actual LF/noLF formats, protected record
shape/identity, missing metadata, poison class/path/data, invalid ACL, oversized
record, bounded numeric domains and post-verifier boundary. No default host,
SDK, entrant policy, actual freeze or workflow change, and no new seed or market
execution. The bootstrap templates remain inert.

# Blind operator workflow v1 (source-only research, unranked)

This additive draft is based on the exact guarded PR56 source, not a merge with optional maker/sizing/momentum/receipt branches. It leaves the shipped known engineering demo, default CLI, frontend, package ZIP, and formal rank gate unchanged. The known-plan public fixture is deliberately unranked; a public seed and script cannot provide blind benchmark fairness.

## Operator use

Install the draft source from this exact branch via the ordinary package installation workflow. Do not use a release ZIP or combine with another source branch. The new module requires literal previously verified guarded runtime/fixture hashes (LF checkout) and binds the whole actual installed MarketWorld non-cache file tree, Python executable, platform, named actual dependency distribution files, and all operator module bytes. Compositions with PR61 or a later receipt fix need independent qualification; the hash gate refuses a changed guarded runtime instead of silently accepting it.

Create a dedicated trusted operator process and a new, operator-only parent directory. On POSIX the CLI verifies owner-only permissions and rejects symlink/junction files and directories. For Windows, first provision an ACL restricting the parent and inherited children to the separate authorized operator identity, and place the external participant under a different restricted identity/workspace/network scope. The explicit global `--windows-acl-prepared` is required on Windows; it declares the external ACL preparation, **not** a certificate that ACL/network isolation is actually correct. The CLI never modifies local user accounts, ACLs, firewall, or OS settings. Never give an entrant access to operator process arguments, reliable logs, inherited file descriptors, local writable source, private directories, or other entrant data. Same-UID/source visibility and shared network can otherwise defeat blindness.

Linux/POSIX commands (Windows add `--windows-acl-prepared` immediately after the module name, before subcommand):

```
python -m marketworld.scenarios.blind_operator prepare OPERATOR_DIR
# Record/publish only the returned commitment externally before opening a market.
# Retain the exact previously published SHA-256 independently from the operator.
python -m marketworld.scenarios.blind_operator start OPERATOR_DIR --expected-commitment SHA256
# Independent external entrant uses only safe scoped URL/token and documented HTTP API.
# Do not run participant in the operator workspace. No entrant is auto-launched.
# Only after actual complete terminal ACK and read-only replay:
python -m marketworld.scenarios.blind_operator reveal OPERATOR_DIR --expected-commitment SHA256 --output SYNTHETIC_REVEAL.json
# Standalone public canonical commitment check only, not a replay/score:
python -m marketworld.scenarios.blind_operator check-reveal SYNTHETIC_REVEAL.json --expected-commitment SHA256
```

Preparation generates one 256-bit seed and independent salt with Python secrets, randomized private event script and physical target/magnitudes inside supported typed constraints, and exact versioned settings (V2, 20/100, 120 continuous historical days, 24-grid 720/180 accelerated windows, original maker/reference anchor, no ladder/role sizing/momentum opt-ins, fee and storage included, ranking false). The public digest is SHA-256 of exact canonical domain/versioned manifest bytes without final newline. The operator-private file uses canonical bytes plus LF. No seed/salt supplied in CLI or environment, no secret stdout from preparation; the only public metadata is schema/commitment/rank false. The start emits scoped URL/token from the existing trusted host; treat token as a credential and deliver only to the isolated entrant. The externally retained digest is mandatory, with full live runtime/source provenance comparison before startup. A changed digest/reveal, changed runtime provenance, or tampered plan rejects before opening a market. The operator directory is one-use; no same-seed restart after a partial/failure. Existing secret plan, DB, receipt and raw evidence remain private by default.

The dedicated CLI process uses the exact tested process-local Plan override seam from the earlier full research proof (the original runtime files are not changed). Do not run it as a concurrent in-process library/service or cohost with legacy sessions; this is an explicit separate operator CLI. No full real hour: fixed accelerated 2-second decision budget. Actual external client uses existing scoped transport, not an arbitrary imported or launched operator script.

Reveal refuses if terminal ACK, actual 720/180 completion and a positive independent durable replay record are absent. It independently regenerates the complete committed exogenous world/two physical ledgers, verifies exact physical fact commitment, admitted 180 decision hashes against host evidence, actual entrant action acceptance against durable chain, final marked valuation, continuous historical actual bars and full actual public quote tape/state fingerprint in a read-only recovered DB. No secret output before that verifier finishes. Operator must independently retain proof/output; this trusted operator verifier does **not** certify external entrant identity, arbitrary remote client receipts, own passive-fill capture, or independently authenticated delivery of the private fact. Those fields remain explicitly false in returned proof; formal ranking and score gate always false. The actual prior full prototype independently verified one frozen isolated entrant's 180 request/action hashes, 25 fills/cash/positions and authorized fact at r37; see [prior actual proof](https://github.com/111ignore6/marketworld/tree/evidence/blind-operator-plan-v1/docs/research/blind-operator-plan-v1). Do not equate that separate exact research source with this draft's full integration.

## Verification scope

Local bounded CLI smoke against an isolated installed-source copy before style/type-only cleanup: prepare safe stdout, wrong digest and changed private manifest rejected before startup, public digest tamper rejected, read scope no private data, real 120 prehistory/2400 bars, actual one-share F01 fill at tick121, round2 pending, early unverified terminal/read/ACK/reveal rejected, partial one-use workspace refuses re-open. No full CLI completion or reveal claims, no user machine change. Exact final source after cleanup passes focused Ruff and strict mypy. Manual native short workflow available for operator-approved qualification; Windows genuine identity/ACL/network isolation and exact full CLI reveal still require verification. No official ranking.

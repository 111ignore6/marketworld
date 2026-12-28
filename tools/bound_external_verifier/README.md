# Independent external participant trace verification (research)

Exact host basis: b129c07f87c99feda8afdce7d12d71bd93e126a2 (tree d43b56e3977307ac4d003c011066f3a6dd42d3c2), stage11. SDK independently frozen at 6257d9c2da6f736d30f68efd69b636af655830df, bytes SHA256 58bf7c2510bd2fe0c70a782708ffa66b29a59e11f288916830b261e2737a73b5. Verifier source bytes SHA256 57c3f7f0a9e121b1051e6edd804bccbe7e17b675fb792d1b0d2696454ac0136c.

This is an **operator-only**, no-network, no-market, no-write-to-DB verifier. It does not import B's SDK, policy or host's proof validator. It uses the exact frozen independent FeeSettlementTraceV2 provider for actual normalized ordered fee/ledger proof and ordinary recovery to verify final marks. It invokes the provider's private _Reducer/_scan on a provider-verified fixed query-only snapshot, selecting only committed entrant receipts; this deliberately requires operator-retained sealed DB access and is NOT a public/private participant endpoint. No raw DB token or HTTP bearer is needed. No generated quote depth or market rerun. No verifier output contains account IDs besides the scope implicit in totals, orders, raw pages/tokens, seeds, other accounts or credentials.

## External invocation (fresh isolated Windows runtime)

```
python -I -B verify_bound_external.py --operator-root <private actual market> --client-trace <actual B stdout JSONL> --client-exit-code 0 --host-exit-code 0 --sdk-file <exact B source> --precommit <canonical frozen input JSON> --expected-precommit-sha256 <externally retained SHA256> --source-zip <retained source> --host-wheel <retained wheel> --wheelhouse <retained locked wheels dir> --runtime-hash-lock <retained lock> --output <new safe result.json>
```

Canonical UTF-8 JSON without LF, sorted keys, compact separators, exact keys:

```json
{"version":"marketworld-bound-external-verifier-input-v1","core_sha256":"<sha256>","source_lock_sha256":"<sha256>","stimulus_sha256":"<sha256>","manifest_sha256":"<sha256>","edition_sha256":"<sha256>","transport_commitment":"<sha256>","public_contract_core_sha256":"<sha256>","admission_commitment":"<sha256>","risk_execution_sha256":"<sha256>","sdk_sha256":"<sha256>","verifier_sha256":"<sha256>","source_artifacts":{"source_commit":"<40 hex>","source_tree":"<40 hex>","source_zip_sha256":"<sha256>","host_wheel_sha256":"<sha256>","runtime_hash_lock_sha256":"<sha256>"}}
```

Verifier checks external commitments, byte digests, current installed runtime attestation, nonzero process exit rejection, exact readiness headers and accepted responses, client log chronology and 180 frozen decisions + durable own action/receipt coordinates, 720 frozen public/tape records and origin hash, actual first/continued pages vs immutable 181 independently settled cuts and all own ordered paid legs, ASGI coverage, risk's 721 underlying independently settled cuts, no score/official rank, independent recovered terminal mark and separated settled cash/holdings/order flatness/hypothetical exit result, outer and nested terminal digest and actual authenticated server ACK. It verifies safe public result consistency. Operator DB and sidecar hashes must remain unchanged. Invalid/unknown fields or discrepancies fail closed; no new result output. Unknown exception output only class and local source line numbers, not raw input.

The trace comparison binds canonical JSON objects, not raw HTTP bytes. Native launcher's separately trusted process isolation/CDP-free execution and exit-code capture remain necessary; this verifier does not by itself attest a hostile operator, raw network packets, actual model cognition, OS/interpreter integrity, or unauthenticated transport confidentiality. The host's full independent market replay is a separate evidence step; this verifier checks its recorded market projection/fact digest against external participant trace and sealed artifacts, not a second independent economic generator. Quote risk is still experimental; the verifier checks actual state/digest coverage and unsupported nulls, not outside calibration. This is accelerated known-engineering qualification only, neither full-hour real time, blind ranking nor official scores.

## Source-only falsification

The standalone pure wire mismatch probe was executed for this source SHA (see CHECKS.txt). It does not create a market, fixture DB or claim a positive actual integration; source-level proof only. Genuine positive evidence requires the separately frozen, one actual stage11 native integrated run and successful verifier execution. Any mismatch remains RED, not tuned/retried after observing outcomes.

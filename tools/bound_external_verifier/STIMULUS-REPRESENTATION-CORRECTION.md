# External verifier byte-format correction, exact authored stimulus

Status: **source-only verifier correction + actual known fixture pure byte check**, no new market/DB or actual retry.

Preserve [B1 premarket RED run52365764889](https://github.com/111ignore6/marketworld/actions/runs/52365764889), [exact archived RED](https://github.com/111ignore6/marketworld/commit/0a37773cc4884849069bd28ed3ec9d2c2ad688af). B0 deterministic Native Windows rederive passed. B1 called independent verifier precommit before any market/DB; old exact external verifier b86acdb481017aa20e229afecad399408eff7102 SHA256 57c3f7f0a9e121b1051e6edd804bccbe7e17b675fb792d1b0d2696454ac0136c rejected at `operator-frozen-file-digest` because it incorrectly required raw compact-only JSON for all eight producer formats. Actual market and verifier replay skipped. No source drift, no economic outcome observed.

Actual exact authored known fixture [Stage12 f6158 source](https://github.com/111ignore6/marketworld/blob/f6158007caf538964c08d5460d023205e730ce3a/src/marketworld/scenarios/fixtures/exam_stimulus_known_demo.json) blob76a0b0dbad43df93254386a5ef4d8443b7e63ccb SHA256 2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5, exact 1264 raw bytes. Compact canonical JSON1263 bytes plus **exactly one LF**, no CRLF; digest of original 1264 bytes, never digest of trimmed representation.

All eight frozen producer contracts reviewed against stage12 exact source (runtime module's Windows-only regular-file correction has no encoder changes):

| Frozen operator alias | Producer | Exact representation |
|---|---|---|
| private-policy-core.json | bound_policy_core.build_policy_core/its canonical | Compact sorted JSON |
| private-source-lock.json | runtime_source_lock_v1.build_runtime_source_lock_v1 returns _canonical(lock.record()) | Compact sorted ASCII JSON |
| private-stimulus.json | ExamStimulusPlan.canonical_bytes, commitment and from_bytes | Compact sorted JSON + ONE LF |
| private-market-manifest.json | fee_policy_manifest.canonical_manifest | Compact sorted JSON |
| private-fee-edition.json | fee_policy_manifest.canonical_edition | Compact sorted JSON |
| private-transport-identity.json | bound_admission_bridge canonical(bound_fee_transport_identity(...)) | Compact sorted JSON |
| private-public-contract-core.json | bound_admission_bridge canonical({...}) | Compact sorted JSON |
| private-admission-envelope.json | bound_admission_bridge canonical({...}) | Compact sorted JSON |

In every case compare raw SHA first (external commitment), then strict duplicate-key-aware parse and compare ORIGINAL raw bytes against exact producer-specific canonical encoding; only stimulus uses explicit LF. No strip/normalize, no generic whitespace fallback, no weakened digest or source proof. Additional source-defined `ExamStimulusPlan.from_bytes` check in actual verifier after actual installed runtime attestation binds derived semantic record and exact unchanged SHA. B0 already used that strict semantic source path. Side files / actual trace schema not changed.

Corrected verifier standalone SHA256 f7e1d5d4480c0f3bf64ac7e91d130ae062568ee2b5790dd3ac79a964de80a304; probe SHA256 bd36460c35d077a5f8837e9342a152aa89035ae20ea7f9a39244dea2e4e24a1c. Existing verifier CLI/external input schema unchanged. **New independent verifier hash and external precommit are mandatory**, bound by neutral launcher; host source f6158.../runtime dependencies/SDK/raw stimulus/economic core/fee edition/B0 artifacts remain exact unchanged. Do not claim original old precommit now passes. No actual B1 authorization/retry from this archive.

Focused actual evidence run with Python compile and exact fetched original known fixture bytes (no host package import, no market creation, no DB or SDK). `check_frozen_file_format.py --verifier <exact new standalone> --stimulus <exact original fixture>` uses actual 1264-byte known engineering fixture, exact SHA; checks original false compact-only assumption, corrected exact grammar, missing/extra/CRLF with genuinely recomputed SHA rejected, wrong raw expected digest rejected, duplicate actual key with recomputed SHA rejected, and all other seven producer byte-grammar policies still require compact-only. The latter checks grammar, not falsely claiming stimulus JSON is a valid core/source/manifest. Actual source schema separately enforced after source runtime attestation. Observed output (safe, no fixture values/seed):

```text
actual authored fixture: exact 1264 bytes; old compact-only equality false
actual authored fixture: corrected exact LF grammar accepted
missing LF with rehashed bytes: operator-frozen-file-encoding
extra LF with rehashed bytes: operator-frozen-file-encoding
CRLF with rehashed bytes: operator-frozen-file-encoding
wrong externally expected SHA: operator-frozen-file-digest
duplicate field with rehashed bytes: duplicate-json-key
unexpected LF at core_sha256: operator-frozen-file-encoding
unexpected LF at source_lock_sha256: operator-frozen-file-encoding
unexpected LF at manifest_sha256: operator-frozen-file-encoding
unexpected LF at edition_sha256: operator-frozen-file-encoding
unexpected LF at transport_commitment: operator-frozen-file-encoding
unexpected LF at public_contract_core_sha256: operator-frozen-file-encoding
unexpected LF at admission_commitment: operator-frozen-file-encoding
No market, DB, runtime install or SDK invocation.
```

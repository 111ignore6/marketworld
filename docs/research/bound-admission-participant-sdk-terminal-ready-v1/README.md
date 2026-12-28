# BoundAdmission participant SDK v1 — preterminal-readiness correction

The prior actual synthetic wire proof at [fbaa134e](https://github.com/111ignore6/marketworld/tree/fbaa134e002f859dc1d2c82b2021dc2b013857f0/docs/research/bound-admission-participant-sdk-v1) remains immutable. New exact source commit b129c07f87c99feda8afdce7d12d71bd93e126a2 wrapper SHA37aa8cf93ae284e1f19559a61a3d90b9009b66c21413a0e666169814972fd00c (core c9dbd439f7452aa66a75da789ff601c05ba1ee3632e56cee54e4cc8024cdc7b0, operator runtime4462779bfa6faa4067b77a77ff0a0cd915f893517de0d7cba26dd2c707fe0238).

**Final SDK SHA256 58bf7c2510bd2fe0c70a782708ffa66b29a59e11f288916830b261e2737a73b5**. Probe SHA c92ada63a3ad5a49a104538d4afa6220cc99188a61ac69027b9d77f3f5a94903. Proof JSON SHA e9bac269b018de687ced333c8e06c5ec1915f6a6d92ff842513c9e317c85a43e. B action_id and choose exact 4821 bytes SHA 6de68eb112fba3183eac6fc2a882c04f8c712229fab679033d49450627bf5055, byte-identical to already tested prior B reference policy. No P&L retuning.

## Usage

Save the SDK .txt as `bound_admission_sdk.py`; execute `python -I -B bound_admission_sdk.py` with existing scoped environment variables:
- MW_PRODUCT_URL
- MW_PRODUCT_ENTRANT_TOKEN (private, never publish)
- MW_PRODUCT_EXPECTED_TRANSPORT_COMMITMENT
- MW_PRODUCT_EXPECTED_ADMISSION_COMMITMENT
- MW_PRODUCT_EXPECTED_CONTRACT_CORE_SHA256

All three SHA expectations are externally provided and frozen before launch. Import `BoundAdmissionSDK` for your own predeclared agent policy: `open()`, repeated `next_window()` with detached validated window/fee-state/actual receipts, `submit(actions)` (explicit hold `[]`), `finish()`. Standard library only. The reference B example is a deterministic autonomous policy, **not direct LLM cognition**. No legacy compatibility change.

## Correction / evidence

The prior client had fixed 180-second polling from final decision; exact new externally committed public contract/core instead defines `preterminal_readiness_wait_seconds:1200`, `preterminal_status_route:'/status'`, `terminal_ack_budget_seconds:5`. SDK verifies all fields, anchors finite readiness wait to final received 202, never restarts the deadline on finish/reconnect. Poll /terminal first; while unverified, validate authenticated wrapped /status and bound, phase and failed flag. Explicit failed/nonretryable/malformed response aborts; connection failure does not imply successful terminal. No status request after terminal200; verify outer admission, exact paged fee carry and inherited receipt digest, then ACK within local4.5s (host5s). Active decision local1.8s/host2s unchanged. No artificial market or score extension.

Actual terminal fields now reconcile own account cash, positions, open-order/reservation flatness, actual paid/remainder and actual cash-only P&L only when holdings AND orders flat. No forced liquidation. Last-trade mark and hypothetical exit remain distinct; residual holdings imply counterfactual full equity null if not immediately executable. SDK verifies arithmetic/null relationships, not a substitute for independent venue replay.

Trace remains old exact contract/history/window/decision/paging/terminal/ACK shape. Added nonsecret five readiness header values in `ready.request_headers` (never bearer), `ack.completed_rounds=180`, raw wrapped `terminal_preparation_status.value` only at observed phase transition. Store private raw own data locally.

Actual Linux loopback on exact stage11 wrapper **synthetic typed cuts**, dummy prepared source artifact fixture only. Success: old/wrong readiness409, wrong expected digest pre-ready refusal, public history/feed/depth and same-window two fee pages, passive settlement/carry validation, outer & fee mismatch rejected, exact accepted retry single coverage, terminal two page boundaries and actual digest ACK. New actual status phases independent_engine_replay then independent_paid_risk_replay observed before short delayed terminal (not 1200 real seconds); explicit failed status on separate synthetic bridge aborts immediately, stale last-202 anchor rejects without restarting. Nonflat terminal cash-only P&L null and hypothetical full equity null, altered nonflat P&L rejected. Exact readiness and ACK log semantics verified. This is **one synthetic decision then manually staged terminal, not 180 decisions or a real market, no actual source attestation, no official ranking**. No full market launched.

Reproduce in an isolated environment with exact b129c07f… host source and dependencies: save both .txt files as .py side by side, use PYTHONPATH pointing at exact host src, run `python -B no_market_sdk_probe.py`. Synthetic fixtures deliberately use no actual operator plan/secrets/ledger. 

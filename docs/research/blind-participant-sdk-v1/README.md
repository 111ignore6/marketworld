# Separate blind/control participant SDK v1 — source-only research

Exact blind bridge source ef3b0059fa104d8a56348cb4e367ef6ecc58f789 SHA db30118bc50e41edd6626396d36ba99057a0cd8371bd950a2eeea8c24a543647. Earlier actual two-arm HTTP route/hold guard proof retained at [6a67f5aa](https://github.com/111ignore6/marketworld/tree/6a67f5aa7be3aa2a96365f5b5cd5e135af63ea6b/docs/research/blind-two-arm-http-guard-probe-v1). No legacy known-profile SDK edit. New blind SDK SHA256 44d645af2b7f6cdf6f1c30559c6c80364dc53d899393443cbbf83d97c46fd29f, synthetic probe a1634a48a625f16e31cf8733872034182bfe87fa925ef24b0692cb17e6c0167d, proof cef965f68a0b1a1b715b726d203d022eafec99989bf617cfdf0e62e5f7e24932.

## Entrant integration

Save blind_admission_sdk.py.txt as blind_admission_sdk.py. Standard library only. Exactly the externally precommitted invocation:

```powershell
# Operator provides each value out of band; never discover/auto-trust from host.
$env:MW_PRODUCT_URL = "http://127.0.0.1:HOST_PORT"
$env:MW_PRODUCT_ENTRANT_TOKEN = "OWN_ARM_SCOPED_BEARER"
$env:MW_PRODUCT_EXPECTED_TRANSPORT_COMMITMENT = "EXTERNAL_TRANSPORT_SHA256"
$env:MW_PRODUCT_EXPECTED_ADMISSION_COMMITMENT = "EXTERNAL_ADMISSION_SHA256"
$env:MW_PRODUCT_EXPECTED_CONTRACT_CORE_SHA256 = "EXTERNAL_CONTRACT_CORE_SHA256"
python -I -B blind_admission_sdk.py --policy hold
```

The `--policy` argument is mandatory; no implicit arm classifier. `hold` is the explicitly precommitted control action policy for H/H0: always exactly actions:[]; check no own fees/carry, cash movement, positions or residual orders, and submit all180 decisions if actual market is authorized. Both H/H0 use identical source and invocation; no hidden kind/seed labels passed. `--policy b` selects the prior deterministic B reference policy without changing its action_id or choose functions (exact 4821 bytes SHA6de68eb112fba3183eac6fc2a882c04f8c712229fab679033d49450627bf5055). B is automated precommitted policy, **not live LLM cognition**. Never infer a policy from rejection or silently convert an invalid competing action into hold. No actual B blind run yet. Other participants may import `BlindAdmissionSDK` and provide their own externally frozen policy, using open(), next_window(), submit(actions), finish(). Control-only and strategy artifact/invocation must be externally frozen by operator. SDK commitment does not alone attest which process executed.

Distinct blind version verifies authenticated /contract, /history, /market-feed, /market-depth, /status, /window, /private-fills, /terminal and typed mutation/ACK routes against exact 11-route allowlist. Every state request uses only same arm's bearer; no redirects, no implicit unauthenticated public read, no cross-arm token probing by real client. Canonical external three commitments and opaque common/execution/seed-set/entitlement/budget/metric/client binding cross-links; reject raw private contract fields. No seed/nonce/physical plan/arm class or private launch artifact in public contract. Owner-only fact may arrive as actual authorized window data, not raw future plan. Persistent HTTP transport, fully drained response and bounded exact idempotent retries only. Permanent control-rejection 409 is not retried nor changed to hold. Same-window all pages and actual paid fees/carry/cursors; original 2s decision, 1200s readiness bound anchored at received final 202, 5s terminal ACK unchanged. Distinct actual settled cash/last mark/hypothetical exit, cash-only P&L null unless fully flat. No production/default or rank.

Raw client JSONL remains own private evidence; logs exact nonsecret readiness headers, decision, wrapped pages and terminal status, digest ACK. Never publish bearer/hidden source/plan or private observation. Actual process isolation, launcher source bytes, external seed custody/reveal and independent replay remain separate mandatory gates; route bearer tests cannot prove OS isolation.

## One narrow actual synthetic SDK probe

Actual exact bridge loopback on one H fixture (typed synthetic dummy source/seed material; no real draw/market). External wrong core rejected pre-ready. SDK itself rejects unauthenticated and disallowed routes. Real authenticated contract/history/feed/depth and two private pages; one explicit empty hold admitted202 only once, fee/carry/cash/positions remain zero/no changes, actual wrapped preterminal phase and digest ACK. Synthetic fully flat terminal cash-only consistency. This is one synthetic held window then manually staged terminal, **not 180 actual decisions, actual market settlement, a blind study, OS isolation, native Windows qualification or B execution**. Prior separate two-arm guard proof validated all cross-arm bearer routes; this narrow probe does not duplicate that matrix.

Reproduce with isolated exact ef3b0059… source and dependencies. Save SDK/probe files as .py; also materialize prior guard probe as probe.py and prior known SDK as bound_admission_sdk.py (links in guard proof). Set PYTHONPATH to exact host src, run python -B sdk_probe.py. It invokes no nominal generator or real market/DB. Source-only candidate; no market or seed allocated.

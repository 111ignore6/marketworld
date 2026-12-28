# BoundAdmission participant SDK v1 — separate unranked research adapter

## Quick start / Agent 接入

Save `bound_admission_sdk.py.txt` as `bound_admission_sdk.py`. Python 3.11+ standard library only; no venue package, SDK service, installed model or API key beyond the scoped participant credential. Operator must supply **three externally approved SHA-256 values** before execution, not trust them from the HTTP endpoint. Windows PowerShell example (all placeholders):

```powershell
$env:MW_PRODUCT_URL = "http://127.0.0.1:HOST_PORT"
$env:MW_PRODUCT_ENTRANT_TOKEN = "SCOPED_ENTRANT_TOKEN"
$env:MW_PRODUCT_EXPECTED_TRANSPORT_COMMITMENT = "APPROVED_TRANSPORT_SHA256"
$env:MW_PRODUCT_EXPECTED_ADMISSION_COMMITMENT = "APPROVED_ADMISSION_SHA256"
$env:MW_PRODUCT_EXPECTED_CONTRACT_CORE_SHA256 = "APPROVED_PUBLIC_CONTRACT_CORE_SHA256"
python -I -B bound_admission_sdk.py
```

This standalone entry point is the previously frozen deterministic B trading policy, **not a live LLM**. Its investment rules, action IDs and selection logic are exactly unchanged (4821 policy bytes SHA256 6de68eb112fba3183eac6fc2a882c04f8c712229fab679033d49450627bf5055). One process/session. Do not run the example against an ordinary legacy host or before the operator's explicit precommit.

For an agent's own policy, import the standalone module from an authorized local directory (normal Python module import, not isolated `-I` script-path import). Prepare the decision function before opening. The SDK leaves the market-native actions unchanged:

```python
from bound_admission_sdk import BoundAdmissionSDK
with BoundAdmissionSDK.from_env() as sdk:
    initial = sdk.open()
    for _ in range(180):
        data = sdk.next_window()
        # data["window"] = validated participant observation
        # data["execution_fee_state"] = actual own cumulative fee + carry
        # data["actual_fee_receipts"] = all validated current exact pages
        # Example explicit hold (replace with your predeclared policy)
        sdk.submit([])
    final = sdk.finish()
```

`sdk.open()` verifies the externally pinned transport identity, admission envelope, public contract core and their canonical cross-links; then verifies wrapped public history and sends all five readiness headers. Older/wrong editions fail closed. Optional `sdk.public_page("/market-feed", after=0)` or `"/market-depth"` while ready validates the public admission wrapper. Do not waste the decision window polling optional feeds. Each private window verifies exact admission payload/receipt, fee-state SHA, plan/transport, tick/revision, immutable same-cut snapshot, all continuation pages and ordered cursor coordinates. Currency/fees are integer minor units; carry uses exact `divmod(previous + notional*fee_bps,10000)` to check received actual fee, never substitutes estimated fee for a missing receipt. `sdk.submit(actions)` only uses its internally validated active round and original deadline, never agent-edited coordinates. 202 is admission, not proof of fill. No new decision after failure. Exact documented retry only, no regenerated orders or arbitrary POST retries. Actual participant and terminal snapshots delivered as detached JSON. Terminal reconstructs all fee pages, validates outer admission receipt and inherited terminal receipt digest, echoes exact digest; then closes. SDK never extends host 2-second decision or 5-second terminal deadlines (local budgets 1.8/4.5 seconds after packet receipt). Socket timeouts are bounded; host remains authoritative for admission. 

If an agent does not observe an actual receipt, no fill or fee may be inferred. The committed head/source cut digests are opaque provider commitments, not independently reconstructed hidden-ledger attestations. The operator still must independently replay actual durable fees/risk/account and verify the external source lock. Per-participant account cash, reserved cash, available cash and cumulative fee/remainder must agree with observation. Do not infer balance from gross trades where other movements may exist. No score/rank, no real-hour claim, no product-default change. JSONL logs include raw own private observations/receipts; store privately. Never publish token or private trace.

## Exact synthetic no-market proof

Latest wrapper source commit a6bcffeac7b743ef4fd4a7d700fe6536aa7adebb, wrapper raw SHA 658a453c94df9dfc3843b300e199a2eaa56a84a4511eb1f7a3c777ec7e980995; exact base fee bridge raw SHA3219239c4039f643cc626ba8b07f784c36d5ed07cf332bcd77b1823d331d8d11. SDK raw SHA6a0ac852fd79872cf2ae1166d8f931129d4c3a38f5f062d46db30433d7711735; probe SHAa1fcb9480621729eae23f58a21ae519679bf334a86b5bc08ba32b8aec2cb092c; proof JSON SHAdc335a27fb9db8c88fa5c18050ba637a44ace09dbab5f88f04ae5b274960013b.

Actual Linux local HTTP on exact committed wrapper: old readiness409; wrong admission409; wrong externally approved digest SDK rejects before readiness. Wrapped history/feed/depth, first and continuation own exact fee page, passive fill + carry; modified outer and fee-state payload rejected; cursor advances only following 202; repeat exact decision returns already_received (one accepted coverage). Terminal two page boundaries reconstructed and inherited digest acknowledged, terminal paid fee1/remainder5. Fixture uses **synthetic typed cuts, dummy source artifact records, one real synthetic decision, manually staged terminal**. Not a full 180-round session, not actual economic settlement, not source attestation. Separately established native live-cut fee proof and old B native persistent transport help justify later actual qualification but are not this SDK's end-to-end market evidence. No market launched.

Reproduce by save probe and SDK .txt as .py side by side, make exact wrapper source checkout available in an isolated environment with existing host dependencies, set PYTHONPATH to its src, then `python -B no_market_sdk_probe.py`. Probe uses scoped ephemeral loopback only; no actual market DB, secrets, paid API, or system changes. The probe deliberately fabricates typed fixture-only prepared artifact values and a synthetic history to test wire flow; never reuse them as actual admission. 

# Typed and formatted bound carry HTTP candidate, no-market proof

Separate child a454d94426487a788725646fc0c884c687dec1ac of exact tested original archive770d7a398f73f102f07d41815c899a07b4c30963, original fixture expectation mismatch preserved there. Source SHA2563219239c4039f643cc626ba8b07f784c36d5ed07cf332bcd77b1823d331d8d11, probe SHA256f1788625aa74b82c79c0148cfe8554ff4eb26a7c03ce66a4e8cfa3c0e3a1c15c; provider source unchanged3ae0fde43e8ae2838b862864ac5ae990a7274831ba7d7f6e6e75d6efe7476471. Changes: import sorting, formatting, explicit static narrowing/casts and typed tuple access; no change to wire semantics or thresholds. Newly frozen files LF-pinned. Full integration still stages raw Git archive for all source/harness/lock bytes.

Ruff source check passed, strict mypy targeted file with imports followed silently passed. Exact source was run once again on actual Linux loopback with synthetic typed cut (no market, no live settlement, no Windows/full terminal product claim), output:
```
{"decision_retry_once": true, "exact_two_pages": true, "incomplete_page_decision_rejected": true, "legacy_readiness_rejected": true, "own_fee_carry_reconciled": true, "public_contract_no_own_data": true, "scope": "synthetic typed cuts over actual loopback; no market or real settlement, no official rank", "tampered_cut_rejected": true, "terminal_digest_ack": true, "transport_commitment": "01e4e03a283643c59e7ea7662a1a2e6a1f39e0d2011f66b01e42b207a24afdfc"}
```

Synthetic transport digest changes when bridge source bytes change; actual external admission must commit actual Plan + bound fee execution + source/transport identity. SDK must verify approved digest, not pin synthetic hash. No user-facing product integration or actual market run. Original old ProductPacedSessionBridge source untouched; new separate adapter uses typed live projection and inherited guarded routes. No old defaults or package release promoted.

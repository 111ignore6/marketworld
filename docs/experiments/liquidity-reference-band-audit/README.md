# Scientific liquidity diagnostics — independent research only

Source: exact integrated candidate commit 02e87a1a032a9d4076d6bb180995cb2886a140a9 (shared repo read-only); no changes, policy promotion, or GitHub publish. Predeclared `PREREG.md` and SHA256SUMS before four runs. All measurements are market observations, never forced trades or rank metrics.

## Why one ratio is insufficient

A mark-weighted executable inventory coverage is affected by (i) holdings, (ii) manipulable last-trade marks, (iii) actual available third-party bid quantities and price limits. Cross-symbol share sums are descriptive, not economically weighted. A common minimum exposure fixes held quantity across the two terminal worlds, but remains a comparison of realized end states, not a causal simulation of the same path. To avoid manipulated marks in denominator/weights, use the **same released public reference** for each symbol; it is an observable valuation proxy, not the true value. A symmetric price band measures local plausible quotes; one-sided price threshold measures willing execution and still accepts favorable outlier prices. Neither alone is a sufficient liquidity measure.

## Independent check of retained adversarial experiment

Artifacts verified read-only via commitments and hash chain, reconstructed run fingerprints before/after. Both match independently retained joint source proof. Same final public references regenerated from seed7 supply_crisis world. No altered evidence; `terminal_audit.py` generates exact row/aggregate output.

| Terminal diagnostic | Combined/unbounded | Combined/bounded |
|---|---:|---:|
| Third-party gross bids (shares, descriptive) | 144 | 124 |
| Best-price aggregated bids (shares) | 81 | 87 |
| Gross asks (shares) | 41 | 41 |
| Two-sided symbols | 9 | 9 |
| ±1% symmetric resting bid notional (minor) | 193,402 | 326,256 |
| ±1% symmetric resting ask notional (minor) | 116,589 | 120,042 |
| Fixed common exposure × final public reference (minor) | 4,686,695 | 4,686,695 |
| Any-price fillable common ref-value | 271,396 | 254,647 |
| Any-price common coverage | 5.791% | 5.433% |
| ≥99% reference sale threshold coverage | 5.791% | 5.433% |
| Symmetric ±1% common coverage | 2.747% | 5.433% |

Result: bounded policy modestly reduces total observed raw liquidation depth at shared exposure (−0.357 pp reference-valued) while almost doubling local reference-band capacity (+2.687 pp). Gross share depth falls but best-price bid aggregate improves. Mark-weighted coverage fall reported by root (18.23%→5.55%) is neither pure price normalization nor a sufficient liquidity-quality verdict. Outlier quote removal and changed behavior both matter. The result is not a claim that public reference equals fundamental truth, or that sale orders would all fill simultaneously during future windows.

## Recommended research metric suite (no official score)

1. Two-sided availability among open symbol-windows; missing bid/ask separately; halt duration separate (resting orders may exist but cannot execute). Conditional spread relative to public reference with sample counts; midpoint deviation distribution as diagnostic of repricing. No zero spread imputation for missing book.
2. At best price, separate first FIFO quantity and aggregated price-level quantity; report aggregate reference notional or actual quote notional explicitly. Gross depth may include financially irrelevant price outliers. Exclude entrant-owned quotes for participant-specific terminal liquidation. No private order IDs exposed to participants.
3. Compute resting notional symmetrically within fixed reference bands ±25/100/500/1000 bps, both sides. Compare symmetric coverage and one-sided executable thresholds without equating them. Prices outside symmetric band may be real dislocations, not automatically corrupt.
4. Fixed common reference-valued exposure and all-in fee-aware buy budgets, lot rounding; quantify available-to-sell and available cash; one-sided limit thresholds. Fill fraction is a static book counterfactual, not executed flow or probability. Use multiple predeclared budgets; no force fills and no post-hoc size tuning.
5. Report actual matched trade volume/fills, mark vs realizable account value and settled proceeds separately. Compare policy effects at identical seed/scenario/time/capital and report distribution across symbols/time, then independent seed/scenario replicates and Windows qualification. Correlated symbol-windows must not be treated as 3,600 independent statistical trials.

## Implementation and direct reproducibility

`metrics.py`: read-only inputs from durable resting book view; explicit amount/price/time/fee/lot affordability; halt handling. `run_probe.py` attaches instrumentation to the completed background action phase on the caller only. It records 6,000 symbol rows per arm across historical120 + formal180, excludes entrants and makes no behavior modifications. Formal window-180 query verifies unchanged run state fingerprint; actual engine independently verifies recovery on all completed arms. `aggregate.py` cross-checks reference prices match exactly across aligned observed arms and computes phase summaries; `terminal_audit.py` verifies artifact commitment before/after; `test_metrics.py` four passed focused tests (FIFO aggregate, own exclusion, band vs favorable price, halt, exact fee/lot).

Reproduce with exact source in PYTHONPATH and environment deps; scripts require working-directory-independent adjacent paths.

```
export PYTHONPATH="$PWD/mw-integrated-candidate/src"
PY="$PWD/mw-integrated-candidate/.joint-venv/bin/python"
"$PY" -m pytest -q mw-liquidity-metric-audit/test_metrics.py
"$PY" mw-liquidity-metric-audit/terminal_audit.py
"$PY" mw-liquidity-metric-audit/run_probe.py legacy unbounded
"$PY" mw-liquidity-metric-audit/run_probe.py legacy bounded-willingness-v1
"$PY" mw-liquidity-metric-audit/run_probe.py notional-v1 unbounded
"$PY" mw-liquidity-metric-audit/run_probe.py notional-v1 bounded-willingness-v1
"$PY" mw-liquidity-metric-audit/aggregate.py
```

Policy/capital arms are frozen and separate from official runs. A fresh output directory is required for reruns. This is a single seed and cash-only entrant, not generalized stability/realism acceptance. Windows remains outstanding for these new metrics.

## Completed prereg four-arm result (formal 180 windows)

All four complete, independently recovered; no ranking use. Every paired policy arm has byte-identical observed metric tape (6,000 rows incl history); identical durable state fingerprint and realized background fill counts within profile. References exactly match all four arms at each phase/window/symbol.

| Diagnostic (formal) | Legacy, both policies | Notional-v1, both policies |
|---|---:|---:|
| Two-sided open symbol-windows | 2,388/3,600 (66.333%) | 3,600/3,600 (100%) |
| Missing bid / missing ask | 119 / 1,109 | 0 / 0 |
| Median spread (conditional; bps / reference) | 14.604 | 15.414 |
| Median abs midpoint deviation (bps / reference) | 10.513 | 4.536 |
| Median aggregate best-bid reference notional | 8,032.5 | 25,359,237 |
| Median aggregate best-ask reference notional | 4,129 | 25,208,288 |
| Median symmetric ±1% bid resting notional | 14,598.5 | 27,316,719 |
| Median symmetric ±1% ask resting notional | 4,998 | 27,332,166.5 |
| 100k minor fixed sell / buy coverage | 16.505% / 7.438% | 100% / 99.846% |
| 1m minor fixed sell / buy coverage | 1.633% / 0.736% | 100% / 99.837% |
| Actual background fills | 8,049 | 6,785 |
| Actual background rejections | 158 | 0 |

Notional-v1 has stronger capacity but *slightly wider conditional median quoted spread*, and fewer fills in this seed. Neither spread nor trade count by itself establishes liquidity. No measured policy effect in this ordinary scenario, in either profile, contrasting with the adversarial source case. Guard validation should therefore use adversarial scenarios/agents as well as multi-seed healthy market tests, and not compare artificially high mark-weighted coverage. The depth calibration is orders-of-magnitude stronger than legacy in this world; its impact on participant capacity/fairness merits independent scenarios instead of blanket promotion.

Complete tape SHA256 legacy (both): `592bf8dc86b250efad4c679ad73790ddbf565694b23bd01e2b2da72ecc001989`; notional-v1 (both): `d07e72a2f3fe20ae43a41c76876ad2425d7360a6747eb71ae9221eabcb2aeaee`. State fingerprints legacy (both) `2d4ed6217e4b4c92f7b6d107510ccd8bc5312fc31482747b32cac954b77f8976`; notional-v1 (both) `b3e941201cce8f6deb02e846225aa7226610bdaffe2a0dde0845aa82fa9f1b9d`. See per-arm reports and aggregate-results.json for all bands/history. The experiment has no formal uncertainty or statistical significance assertion: 3,600 symbol-windows are correlated, and one seed does not support cross-seed generalization.

## Public sanitized archival copy

This documentation-only archive excludes raw SQLite files, run logs, participant IDs, credentials, individual cash balances, per-symbol holdings and raw private account/receipt data. The operator-only original local evidence is retained with its SHA256 commitment in source-provenance.json but is not uploaded. The two gzip tapes preserve exact original metric bytes; each is shared by its two policy arms because the underlying tape hashes match exactly. All metric rows pass a strict whitelist of public-reference, aggregate third-party resting book, and fixed hypothetical exposure/budget fields. There are 12,000 distinct phase/symbol/time rows representing 24,000 actual observations over four completed worlds. Raw terminal per-symbol held amounts are redacted; computed common-exposure aggregate totals and aggregate depth rows preserved. Sanitization source is included.

Research scripts are stored as .py.txt to avoid adding executable modules or affecting CI. Restore original basenames for local reproduction with an authorized research checkout; PRECOMMIT_SHA256SUMS.txt applies to original names, content unchanged. Report/result metadata are sanitized; original local report digests provide provenance, not public account data. The actual tested source commit and tree plus source-file hashes are recorded separately; the documentation parent branch is an archival anchor, not a claim that it is the tested source. No default promotion.

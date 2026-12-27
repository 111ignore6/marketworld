# Research scoring audit v1 (opt-in prototype)

Source base: `b5dd069dad2832edc86821b52316360f60b40409`. The independent research schema is not an official result, ranking, admission path or default setting.

Run (from this candidate directory):
```bash
PYTHONPATH=/path/to/marketworld/src python -m unittest -v test_research_scoring
```

`research_score` accepts an independently replay-authenticated, completed run with one sampled market tick per decision and one additional terminal settlement tick. It retains the exact start-to-formal-close grid only after verifying the terminal sample duplicates equity **and market revision**. It refuses mismatched cadence or corrupted/incomplete samples. Paced markets with multiple ticks per decision need an explicit schedule; this prototype must not be used on them.

The ordinary marked curve is independently recalculated and checked with Decimal audit, but explicitly diagnostic. Terminal execution uses existing settlement oracle without modifying state, showing actual settled cash, counterfactual immediate partial sales, remaining inventory, and full-liquidation result only when executable. Partial-cash-only and partial-cash-plus-residual-mark sensitivities are **not a valuation interval**; neither is a promise of future executable sales. No composite or rank.

Optional tape is a caller-authenticated complete ordered source, not automatically authenticated by supplying a provenance string. Latest trade must agree with terminal mark. Distinguish last entrant-involved print, latest third-party print, published reference available before close, and relative small print and low depth flags. Last trade involvement or reference divergence alone is not proof of manipulation. Missing tape or reference is unknown. Thresholds are diagnostic, not calibrated ranking gates; an independently audited tape/source-binding adapter is required before any product integration.

`fixture-report.json` is an actual Python execution of a 180-decision synthetic thin-book adversarial fixture; it is not a production market result. `published-aggregate-scope.json` summarizes only available paired metrics from the published 175-arm engineering aggregate; no corrected risk metrics or tape-dependent diagnostics are claimed. `audit.py` in parent directory reproduces aggregate seed-block summaries.

The patch adds only an opt-in module and tests; it does not modify existing files or default scoring.

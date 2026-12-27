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

## Durable full-world extension

The opt-in `research_durable.durable_research` verifies an operator-frozen six-file commitment, requires a complete V14 sealed chain, performs the existing ledger/checkpoint/official score replay, scans every action/trade against the verified chain snapshot, checks all 180 sequential public release digests against independently regenerated world projection, and verifies continuous prehistory. Both inputs and recovered state are unchanged. Caller-supplied digests bind inspected bytes; this is **not** an external signature or proof of competition custody. The adapter strictly accepts continuous-v1 legacy roster/anchor policy, 120 history days, 30 formal days, six market windows/day, not paced. Newer policies or artifacts are refused rather than inferred.

Actual controlled source trials: `run_actual.py` buys 100 shares of three currently available instruments in decisions 1 and 180, using ordinary observed best asks, with no other trades. Both full 20/100 worlds (normal seed42 and supply_crisis seed43) generated independently using exact b5dd069, then read-only audited. This is a diagnostic, not a competitor or leaderboard. No thin depth was observed: all six terminal holdings fully executable. All six last prints involved entrant, but independently verified prior third-party trades and public reference show small deviations; do not claim manipulation. The previous thin-last-print fixture remains a deliberately synthetic failure test.

`audit_actual.py <world-directory>` captures operator-owned artifacts into a separate commitment and records the read-only research report. Set `MARKETWORLD_RESEARCH_WORLD` to an operator-supplied full sealed world to exercise integration tests. Tests copy evidence before corruption. Baseline test use: `python -m unittest -v test_research_scoring test_research_durable` (actual-world tests skipped without artifact). These utilities do not enable new default scoring.

The legacy 181 periods were reproducibly reduced to exactly 180 in all three verified worlds; total return and maximum drawdown are unchanged, per-observation volatility/positive ratio adjust. Report explicitly declines ranking.

### PR25 compatibility and Windows gate

The draft PR is stacked on the exact remote PR25 source `66a5d3e6a0a897324e7e239c6f8d53fee346d50d`. Direct `durable_research` deliberately accepts legacy policy only; alternate policy labels cannot qualify through a report. The opt-in combined verifier reconstructs the seeded roster, replays original durable actions/fills and ledger, creates a fresh full actual world with the fixed public-observable held-position policy and explicit combined knobs itself, and requires byte-identical canonical ordered action/fill digest, state fingerprint, settlement, score and public history/projection. This establishes matching behavior, not unique binary provenance or externally signed custody. It rejects a preexisting reproduction directory. It refuses arbitrary entrant strategies for the controlled variant if their behavior does not reproduce.

The Windows workflow runs normal42 legacy and supply43 combined (plus a fresh combined reproduction), each 20/100, 120 history and 180 formal windows. It retains research JSON only and refuses rank eligibility or missing held positions. The historic b5dd local evidence is archived unchanged under `docs/research/market-science/scoring-b5dd/`; it is **not** Windows evidence. Windows artifacts are required separately before claiming native acceptance.

Run a standalone actual world:
```bash
python tools/run_research_scoring_actual.py --seed 43 --scene supply_crisis --arm combined --work work-private --output research-evidence
```

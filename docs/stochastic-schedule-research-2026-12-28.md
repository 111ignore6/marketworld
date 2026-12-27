# Stochastic shock schedule research: not an official benchmark result

This draft is stacked on market-science PR25 (66a5d3e). Its generator experiment was conducted independently against PR24 b5dd069. No default engine, economic policy, score, matrix, control API, or released participant protocol changes. The research schedules cannot be combined with the parent draft's alternate quote and role policies; such interactions require a separate factorial experiment.

## Why

The fixed engineering scenario calendar is seed-independent: known onset, sector, signed shock, announced date and noise correction. A public-code-aware competitor could anticipate future scripted events once the scenario is identified. This is a scientific experimental-design limitation, distinct from premature projection leakage. Actual first-window public history alone also identified the exact seed in 4/4 captures when the candidate seed list was known (five example engineering seeds). A true blind benchmark needs high-entropy operator-private seeds and independent unseen event families, not removal of legitimate public history. Current process environment isolation is not an OS sandbox.

## Design

`stochastic-shock-v1-research` is an explicit Python-only option. Predefined ranges in the separate generator, chosen before outcome analysis, are independent of entrant decisions; named SHA-derived RNG streams isolate timing, sector, amplitude, duration, release lag/window, correction and opaque event ID. Same seed remains reproducible. The 30-day and 60-day schedule ranges are fixed to fit either horizon, not tuned to results. Public information still released exactly at the existing six-session coordinates; T+2 actual accounting may disclose physical effects before a later headline. Noise/speculation does not alter true accounting. The schedule is committed privately before formal trading, then the same committed configuration, version, parameters, event digest, public projection digest and private truth digest must reproduce. V2 adds only research-specific ledger header metadata; default bytes unchanged.

Standalone research writes only `research-report.json` with status `research-completed`, no official report or `independent_metrics` field. Existing typed/matrix paths also reject research markers before accepting any score. No CLI or typed settings exposure. Failed cells must remain failed; no retries/resampling to conceal a nonbinding shock.

## Scientific eligibility diagnostic

Counterfactual same-seed normal output > raw shock-imposed capacity is measured over target firm-days. Output change during the shock, actual paid sales/receipt change in V2 during shock+2 days, and V1 merely modeled sales/revenue are reported. Nonbinding cells are retained and labeled, never filtered, resampled or forced to differ. Eligibility is not a replacement leaderboard.

Initial 64 engineering seeds × 5 scenarios × 2 versions (640 generator cases, repeated) passed reproducibility, causal prefix, T+2 disclosure, correction and information-only truth invariance. Supply physical truth changed for 63/64 (V1) and 48/64 (V2) with only five firms; transition 64/64 both. A distinct precommitted 32-seed prospective engineering diagnostic at 20 firms yielded 31 binding (V1; 1 nonbinding) and 32 binding (V2), with modeled/actual receipts respectively affected. This is not an assurance all future shocks bind. No ranges were retuned to these outcomes. The standard-scale sample offers only engineering evidence.

## Actual protocol qualification (Linux, prior exact backend b5dd069)

Two independently derived engineering seeds, one per scenario and paired across models, were committed before execution (plan SHA256 00e56bd712f8464fd17df892687e321ea0cd3cba42a8fe3c8a9c3476056ecada). Each 20 firms / 100 backgrounds / 120 continuous predecessor sessions / 180 formal decisions, separate JSONL external fundamental baseline process. No hidden seed, scenario, effective shock magnitude/duration or private future schedule fields in all 720 actual requests. Four completed, independently regenerated and replayed; offline from retained files all four passed read-only replay with identical DB/report hashes and explicit research nonadmission.

| Model / scenario | Durable submit+cancel | Entrant actions | DB bytes | elapsed seconds |
|---|---:|---:|---:|---:|
| V1 noise | 59,099 | 220 | 3,297,280 | 71.80 |
| V2 noise | 58,787 | 189 | 3,284,992 | 50.58 |
| V1 supply | 60,476 | 276 | 3,391,488 | 49.82 |
| V2 supply | 59,587 | 197 | 3,338,240 | 72.80 |

Both rumors released at day12/window4 and corrected day14/window0. Supply headline day12/window5 in both. V2 supply: 18/36 firm-days baseline output above cap, actual output −10,259 units, sold −9,818, receipts −14,083,248 minor units. V1 supply: 36/36, output −19,692, sold −22,852, modeled revenue −25,909,919 minor. Total 237,949 durable actions. All ten fixed model/scenario public+truth hashes and all five network ledger digests matched b5dd069; both models reject mutated commitment and V2 rejects modified ledger marker. Targeted regression 56 passed, strict mypy on five core files clean.

## Windows gate

The separate workflow runs all four paired cells at standard scale on the exact draft SHA, tests generator+commitment tampering and no official admission, directly compares all 180 public world projections from each process's observations to independent expected projections, verifies retained disk state again without mutation, checks public prefixes and information-only no-truth-effect, records eligibility and hashes, and aggregates exact four native Windows cells. Artifacts contain sanitized inputs/results and hashes, not private world configuration or ledger bytes. Public engineering seeds are deliberately reproducible; do not call them blind test seeds. Until the exact workflow passes, Windows not verified.

Remaining: independently hidden high-entropy holdout, heterogeneous event families and onset/severity distributions, paid-flow/downstream effect calibration, fairness and against oracle schedule awareness, formal mixed-scenario participant study and versioned public contract, separately verified operator world/participant isolation. V2 cross-horizon raw reserve dependence remains a separate audit finding: 30→60 rewrites same-seed initial asset values. This patch does not claim to solve it.

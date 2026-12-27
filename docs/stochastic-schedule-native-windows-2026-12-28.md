# Native Windows stochastic schedule validation — PR29 exact head

Run [52150333973](https://github.com/111ignore6/marketworld/actions/runs/52150333973), source `ec71d0a3b4ab293208ca78b1d7af5bb3ed8374d3`, PR25 base `66a5d3e6a0a897324e7e239c6f8d53fee346d50d`. All four native Windows cells and aggregate succeeded. This evidence-only branch is based on that exact PR29 head; it does not advance the tested branch or alter the draft.

Independently downloaded all five published sanitized ZIPs and verified their exact GitHub artifact SHA-256, size and CRC (five matches). Aggregate's four result objects equal the four raw cell result objects exactly; each raw input equals its embedded input. All four identify the exact source SHA, native Windows, 20 firms/100 backgrounds, 120 continuous predecessor sessions and 180 formal decisions. Matched scenario seeds, event schedule hashes and actual news coordinates agree across models. The aggregate JSON and five archive digests are preserved in `stochastic-schedule-native-verified.json`; original ZIPs remain on the run for artifact retention period.

| Model / scenario | Durable submit/cancel actions | Entrant actions | DB bytes | Wall seconds |
|---|---:|---:|---:|---:|
| V1 rumor/correction | 59,099 | 220 | 3,297,280 | 77.68 |
| V2 rumor/correction | 58,787 | 189 | 3,284,992 | 41.85 |
| V1 supply | 60,476 | 276 | 3,391,488 | 79.94 |
| V2 supply | 59,587 | 197 | 3,338,240 | 36.46 |

Total: 237,949 durable actions, 882 entrant actions, 720 actual formal participant observations. All four had no private seed/scenario/future-event fields, exact world-view projection hash, causal prefix and independent world regeneration; sealed market read-only replay unchanged, no official report and matrix admission rejected. Constituent Linux prior evidence had identical durable action totals, entrant action totals, DB bytes and public projection SHA per cell. Timings are native runner observations, not laptop performance benchmarks.

Supply diagnostic: V1 had 36/36 target firm-days above raw cap in same-seed normal; output −19,692, sales −22,852, modeled revenue −25,909,919 minor units (not actual paid settlements). V2 had 18/36; output −10,259, sales −9,818, actual paid receipts −14,083,248 minor units. Diagnostic eligibility was defined before outcomes; no cell discarded or retuned. Rumor at day12/window4 and correction at day14/window0 for both engines; supply headline day12/window5 both.

Limitations: only two prospective reproducible engineering seeds and one deterministic fundamental baseline, not blind model-vs-model leaderboard. The 720 observations check API data separation, not filesystem sandboxing. Other scenario families and timing budgets are not qualified by this run. Nonbinding supply shocks observed in prior smaller worlds are explicitly retained, not silently filtered. Independent held-out families, high-entropy operator-private seeds, paid-flow/downstream effect calibration, real varied participants and isolation still needed. Research-only schedule remains excluded from official typed/matrix results.

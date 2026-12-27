# Real discretionary participant acceptance (2026-12-28 Beijing)

The exact ecd0de0 source ran two independent supervised economic HTTP trials with independent agents making decisions on participant-visible account, quotes, public disclosures and news. This is a POSIX source engineering pilot, complementing the previous native Windows engineering acceptance, not Windows certification of LLM invocation or a final model ranking.

Both trials shared the same 20 companies / 100 background participants, actual 120-day continuous prehistory, 30 formal days / 180 decisions, one held scenario and seed, fixed 60-second per-window budget and common 13 discretionary decision checkpoints. At other 167 windows both deliberately held with no actions; the filesystem mailbox transported human-like LLM decisions into HTTP in the same sandbox because isolated local command network namespaces could not reach a separate sandbox's loopback listener. It did not generate strategy decisions. Each agent independently observed and acted at all 13 checkpoints, including two explicit no-action decisions. No inference took place at the other 167 windows. Each client negotiated and acknowledged completion; the operator independently evaluated read-only and checked that database and report hashes remained unchanged.

| Arm | Accepted / fills | Marked and fully liquidated return | Max drawdown | Durable actions |
|---|---:|---:|---:|---:|
| One | 26 / 26 | 2.358975% | 0.366423% | 60,099 |
| Two | 28 / 28 | 1.579644% | 0.016756% | 60,157 |

Same exogenous public projection SHA-256. Both had no unliquidated inventory after the last decision. There is no statistical inference of capability from these two arms.

## Validity warning: mechanically exploitable initialization

Both entrants independently noticed that initial discounted maker quotes jumped toward reference after a first trade. In F07, both started 1924 / 1928 with unchanged reference 2040. The arm that bought one first had quote 2011 / 2015 on the next round, while the other held 1924 / 1928 through round 6; after that arm bought, its quote similarly moved to 2012 / 2016 at round 7. This is consistent with maker midpoint using a genesis price anchor as a last actual trade even where volume was zero and last_trade_tick null. The background actually cancels and refreshes each window; simple refresh frequency is not the causal issue.

An isolated 12-run V14 Lab control fixture (one firm, one finite maker, one entrant, fixed five ticks) tested differing initial anchors and zero/one/1500 share purchases, baseline vs experimental maker reference fallback on untraded instruments. Independent recovery and seal passed all twelve. Existing one-share round trip net +82 minor units versus candidate −5; 1500-share round trip +121546 versus −7560. Aligned genesis/reference cases equal. Candidate is not integrated into the official default: full-world prehistory, actual print, scenarios, classification, reproducibility and fair holdout comparisons still require qualification; other strategies' genesis anchor use also needs examination. Do not rewrite prior results or imply this removes all possible exploitation.

## Product implications

Display persistent company/sector metadata and published disclosure deltas, compact nonzero positions, own execution receipts and fills (distinct from HTTP 202 transport receipt), explicitly labeled bid/ask depth and references, news chronology and historical series including absent traded bars. Browser is a first-user participant and debug interface, not an extra participant in a live external-agent run. Keep credentials run-scoped and private. The operator owns final independently replayed performance evaluation.

Machine-readable sanitized evidence: `economic-live-llm-paired-2026-12-28.json`.

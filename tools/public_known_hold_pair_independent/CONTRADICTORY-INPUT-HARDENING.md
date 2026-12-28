# Independent pure-metrics hardening (source only)

Parent independent verifier 053f6524057c0a650034ef3ce9d380ceb3ff9568. Frozen exchange/nominal host f1733a1bfb9fcb585a8c9145468eb2582d013d7d unchanged. No exchange/market, private custody, blind enrollment or ranking was run. Do not use the old external hashes in a future Stage A/B manifest.

The original pure reducer accepted contradictory synthetic timeline inputs even though the full actual sealed independent replay separately validates state, event attachment and settlement. To reproduce against the exact old source, materialize the old metrics module as `old_metrics.py` alongside the new test module and use the `false_pass_inputs()` iterator with the old/new functions. The fixed positive fixture now matches the event **shape**, not actual data: one advance and accepted submissions (each synthetic trade is attached to a submit) per tick, cumulative traded shares and turnover. All counts and numbers below are fictional fixture diagnostics.

| contradictory fictional input | old reducer / matched pair | new pure reducer |
|---|---|---|
| rejected submit with actual trade attached after pre-effect prefix | accepted | rejected |
| cancel with trade attached | accepted | rejected |
| same trade ID across two symbols | accepted | rejected |
| extra paid submit after formal post-background cut w193, next quote reconciled | accepted, effective-before-public target contrast numerator 6099305703125 / denominator 903531759 bps instead of 6729765625 / 6897189 | rejected |
| extra paid submit after final formal cut w720 | accepted, formal paid turnover inflated outside final cut | rejected |
| reference changes/reverts within a single nominal day | accepted | rejected |
| nominal target repeated four times | accepted by prior predicate (length=4 but only one distinct issuer) | rejected |

All eight pure metric tests and three pure external verifier tests passed locally, including positive/negative response signs, no-trade null, accepted historical trade not included in the formal count, passive counterparties, prior-effect and public cumulative cuts. Direct isolated startup exercised with `python -I -B` plus an explicitly pinned sibling import path; the actual external supervisor must independently bind both sibling raw hashes, exactly as planned. No native market test was performed here. The matched regression code independently replays old acceptance and new rejection for all six timeline contradictions using `false_pass_inputs()`, and the nominal duplicate is checked explicitly.

Actual source semantics: `src/marketworld/market/order_book.py` at exact f1733... generates trade IDs `f"{self.instrument_id}-{trade_number}"` and verifies this on replay, so a trade ID is unique across listed instruments. `src/marketworld/scenarios/bound_formal_engine.py:apply_decision` applies only actual nonempty typed actions to the manager; an explicit hold with empty actions makes no durable action. The known pair runtime requires origin cut equal to apply cut and no receipts. Formal `finalize_exchange` makes exactly one actual terminal advance to 841. The corrected pure reducer allows historical accepted submits and valid active/passive parties, requires actual accepted submit attachment plus globally unique trade IDs, forbids any further durable event at a formal tick once its actual cut has closed, checks the terminal advance, and checks all 24 nominal daily reference points for invariance. Target basket is independently derived from the frozen materials-industry command and actual typed firms, exactly four distinct symbols. No horizons, weights, null coverage or sign thresholds changed. Other 16 firms can experience indirect network spillover; their aggregate is descriptive and is not an untreated causal control.

Full projection evidence means independent chain, action order, quotes/depth/public tape and all-account settlement. It does not claim regeneration of every background policy choice. Post-effect role summaries are hash-bound diagnostics, and pre-effect 192-window summary bytes are compared separately. Actual terminal, physical and nominal effects remain unmeasured pending authorized native qualification.

Raw SHA-256:
- metrics `3db3902dcfb09e350c85b819d002c1fe7a5eb1b3cabbee738955705490a40929`
- external verifier `e39d2d882cb1abf4eaf3851415c280a038e3a672d47d626ec832c8cec5fe6e25`
- metric regression `8dd31e4d146fb8450b9983a93c67f6b40e4d513f7c963c6cc1cb12893cc2ba22`
- unchanged external verifier tests `185510e35b6feb777a606cb4824021852f40d27dbe2b19ba38d73ae379ea75ff`

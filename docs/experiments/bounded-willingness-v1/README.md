# Research-only individual background willingness

This draft stacks on market-science PR25, parent remote `66a5d3e6a0a897324e7e239c6f8d53fee346d50d` (tree `42ba3d4afa1d98956d45a91928d28f64b62d4daf`). It does not promote any policy or modify the stable backend or the existing 60-arm factorial.

**Defect.** Liquidity and momentum traders accepted the opposite best quote without individual willingness limits. In exhausted thin books, an already-held share could be sold to such actors at 10× the released reference, and an executed extreme price could affect subsequent maker quotes. Real durable fills distinguish this from a valuation-only artifact.

**Candidate.** `--willingness-policy bounded-willingness-v1` checks the existing price-taking intent using the public reference, heterogenous actor urgency from a separately named deterministic random stream (liquidity 200–800bps; momentum 500–1500bps; ±100bps per window), available cash/holdings, and lot sizes. The exchange itself has no new price clamp. It does not invent counterparty fills, alter public economic truth, or consult future facts. Maker, value and noise roles are unchanged. The default `unbounded` retains exact prior behavior. The candidate is independently versioned through continuous and separately traded history, formal matching and reports; official baseline admission rejects it. These illustrative parameter ranges are not a calibration claim.

## Completed source evidence

|20/100 legacy-liquidity supply crisis, seed 7|Original PR25|Patched implicit default|Bounded|
|---|---:|---:|---:|
|Actual designated high sell fills|136|136|0|
|High sell gross (minor units)|3,935,220|3,935,220|0|
|High sell fees (minor units)|1,887|1,887|0|
|Marked total return|3.82613%|3.82613%|0.020871%|
|Actual entrant fills|860|860|799|
|Two-sided symbol-windows|2172/3600|2172/3600|3012/3600|

Original and patched implicit default have identical independent state and exact public history/window evidence SHA-256s. All three completed 120 predecessor sessions and 180 formal decisions, sealed, independently recovered, and passed read-only durable hash chain verification.

The high sell number counts **actual executed designated sell orders**. Net sale proceeds after fees are not realized round-trip profit, and marked equity is not liquidation value. See `source-evidence.json` for exact counts and digests, including the four actual 5/10 combined maker-anchor/role ordinary cash/momentum diagnostic worlds. Those smaller comparators preserved actual paired fingerprints and momentum fills (124) for this seed; they are not proof of broad absence of side effects.

## Native preregistered qualification

`tools/willingness_research_manifest.json` fixes six cells, two arms each, all 20 firms/100 backgrounds, 120 continuous historical sessions + 180 decision windows, 300 s and 1 GiB per arm. Two legacy-liquidity attacks test supply and normal scenes at seed 7. Two combined maker-anchor/role arms use ordinary cash and momentum at seed 7, plus two additional combined momentum scene/seed cells with the engineering holdout seed fixed before execution. Every arm is required; independent induced market paths may differ, exogenous public projections must match within each pair. Both bounded attack arms must have zero actual high sell fills, and the known legacy supply arm must reproduce all 136. Ordinary strategy outcomes are retained without cherry-picked return thresholds. No model ranking or policy promotion.

Native workflow: `.github/workflows/windows-market-willingness-research.yml`. It keeps failed arm statuses, exact source/manifest/tool hashes, real fill counts/fees, resource metrics, and independent recovery. Only sanitized summaries are uploaded; databases, tokens, account snapshots and raw tape remain private.

The candidate remains research-only. Other actor behavior, pricing under stale/biased *public* references, quote depth, market impact and alternative systematic attacks remain separate validity questions. Independent replay verifies durable state/score, not independent recomputation of each background intent. Native results are pending when this document is written.

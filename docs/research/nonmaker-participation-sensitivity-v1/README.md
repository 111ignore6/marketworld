# Research-only non-maker participation scale sensitivity

2026-12-28. New source-triggered diagnosis: existing `build_roster(... liquidity_profile="notional-v1")` scales maker inventory and lots according to notional capacity, while non-maker initial lots stay seeded 1–4 per intent. Each has 100,000,000 minor cash at genesis and approximately 256–319 stock shares. This may explain disproportionate entrant share of actual matched volume. No product/default or frontend change, no full hour, no formal model evaluation, no native Windows claim.

## Frozen design

Separate direct research driver SHA256 `3358373118ea962cc3725a02216ae69ed71358b4945ef95ae3315abca315a088`, guarded package commitment `6b1aa4acda23a45228b90ffbbb7b07431734fb8ff4f92fb321246d89d545a39a`. New deterministic seeds 1201,1301,1409,1511 fixed before results. Identical actual 120-day continuous prehistory prefix cloned before first formal tick. Original **single-level** inventory-v1 maker/75:25 anchor and all strategy policies fixed (not ladder). One modification in research driver only: copy nonmaker roster objects with lots multiplied by 1/4/16, leave maker lots, initial capital/stock, positions, account state and all other intent rules unchanged. No new cash or shares and no artificial fills. Normal V2, 20 firms/100 backgrounds (64 nonmakers), 24 windows/day, seeded-stratified roles, notional-v1, reference-on-untraded-v1, bounded-willingness-v1; same early public scripted events. Fixed baseline-selected instrument, absolute quantity = baseline observed largest eligible aggregate ask, same bounded price limit = baseline ask + 3 base spreads, initial worst-case cost+fee <=50% cash. Hold versus one aggressive order per profile, cancel any unfilled residual using actual durable action. Two workers, 13 formal ticks, every branch actual matching and independent read-only hash/state/cash/fill replay. Pre/post immediate and +1/+4/+12 snapshots, all accepted/rejected orders retained. No parameter tuning or rerolls.

## Results — all 24 actual partial branches replay successfully

| Nonmaker lot multiplier | Hold background-only volume median (shares) | Hold mean size per background trade median (shares) | Entrant share of actual full-arm market volume median | All four hold total background trades | Hold insufficient-position rejects |
|---|---:|---:|---:|---:|---:|
| x1 | 1,188 | 2.352 | 89.68% | 2,021 | 0 |
| x4 | 4,746 | 9.398 | 68.49% | 2,022 | 0 |
| x16 | 18,852 | 37.478 | 35.29% | 2,018 | 7 |

Across four hold worlds, background-only volume was 4,789/19,144/76,206 shares; trade counts essentially unchanged. Thus participation-size imbalance is a strong diagnosed cause of **volume concentration**. The same aggressive requested quantities (5,866–11,044 shares by seed) filled entirely in x1, but slightly partial in all x4 (3–15 shares missing) and x16 (15–75 shares missing): scaled background orders had already consumed a little same-price maker inventory. All partial residual cancellations accepted; no forced fill. Full-arm entrant shares span 82.10–90.19% x1, 53.35–69.66% x4, 22.09–36.49% x16.

### Inventory and actual rejection audit

x1/x4 zero background rejects in all eight arms each. x16 seven distinct seed-hold rejects, exactly mirrored in corresponding full arms, 14 actual count across eight arms:

- Seed1201 noise SELL at logical ticks 125,126,127,128: one each, insufficientpositionerror.
- Seed1511 noise SELL at ticks 131,132,133: one each, insufficientpositionerror.
- Seeds1301/1409 no rejects. No value, momentum, liquidity or maker rejection in this test.

The exact role/tick aggregates are saved separately; no private identities published. Under x16 one additional nonmaker zero-stock account appears in each of 3/4 seeds; none in x1/x4. No negative cash or available cash. Minimum final nonmaker available cash in x16 full arms remains ≥92,804,128 minor. The common historical prefix nonmakers have ~6.38bn total cash, 21,988–23,306 total shares. Actual binding constraint is **inventory**, not inability to place financial orders or failure of matching. Consistent with current noise intents not capped by available holdings; bounded willingness applies to momentum/liquidity, not noise/value. Do not hide legitimate capital rejection or force fills.

### Price response and market structure

All four aggressive arms per multiplier eliminate the whole available ask immediately; it replenishes by +1. Spread median 8 ticks before and after refresh, unchanged across profiles. Within-profile full-minus-hold median midpoint impact at +1/+4/+12: x1 1.5/1/1.5 ticks, x4 and x16 1.5/1/1.75 ticks. No robust increase in sustained price response from volume scale. Same shape single-level maker means no depth guarantee, no multi-level fix claimed. Scaling background lots can address participation concentration but is not sufficient to establish realistic economic elasticity, especially as large naive multipliers exhaust finite account inventory.

## Recommendation

Do **not** enable x4 or x16 by default based on these four deterministic seeds. Investigate separately versioned role-conditioned, notional-sized orders using available holdings/cash, bounded heterogeneous demand and reservation values, where capital distribution, lot size, turnover and behavior jointly calibrated against observable design goals. Preserve rejection semantics and research holdout; if any candidate is chosen for further work, preregister it and compare genuine multi-policy, cross-seed, full-duration scenarios. This sensitivity alone does not establish model rankings or that market is ineffective.

## Reproduction and archive

Use extracted guarded package runtime `/tmp/pr56-audit/runtime/packages`; scripts under `/tmp/mw-b-ladder`. Run `PYTHONPATH=/tmp/pr56-audit/runtime/packages python -B /tmp/mw-b-ladder/participation_driver.py /tmp/mw-b-ladder/participation-results` with nonexistent output; then non-mutating `python -B /tmp/mw-b-ladder/participation_analysis.py` and `PYTHONPATH=/tmp/pr56-audit/runtime/packages python -B /tmp/mw-b-ladder/participation_reject_audit.py`. Independent analyzer SHA256 `99aa5f70ead28b665062e6980a1b9523107df8bab6978c5e4c2e972dca08ae0b`. Archived exact precommit/run log, safe full result and analysis compressed, exact role rejection aggregates, no raw DB/credentials.

- `participation-results.json.gz`: 12,318B, SHA256 `de8a535b6f520ab87b4b22d223fc43427cac7cf33b27ceb26c0edac3557ff39e`; decompressed 116,829B SHA256 `1be7a6baa1482b46bdc4ffac25d802c888eb14d75b6ffc07fcc1cc4aac30531f`.
- `participation-analysis.json.gz`: 5,644B, SHA256 `bca92f6949708a13c88ffcfe23dc806cb7680898779ee9bc428d9fa47dfb8ed7`; decompressed 132,869B SHA256 `a44e1c1c0d38423412f6e238c7d060577dd27dc3d7db2b76a5132691753758ff`.

All 24 runs completed the precommitted partial tick horizon and exact ledger recovery; no full market completion, formal score or platform acceptance is asserted. The original default remains preserved. 

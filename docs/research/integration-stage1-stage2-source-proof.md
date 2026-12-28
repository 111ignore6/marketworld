# PR63 integration stage1+2: source-only, not an admitted profile

Stage1 752280723185decfd6ab59b97546b273e1b67562 tree c8e5c2782e3eaf06fff4a9ace058040fb69b1638 (repaired PR63 parent c7f3d39bb7e50338bf1788b8ac89c35eaf940196). Exactly 18 source changes: 16 bound fee engine/genesis/prepared replay from ba670ff4104bb0037d5c06cf25809f6a94a4b0e4, 2 nominal physical exact archived source 4b7cfa4e5b30ef26d65a2808f6512b378a2f6270. Only actual conflict runs/experiment.py: subtracting PR63 Side/TopPriceDepth import and top_price_depth accessor from target exactly recovered guarded original; adding only those to fee source preserved fee changes and PR63 depth method. All18 compile, all18 postcommit exact content verified. Legacy canonical generator entry and writer+verifier exact unchanged; nominal writer distinct. No actual combined profile or default modification.

Pure read-only exact source-overlay check (not physical installed package): all18 imports, exact legacy manifest SHA fa86cbdf8941b0eeff2d96e4f106e025606d09a874facd17f4901841eaca7b48, schema a6b1057359d2e19fd9f6bfdc310793a4f513795bcbfaba63b1e6e7bd1e4e15f0, config payload/fingerprint 3b4f995eba0859540c8b396e0ba7c347a06d26ec32cd115aad93831b88bdb19e. Empty ExperimentRun at tick0 top_price_depth(F01,BUY) None (actual method, no market action). Actual Plan constructor all six old IDs exact: v1 bca0315b1f11eeb2bf897ca387af997a1fa2fa0b7e7d8a88afe2762bb341d1fc, V2 scripted827c61370b98c1362558f906163ceba639620372bcd3445f751d7b900fd22ff4, ladder5a590c1f15997706f7c3fde14a66f46dc6c782dc0723c5e0fca895bf0ba731ec, role d4c2d7d6334bb723e4fa661f3356ad4cbafb23df7402ae24e19594c75b08d91f, prior close161cd3e7eb893aff724a6e729e566c55f011a34238831c733713c2275509d6c3, combined cd36a1d10e815a7e63af407e44734772e2b7953f23305890f9ce92f74c95d896. Old actor candidate source lock compared against merged source hashes: 12 mismatches, correctly expected denial, not physically invoked. Do not modify old locks; use original artifacts, new admission separate. No market run.

Stage2 875feae749060683cad7ddfcf5dece0dd29a5454 tree 8a939a5aef7f8548daf6975e1ff6ce640223dc55. Exactly two new files:
- src/marketworld/scenarios/background_market_carry_actor_research.py SHA256 0162a1913e72a7107bac953c08e3197a65b473d9814ce7caa48c874d5f8276dd (derived old actor eb26b7e...; same seeded phase permutation, cancellation traversal, group/prefetch and old FIFO matching)
- tools/integrated_actor_pure/check_carry_actor.py SHA256 ce811dca74cb815065a3b03991d551bc650c2b42467cf95c2ace52558f588d5a

New actor requires exact bound carry config/lot1, tick1–120 fixed-sizing/genesis-open history, tick121+ formal role-notional/prior-close, 24-grid, inventory-v1/reference-on-untraded/ bounded willingness, seeded refresh. Maker/bounded taker/role sizing legacy floor replaced by exact unit carry reserve. Fresh cash helper passes actual run.account callable, dereferences immediately before each would-be BUY in the group transaction, caps/skips; no cached group account/prefetch. SELL inventory/willingness unchanged. Formal sizing audit emitted amount is recorded only after this final cap; skip counts updated, planned size recorded separately. No old module modified and no admission. Pure proof executed once on exact new actor and merged ExperimentRun loaded in memory with exact bound fee modules; no RunManager or market, no claim actual group commit.

Actual pure stdout:
```
exact legacy16 / carry15 31567 31568 29595
maker exact bid/unchanged sell Intent(slot='bid', side=<Side.BUY: 'buy'>, price_ticks=1972, quantity=15) Intent(slot='ask', side=<Side.SELL: 'sell'>, price_ticks=1982, quantity=24)
bounded taker liquidity 15
bounded taker momentum 15
fresh final gate maker 15 then skip [31567, 1972]
fresh final gate value 15 then skip [31567, 1972]
fresh final gate momentum 15 then skip [31567, 1972]
fresh final gate noise 15 then skip [31567, 1972]
fresh final gate liquidity 15 then skip [31567, 1972]
formal role sizing and final audit value {'windows': 1, 'original_intents': 1, 'capped_cash': 1, 'sized_intents': 1, 'fresh_cash_capped': 1, 'emitted_intents': 1, 'original_quantity': 16, 'emitted_quantity': 7, 'emitted_notional': 13804, 'emitted_buy': 1} {'windows': 1, 'original_intents': 1, 'capped_cash': 1, 'sized_intents': 1, 'sizing_skips': 1, 'skip_cash': 1, 'fresh_cash_skipped': 1}
formal role sizing and final audit momentum {'windows': 1, 'original_intents': 1, 'capped_cash': 1, 'sized_intents': 1, 'fresh_cash_capped': 1, 'emitted_intents': 1, 'original_quantity': 16, 'emitted_quantity': 7, 'emitted_notional': 13804, 'emitted_buy': 1} {'windows': 1, 'original_intents': 1, 'capped_cash': 1, 'sized_intents': 1, 'sizing_skips': 1, 'skip_cash': 1, 'fresh_cash_skipped': 1}
formal role sizing and final audit noise {'windows': 1, 'original_intents': 1, 'capped_cash': 1, 'sized_intents': 1, 'fresh_cash_capped': 1, 'emitted_intents': 1, 'original_quantity': 16, 'emitted_quantity': 7, 'emitted_notional': 13804, 'emitted_buy': 1} {'windows': 1, 'original_intents': 1, 'capped_cash': 1, 'sized_intents': 1, 'sizing_skips': 1, 'skip_cash': 1, 'fresh_cash_skipped': 1}
formal role sizing and final audit liquidity {'windows': 1, 'original_intents': 1, 'capped_cash': 1, 'sized_intents': 1, 'fresh_cash_capped': 1, 'emitted_intents': 1, 'original_quantity': 16, 'emitted_quantity': 7, 'emitted_notional': 13804, 'emitted_buy': 1} {'windows': 1, 'original_intents': 1, 'capped_cash': 1, 'sized_intents': 1, 'sizing_skips': 1, 'skip_cash': 1, 'fresh_cash_skipped': 1}
pure_account_carry_sizing_counterexamples True actual_market_runs False

```

Next required actual wiring: bound history writer + formal runtime with new actor; independent paid FeeSettlementTrace and own projection, bound risk adapter, nominal physical new Plan and source lock. No combined product/official rank until qualification.

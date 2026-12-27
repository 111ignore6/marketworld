import tempfile
from pathlib import Path

import pytest

from marketworld.market.models import Side
from marketworld.scenarios.background_market import (
    BackgroundTrader,
    execute_background_window,
)
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.v10_init import InitManifest, initialize_v10


def run(ask, policy):
    with tempfile.TemporaryDirectory(prefix="audit-") as t:
        path = Path(t) / "world.sqlite3"
        maker = BackgroundTrader("maker", "F01", "maker", 2, 100_000_000, 3)
        trader = BackgroundTrader("liquidity", "F01", "liquidity", 1, 100_000_000, 10)
        roster = (maker, trader)
        manifest = InitManifest.model_validate(
            dict(
                run_id="world",
                seed=7,
                duration_ticks=10,
                fee_bps=5,
                equity_sample_interval_ticks=1,
                instruments=[dict(instrument_id="F01", name="F01", initial_price_ticks=2000)],
                participants=[x.participant().model_dump() for x in roster]
                + [dict(participant_id="entrant", cash_minor=100_000_000)],
            )
        )
        tokens = initialize_v10(path, manifest, engine="v14-lab")["participant_tokens"]
        rows = []
        with open_hybrid_manager(path) as manager:
            ps = {
                x.participant_id: manager.authenticate("world", tokens[x.participant_id])
                for x in roster
            }
            ep = manager.authenticate("world", tokens["entrant"])
            # entrant's ask is posted before background trades

            for w in range(1, 11):
                manager.advance_run("world", w)
                execute_background_window(
                    manager,
                    "world",
                    roster,
                    ps,
                    {"F01": 2000},
                    7,
                    w,
                    maker_policy="inventory-v1",
                    willingness_policy=policy,
                )
                run = manager.get_run("world")
                quote = run.snapshot("F01")
                if w == 1:
                    r = manager.submit_order(
                        ep, "buy", "buy", "F01", Side.BUY, quote.best_ask[0], 2
                    )
                    assert r.accepted and sum(x.quantity for x in r.trades) == 2, r
                    r = manager.submit_order(ep, "ask", "ask", "F01", Side.SELL, ask, 2)
                    assert r.accepted, r
                    quote = run.snapshot("F01")
                rows.append(
                    dict(
                        w=w,
                        bid=quote.best_bid,
                        ask=quote.best_ask,
                        last=quote.last_price_ticks,
                        entr_cash=run.account("entrant").cash_minor,
                        entr_qty=run.account("entrant").positions.get("F01", 0),
                        maker_qty=run.account("maker").positions.get("F01", 0),
                        liq_qty=run.account("liquidity").positions.get("F01", 0),
                    )
                )
            head = manager.checkpoint_run("world")
        before = recover_hybrid(path)
        sealed = seal_hybrid_hot(
            path,
            "world",
            through_sequence=head,
            codec="zstd-19",
            omit_chain_hashes=True,
            compact_hex_identifiers=True,
            reference_trade_order_ids=True,
        )
        assert sealed["verified"] and before == recover_hybrid(path)
        return rows


@pytest.mark.parametrize(
    ("policy", "ask", "net", "quantity", "max_print"),
    [
        ("unbounded", 2005, 2, 0, 2006),
        ("unbounded", 20000, 35974, 0, 20000),
        ("unbounded", 2000000, 3993994, 0, 2000000),
        ("bounded-willingness-v1", 2005, 2, 0, 2006),
        ("bounded-willingness-v1", 20000, -4006, 2, 2005),
        ("bounded-willingness-v1", 2000000, -4006, 2, 2005),
    ],
)
def test_actual_thin_book_and_recovery(policy, ask, net, quantity, max_print):
    rows = run(ask, policy)
    assert rows[-1]["entr_cash"] - 100_000_000 == net
    assert rows[-1]["entr_qty"] == quantity
    assert max(row["last"] for row in rows) == max_print


def test_invalid_willingness_rejected_before_world(tmp_path):
    from typing import cast

    from marketworld.scenarios.background_market import WillingnessPolicy
    from marketworld.scenarios.economic_trial import cash_baseline, run_economic_trial
    from marketworld.scenarios.economic_world import WorldConfig

    with pytest.raises(ValueError, match="invalid background willingness policy"):
        run_economic_trial(
            WorldConfig(1, firms=5, background_traders=5),
            tmp_path / "invalid",
            cash_baseline,
            willingness_policy=cast(WillingnessPolicy, "invalid"),
        )
    assert not (tmp_path / "invalid").exists()


@pytest.mark.parametrize("history", ["reference", "traded-v1", "continuous-v1"])
def test_willingness_composes_with_orthogonal_research_and_replay(tmp_path, history):
    from marketworld.scenarios.economic_trial import _replay, cash_baseline, run_economic_trial
    from marketworld.scenarios.economic_world import WorldConfig, generate_world

    config = WorldConfig(42, firms=5, background_traders=10)
    opts = dict(
        maker_policy="inventory-v1",
        liquidity_profile="notional-v1",
        history_mode=history,
        maker_quote_anchor_policy="reference-on-untraded-v1",
        background_role_allocation_policy="seeded-stratified-v1",
        range_codec="zstd-9",
    )
    results = {}
    for policy in ("unbounded", "bounded-willingness-v1"):
        root = tmp_path / policy
        report = run_economic_trial(config, root, cash_baseline, willingness_policy=policy, **opts)
        assert report["willingness_policy"] == policy
        assert report["recovery_verified"] is True
        assert report["maker_quote_anchor_policy"] == opts["maker_quote_anchor_policy"]
        assert (
            report["background_role_allocation_policy"] == opts["background_role_allocation_policy"]
        )
        if history != "reference":
            assert report["traded_prehistory"]["willingness_policy"] == policy
            assert report["traded_prehistory"]["recovery_verified"]
        recovered = _replay(
            root / "market.sqlite3",
            generate_world(config),
            history_mode=history,
            liquidity_profile="notional-v1",
            expected_actions=report,
            expected_history=report.get("traded_prehistory"),
            background_role_allocation_policy="seeded-stratified-v1",
        )
        assert recovered[0] == report["state_fingerprint"]
        assert recovered[1] == report["independent_metrics"]
        assert recovered[3] == report["terminal_liquidation"]
        results[policy] = report
    assert (
        results["unbounded"]["public_projection_sha256"]
        == (results["bounded-willingness-v1"]["public_projection_sha256"])
    )


def test_implicit_willingness_is_exact_explicit_baseline(tmp_path):
    from marketworld.scenarios.economic_trial import cash_baseline, run_economic_trial
    from marketworld.scenarios.economic_world import WorldConfig

    cfg = WorldConfig(43, firms=5, background_traders=10)
    opts = dict(
        maker_policy="inventory-v1", liquidity_profile="notional-v1", history_mode="continuous-v1"
    )
    default = run_economic_trial(cfg, tmp_path / "implicit", cash_baseline, **opts)
    explicit = run_economic_trial(
        cfg, tmp_path / "explicit", cash_baseline, willingness_policy="unbounded", **opts
    )
    assert default["willingness_policy"] == explicit["willingness_policy"] == "unbounded"
    for key in (
        "state_fingerprint",
        "public_projection_sha256",
        "independent_metrics",
        "terminal_liquidation",
        "entrant_actions",
        "background_fills_on_actions",
    ):
        assert default[key] == explicit[key]
    for name in ("public-traded-history.json", "public-window-evidence.jsonl"):
        assert (tmp_path / "implicit" / name).read_bytes() == (
            tmp_path / "explicit" / name
        ).read_bytes()

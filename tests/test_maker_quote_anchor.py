"""The maker's untraded genesis valuation is not an actual market print."""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.runs.checkpoint import RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
from marketworld.scenarios.background_market import (
    DEFAULT_MAKER_QUOTE_ANCHOR,
    BackgroundTrader,
    MakerQuoteAnchorPolicy,
    execute_background_window,
)
from marketworld.scenarios.economic_trial import cash_baseline, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.v10_init import InitManifest, initialize_v10

CANDIDATE: MakerQuoteAnchorPolicy = "reference-on-untraded-v1"


@pytest.mark.parametrize("policy", [DEFAULT_MAKER_QUOTE_ANCHOR, CANDIDATE])
@pytest.mark.parametrize("quantity", [0, 1, 1500])
@pytest.mark.parametrize("initial", [1587, 2040])
def test_real_finite_maker_anchor_and_recovery(tmp_path: Path, policy, quantity, initial):
    spec = InstrumentSpec("F07", "F07", initial_price_ticks=initial)
    # A single finite maker isolates the effect from other decision traders.
    maker = BackgroundTrader("maker", spec.instrument_id, "maker", 6301, 100_000_000, 63010)
    manifest = InitManifest.model_validate(
        {
            "run_id": "world",
            "seed": 7,
            "duration_ticks": 3,
            "fee_bps": 5,
            "equity_sample_interval_ticks": 1,
            "instruments": [
                {"instrument_id": "F07", "name": "F07", "initial_price_ticks": initial}
            ],
            "participants": [
                maker.participant().model_dump(),
                {"participant_id": "entrant", "cash_minor": 100_000_000},
            ],
        }
    )
    path = tmp_path / "world.sqlite3"
    tokens = initialize_v10(path, manifest, engine="v14-lab")["participant_tokens"]
    with open_hybrid_manager(
        path,
        checkpoint_layout=RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    ) as manager:
        maker_principal = manager.authenticate("world", tokens[maker.participant_id])
        entrant = manager.authenticate("world", tokens["entrant"])
        principals = {maker.participant_id: maker_principal}
        options = dict(maker_policy="inventory-v1", maker_quote_anchor_policy=policy)
        manager.advance_run("world", 1)
        execute_background_window(
            manager, "world", (maker,), principals, {"F07": 2040}, 7, 1, **options
        )
        run = manager.get_run("world")
        first = run.snapshot("F07")
        stale = initial == 1587 and policy == DEFAULT_MAKER_QUOTE_ANCHOR
        assert first.last_trade_tick is None and first.cumulative_volume == 0
        assert first.best_bid and first.best_ask
        assert (first.best_bid[0], first.best_ask[0]) == ((1924, 1928) if stale else (2038, 2042))
        if quantity:
            assert quantity <= first.best_ask[1]
            receipt = manager.submit_order(
                entrant, "buy", "buy", "F07", Side.BUY, first.best_ask[0], quantity
            )
            assert receipt.accepted and sum(t.quantity for t in receipt.trades) == quantity
        manager.advance_run("world", 2)
        refresh = execute_background_window(
            manager,
            "world",
            (maker,),
            principals,
            {"F07": 2040},
            7,
            2,
            **options,
        )
        second = run.snapshot("F07")
        assert refresh.cancelled == 2 and refresh.cancelled_accepted == 2
        assert second.best_bid and second.best_ask
        if quantity == 0:
            assert (second.best_bid, second.best_ask) == (first.best_bid, first.best_ask)
            assert second.last_trade_tick is None and second.cumulative_volume == 0
        else:
            assert second.last_trade_tick == 1 and second.cumulative_volume == quantity
            receipt = manager.submit_order(
                entrant, "sell", "sell", "F07", Side.SELL, second.best_bid[0], quantity
            )
            assert receipt.accepted and sum(t.quantity for t in receipt.trades) == quantity
            net = run.account("entrant").cash_minor - 100_000_000
            assert net == (
                {1: 82, 1500: 121546}[quantity] if stale else {1: -5, 1500: -7560}[quantity]
            )
        manager.advance_run("world", 3)
        head = manager.checkpoint_run("world")
    before = recover_hybrid(path)
    result = seal_hybrid_hot(
        path,
        "world",
        through_sequence=head,
        codec="zstd-19",
        omit_chain_hashes=True,
        compact_hex_identifiers=True,
        reference_trade_order_ids=True,
    )
    assert result["verified"] and recover_hybrid(path) == before


def test_trial_rejects_invalid_policy_before_world(tmp_path: Path):
    root = tmp_path / "invalid"
    with pytest.raises(ValueError, match="invalid maker quote anchor policy"):
        run_economic_trial(
            WorldConfig(1, firms=5, background_traders=5),
            root,
            cash_baseline,
            maker_quote_anchor_policy=cast(MakerQuoteAnchorPolicy, "bad"),
        )
    assert not root.exists()


@pytest.mark.parametrize("history", ["reference", "traded-v1", "continuous-v1"])
def test_candidate_and_retained_baseline_replay_same_public_truth(tmp_path: Path, history):
    # Use one maker per instrument, so formal and history quotes are observable
    # without other trader behavior obscuring the policy under test.
    cfg = WorldConfig(42, firms=5, background_traders=5)
    kwargs = dict(maker_policy="inventory-v1", history_mode=history, range_codec="zstd-9")
    reports = {}
    opening = {}
    for policy in (DEFAULT_MAKER_QUOTE_ANCHOR, CANDIDATE):

        def decide(request, policy=policy):
            if request["round"] == 1:
                opening[policy] = request
            return cash_baseline(request)

        report = run_economic_trial(
            cfg, tmp_path / policy, decide, maker_quote_anchor_policy=policy, **kwargs
        )
        assert report["recovery_verified"] and report["status"] == "completed"
        assert report["maker_quote_anchor_policy"] == policy
        if history != "reference":
            assert report["traded_prehistory"]["maker_quote_anchor_policy"] == policy
            assert report["traded_prehistory"]["recovery_verified"]
        reports[policy] = report
    prior, candidate = reports[DEFAULT_MAKER_QUOTE_ANCHOR], reports[CANDIDATE]
    assert prior["public_projection_sha256"] == candidate["public_projection_sha256"]
    assert opening[DEFAULT_MAKER_QUOTE_ANCHOR]["world"] == opening[CANDIDATE]["world"]
    assert prior["independent_metrics"] == candidate["independent_metrics"]
    if history == "continuous-v1":
        assert prior["formal_tick_offset"] == candidate["formal_tick_offset"] == 120
        # Candidate must reach reference without claiming a synthetic print.
        d = opening[CANDIDATE]
        references = dict(d["world"]["reference_ticks"])
        for quote in d["observation"]["instruments"]:
            assert quote["last_trade_tick"] is None
            assert quote["cumulative_volume"] == 0
            assert quote["best_bid"] and quote["best_ask"]
            assert (
                abs(
                    (quote["best_bid"][0] + quote["best_ask"][0]) / 2
                    - references[quote["instrument_id"]]
                )
                < 2
            )

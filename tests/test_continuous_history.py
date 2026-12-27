"""Actual historical continuity: one market, committed daily bars, formal-only score."""
from __future__ import annotations

import json
from contextlib import closing
from dataclasses import asdict
from hashlib import sha256

import pytest

from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.scenarios.background_market import build_roster, execute_background_window
from marketworld.scenarios.continuous_history import (
    HISTORY_MODE,
    HISTORY_TICKS,
    audit_continuous_prefix,
    execute_continuous_history,
    verify_continuous_history,
)
from marketworld.scenarios.economic_trial import (
    ENTRANT,
    RUN_ID,
    _init_manifest,
    _replay,
    _specs,
    run_economic_trial,
)
from marketworld.scenarios.economic_world import PublicSentiment, WorldConfig, generate_world
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager
from marketworld.storage.v10_init import InitManifest, initialize_v10


@pytest.fixture(scope="module")
def continuous_real(tmp_path_factory):
    config = WorldConfig(3, firms=5, background_traders=10)
    root = tmp_path_factory.mktemp("continuous-real") / "world"
    seen = []

    def decide(request):
        number = request["round"]
        assert request["tick"] == HISTORY_TICKS + number
        assert request["observation"]["current_tick"] == HISTORY_TICKS + number
        assert request["formal_tick_offset"] == HISTORY_TICKS
        if number == 1:
            assert request["public_traded_history_basis"]["continuous_with_formal_exchange"]
            assert request["previous_receipts"] == []
            assert request["execution_updates"]["fills"] == []
            assert request["observation"]["account"]["cash_minor"] == 100_000_000
            assert all(p["quantity"] == p["reserved_quantity"] == 0
                       for p in request["observation"]["account"]["positions"])
            assert len(request["public_traded_history"]) == 600
            assert all(-120 <= bar["day"] < 0 for bar in request["public_traded_history"])
            assert len(request["public_reference_history"]) == 120
            seen.extend(request["public_traded_history"])
        actions = []
        if number in (1, 10, 30):
            for quote in request["observation"]["instruments"]:
                if quote["best_ask"] and not quote["trading_halted"]:
                    actions = [{
                        "kind": "submit", "order_id": f"buy-{number}",
                        "instrument_id": quote["instrument_id"], "side": "buy",
                        "price_ticks": quote["best_ask"][0], "quantity": 1,
                    }]
                    break
        return json.dumps({
            "protocol": request["protocol"], "round": number,
            "observed_revision": request["observation"]["market_revision"], "actions": actions,
        })

    report = run_economic_trial(
        config, root, decide, history_mode=HISTORY_MODE,
        maker_policy="inventory-v1", range_codec="zstd-9",
    )
    return config, root, report, seen


def test_continuous_real_one_database_and_formal_only_equity(continuous_real):
    config, root, report, delivered = continuous_real
    history = report["traded_prehistory"]
    assert report["history_mode"] == HISTORY_MODE and history["recovery_verified"]
    assert report["decision_windows"] == 180 and report["recovery_verified"]
    assert report["entrant_actions"] == report["entrant_accepted"] == 3
    assert history["actions"] > 0 and history["trade_count"] > 0
    assert 0 < history["bars_without_trades"] < 600
    assert not (root / "prehistory.sqlite3").exists()
    assert sorted(root.glob("*.sqlite3")) == [root / "market.sqlite3"]
    bars = json.loads((root / "public-traded-history.json").read_text())
    assert bars == delivered
    assert len(bars) == 600
    for bar in bars:
        if bar["trade_count"] == 0:
            assert bar["volume"] == 0
            assert all(bar[key] is None for key in (
                "open_ticks", "high_ticks", "low_ticks", "close_ticks",
            ))
        else:
            assert bar["volume"] > 0
            assert bar["low_ticks"] <= bar["open_ticks"] <= bar["high_ticks"]
            assert bar["low_ticks"] <= bar["close_ticks"] <= bar["high_ticks"]
    assert sum(bar["trade_count"] for bar in bars) == history["trade_count"]
    db = root / "market.sqlite3"
    before = sha256(db.read_bytes()).hexdigest()
    manifest = InitManifest.model_validate_json((root / "market-manifest.json").read_text())
    assert [item.initial_price_ticks for item in manifest.instruments] == [
        mark for _, mark in generate_world(config).history[0].reference_ticks
    ]
    with closing(_HybridReadStore(db)) as store:
        verify_continuous_history(store, manifest, ENTRANT, history)
        run = RunManager(store).get_run(RUN_ID)
        full = run.evaluate_participant(ENTRANT)
        assert full.observation_count == 302 and full.start_tick == 0
        metrics = report["independent_metrics"]
        assert metrics["observation_count"] == 182 and metrics["period_count"] == 181
        assert metrics["start_tick"] == 120 and metrics["end_tick"] == 301
        assert metrics["period_volatility"] != full.period_volatility
        assert metrics["initial_equity_minor"] == 100_000_000
        assert report["terminal_liquidation"]["initial_marked_equity_minor"] == 100_000_000
        observed = {"historic_background": 0, "formal_background": 0, "formal_entrant": 0}
        for record in store.iter_timeline(RUN_ID, include_trades=True):
            if record["event_type"] not in ("submit_order", "cancel_order"):
                continue
            if record["tick"] <= HISTORY_TICKS:
                assert record["participant_id"] != ENTRANT
                observed["historic_background"] += 1
            elif record["participant_id"] == ENTRANT:
                observed["formal_entrant"] += 1
            else:
                observed["formal_background"] += 1
        assert observed["historic_background"] == history["actions"]
        assert observed["formal_background"] == (
            report["background_submitted"] + report["background_cancelled"]
        )
        assert observed["formal_entrant"] == report["entrant_actions"]
        assert sum(observed.values()) == report["storage_profile"]["durable_submit_cancel_actions"]
    assert sha256(db.read_bytes()).hexdigest() == before


def test_continuous_replay_rejects_tampered_boundary_and_public_bars(continuous_real):
    config, root, report, _ = continuous_real
    db = root / "market.sqlite3"
    manifest = InitManifest.model_validate_json((root / "market-manifest.json").read_text())
    bad_history = dict(report["traded_prehistory"])
    bad_history["boundary_state_fingerprint"] = "0" * 64
    with closing(_HybridReadStore(db)) as store:
        with pytest.raises(ValueError, match="continuously|continuous history differs"):
            verify_continuous_history(store, manifest, ENTRANT, bad_history)

    bars_path = root / "public-traded-history.json"
    original = bars_path.read_bytes()
    bars = json.loads(original)
    bars[0]["volume"] += 1
    bars_path.write_text(json.dumps(bars))
    try:
        with pytest.raises(ValueError, match="retained public traded history differs"):
            _replay(db, generate_world(config), expected_actions=report,
                    history_mode=HISTORY_MODE, expected_history=report["traded_prehistory"])
    finally:
        bars_path.write_bytes(original)


def _initialize(tmp_path, *, background_traders=5):
    world = generate_world(WorldConfig(42, firms=5, background_traders=background_traders))
    manifest = _init_manifest(world, history_mode=HISTORY_MODE)
    db = tmp_path / "market.sqlite3"
    initialized = initialize_v10(db, manifest, engine="v14-lab", codec="zstd-9")
    return world, manifest, db, initialized["participant_tokens"]


def test_maker_only_null_bars_and_retained_orders_accounts_at_boundary(tmp_path):
    world, manifest, db, tokens = _initialize(tmp_path)
    roster = build_roster(
        _specs(world, HISTORY_MODE), world.config.background_traders, world.config.seed,
    )
    sentiment = PublicSentiment()
    industries = {firm.symbol: firm.industry for firm in world.firms}
    with open_hybrid_manager(db) as manager:
        principals = {t.participant_id: manager.authenticate(RUN_ID, tokens[t.participant_id])
                      for t in roster}
        bars, history = execute_continuous_history(
            manager, manifest, ENTRANT, world.history, roster, principals,
            maker_policy="inventory-v1", group_traders=16,
            sentiment=sentiment, industries=industries, enable_public_sentiment=True,
            check_budget=lambda: None,
        )
        assert len(bars) == 600 and history["trade_count"] == 0
        assert history["bars_without_trades"] == 600
        assert all(b["open_ticks"] is None and b["volume"] == 0 for b in bars)
        run = manager.get_run(RUN_ID)
        accounts = {t.participant_id: asdict(run.account(t.participant_id)) for t in roster}
        snapshots = {symbol: run.snapshot(symbol) for symbol in run.instrument_ids}
        reservations = {
            (t.participant_id, slot): run.own_order(
                t.participant_id, f"world:{t.participant_id}:120:{slot}",
            )
            for t in roster for slot in ("bid", "ask")
        }
        assert any(value is not None for value in reservations.values())
        verify_continuous_history(manager._store, manifest, ENTRANT, history)
        manager.advance_run(RUN_ID, 121)
        assert {t.participant_id: asdict(run.account(t.participant_id)) for t in roster} == accounts
        assert {symbol: run.snapshot(symbol) for symbol in run.instrument_ids} == snapshots
        assert all(run.own_order(pid, f"world:{pid}:120:{slot}") == order
                   for (pid, slot), order in reservations.items())
        first = world.trading[0]
        signal = dict(sentiment.update(first))
        result = execute_background_window(
            manager, RUN_ID, roster, principals, dict(first.reference_ticks),
            manifest.seed, 121, group_traders=16, maker_policy="inventory-v1",
            sentiments={symbol: signal[industry] for symbol, industry in industries.items()},
        )
        assert result.cancelled_accepted > 0


def test_history_audit_rejects_entrant_action_even_if_unfilled(tmp_path):
    _, manifest, db, tokens = _initialize(tmp_path)
    with open_hybrid_manager(db) as manager:
        principal = manager.authenticate(RUN_ID, tokens[ENTRANT])
        manager.advance_run(RUN_ID, 1)
        assert manager.submit_order(
            principal, "too-early", "too-early", manifest.instruments[0].instrument_id,
            Side.BUY, 1, 1,
        ).accepted
        with pytest.raises(ValueError, match="entrant prehistory action"):
            audit_continuous_prefix(manager._store, manifest, ENTRANT, replay=False)


def test_continuous_verified_count_fusion_preserves_exact_formal_result(
    continuous_real, monkeypatch,
):
    from marketworld.participants.service import _EXPERIMENTAL_REGISTRATION_PROJECTION, RunManager

    original = RunManager._checkpoint_journal_source
    observed: list[bool] = []

    def source(self, *args, **kwargs):
        observed.append(_EXPERIMENTAL_REGISTRATION_PROJECTION.get())
        yield from original(self, *args, **kwargs)

    monkeypatch.setattr(RunManager, "_checkpoint_journal_source", source)
    config, root, report, _ = continuous_real
    db = root / "market.sqlite3"
    before = sha256(db.read_bytes()).hexdigest()
    kwargs = {
        "history_mode": HISTORY_MODE,
        "expected_history": report["traded_prehistory"],
    }
    old = _replay(db, generate_world(config), 1, report, **kwargs)
    new = _replay(db, generate_world(config), 1, report, verified_count_fusion=True, **kwargs)
    assert old == new == (
        report["state_fingerprint"], report["independent_metrics"],
        report["evaluation_error"], report["terminal_liquidation"],
    )
    assert report["traded_prehistory"]["actions"] > 0
    assert report["entrant_actions"] == 3
    assert observed and not any(observed)
    assert sha256(db.read_bytes()).hexdigest() == before

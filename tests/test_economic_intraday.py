"""5s market tape cadence is separate from the original six-window benchmark."""
from __future__ import annotations

import json
import sys
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest

from marketworld.control.economics import EconomicSettings
from marketworld.market.market import MarketSnapshot
from marketworld.scenarios import economic_trial
from marketworld.scenarios.economic_trial import TrialBudget, run_economic_trial
from marketworld.scenarios.economic_world import PublicSentiment, WorldConfig, generate_world
from marketworld.scenarios.pacing import NANOSECONDS, TrialTiming, WindowPacer
from marketworld.scenarios.process_decider import ProcessDecider
from marketworld.scenarios.public_catalog import PublicCompany, PublicInformationCatalog


def test_intraday_preserves_daily_truth_release_boundaries_and_sentiment():
    for scenario in ("speculation", "supply_crisis", "information_noise", "transition"):
        base = generate_world(WorldConfig(15, scenario, firms=5, background_traders=5))
        fine = generate_world(replace(base.config, windows_per_day=24))
        assert base.truth == fine.truth and base.history == fine.history
        assert len(fine.trading) == 720 and len(base.trading) == 180
        coarse_signal, fine_signal = PublicSentiment(6), PublicSentiment(24)
        for row in base.history:
            assert coarse_signal.update(row) == fine_signal.update(row)
        for i, row in enumerate(fine.trading):
            signals = fine_signal.update(row)
            if i % 4 == 0:
                expected = base.trading[i // 4]
                assert replace(row, window=row.window // 4) == expected
                assert signals == coarse_signal.update(expected)
            else:
                assert not row.news and not row.disclosures
    timing = TrialTiming("paced-intraday")
    assert timing.period_seconds == 5 and timing.decision_stride == 4
    assert timing.nominal_formal_seconds(720) == 3600
    settings = EconomicSettings(seed=1, timing_mode="paced-intraday")
    assert settings.world_config().windows_per_day == 24
    with pytest.raises(ValueError):
        EconomicSettings(seed=1, timing_mode="paced-intraday", profile="extreme")
    with pytest.raises(ValueError):
        EconomicSettings(seed=1, timing_mode="paced-intraday", public_information_http=False)


def test_catalog_requires_actual_quotes_and_never_exposes_future(tmp_path: Path):
    world = generate_world(WorldConfig(1, firms=5, background_traders=5, windows_per_day=24))
    catalog = PublicInformationCatalog([
        PublicCompany(f.symbol, f.industry, f.shares) for f in world.firms
    ], windows_per_day=24)
    for view in world.history:
        history_head = catalog.release(view)
    quotes = tuple(MarketSnapshot(
        instrument_id=f.symbol, name=f.symbol, revision=1,
        best_bid=(99, 3), best_ask=(101, 5), last_price_ticks=100,
        open_price_ticks=100, high_price_ticks=100, low_price_ticks=100,
        cumulative_volume=0, cumulative_turnover_minor=0, last_trade_tick=None,
    ) for f in world.firms)
    with pytest.raises(ValueError, match="cohort"):
        catalog.release(world.trading[0])
    assert catalog.query(kind="market-quote")["records"] == []
    head = catalog.release(world.trading[0], market_quotes=quotes, market_tick=1)
    assert catalog.query(through=history_head, kind="market-quote")["records"] == []
    result = catalog.query(through=head, kind="market-quote")
    assert len(result["records"]) == 5
    assert result["records"][0]["data"]["best_bid"] == [99, 3]
    with pytest.raises(ValueError):
        catalog.release(world.trading[2], market_quotes=quotes, market_tick=3)
    assert catalog.query(kind="market-quote")["through"] == head


def test_full_intraday_matching_and_external_quote_http_on_simulated_clock(
    tmp_path: Path, monkeypatch,
):
    """Real 720-window matching and HTTP access; clock is injected, not wall certification."""
    clock = [100 * NANOSECONDS]

    def sleeper(seconds):
        clock[0] += round(seconds * NANOSECONDS)

    def pacer_factory(period, windows):
        return WindowPacer(period, windows, clock_ns=lambda: clock[0], sleeper=sleeper)

    monkeypatch.setattr(economic_trial, "WindowPacer", pacer_factory)
    entrant = Path(__file__).resolve().parents[1] / "examples/entrants/economic_intraday_probe.py"
    root = tmp_path / "run"
    cfg = WorldConfig(3, "information_noise", firms=5, background_traders=10, windows_per_day=24)
    with ProcessDecider([sys.executable, "-I", "-S", str(entrant)], tmp_path, 30) as agent:
        report = run_economic_trial(
            cfg, root, agent, timing=TrialTiming("paced-intraday"),
            budget=TrialBudget(wall_seconds=4500), public_information_http=True,
            public_statements_http=True, history_mode="continuous-v1",
            maker_policy="inventory-v1", liquidity_profile="notional-v1",
            range_codec="zstd-9", operator_progress=True,
        )
    assert report["recovery_verified"]
    assert report["decision_windows"] == 180 and report["market_windows"] == 720
    from marketworld.control.economic_progress import PROGRESS_NAME, EconomicProgressSnapshot

    progress = EconomicProgressSnapshot.model_validate_json((root / PROGRESS_NAME).read_bytes())
    assert progress.phase == "report_written"
    assert progress.history_completed == progress.history_planned == 120
    assert progress.market_completed == progress.market_planned == 720
    assert progress.decisions_completed == progress.decisions_planned == 180
    assert report["background_submitted"] > 0
    assert report["entrant_actions"] > 0 and report["entrant_fills_on_actions"] > 0
    tape = (root / "public-market-tape.jsonl").read_bytes()
    assert sha256(tape).hexdigest() == report["market_quote_tape_sha256"]
    rows = [json.loads(line) for line in tape.splitlines()]
    assert len(rows) == 720 and [r["logical_tick"] for r in rows] == list(range(121, 841))
    assert all(len(r["quotes"]) == 5 for r in rows)
    assert report["public_information_http"]["published_windows"] == 840
    assert report["timing"]["schedule"]["completed_windows"] == 720
    assert report["timing"]["schedule"]["observed_formal_seconds"] == 3600
    print(json.dumps({"windows":len(rows), "decisions":report["decision_windows"],
        "durable_actions":report["background_submitted"]+report["background_cancelled"],
        "entrant_fills":report["entrant_fills_on_actions"],
        "database_bytes":report["database_bytes"], "wall_seconds":report["wall_seconds"],
        "tape_bytes":len(tape), "recovery_verified":report["recovery_verified"]}))

    # Even an attacker rewriting the tape and its declared digest cannot forge the
    # replayed actual exchange boundary.
    rows[400]["quotes"][0]["cumulative_volume"] += 1
    tampered = b"".join(json.dumps(
        row, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode() + b"\n" for row in rows)
    (root / "public-market-tape.jsonl").write_bytes(tampered)
    with pytest.raises(ValueError, match="quote differs"):
        economic_trial._replay(
            root / "market.sqlite3", generate_world(cfg), expected_actions=report,
            liquidity_profile="notional-v1", history_mode="continuous-v1",
            expected_history=report["traded_prehistory"],
            expected_market_tape_sha256=sha256(tampered).hexdigest(),
        )

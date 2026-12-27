"""Bounded read contracts over actual public series representations."""
from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path

import pytest
from test_control_intraday_market import _encode, _row

from marketworld.control.economic_series import economic_series
from marketworld.control.economics import EconomicSettings, register_economic
from marketworld.control.registry import InvalidRequest, RunRegistry


def _register(registry: RunRegistry, mode: str = "paced-intraday",
              history: str = "continuous-v1") -> tuple[str, Path]:
    settings = EconomicSettings.model_validate({
        "seed": 42, "profile": "phase4", "history_mode": history, "timing_mode": mode,
    })
    record = register_economic(registry, request_id="series", settings=settings, label="series")
    return record.run_id, Path(record.workspace) / "world"


def _bars() -> list[dict]:
    return [{
        "day": day, "symbol": f"F{i+1:02}",
        "open_ticks": None, "high_ticks": None, "low_ticks": None, "close_ticks": None,
        "volume": 0, "trade_count": 0,
    } for day in range(-120, 0) for i in range(12)]


def _report(world: Path, **extra: object) -> None:
    (world / "report.json").write_text(json.dumps({
        "status": "completed", "recovery_verified": True, "history_mode": "continuous-v1",
        **extra,
    }), encoding="utf-8")


def test_quote_page_prefix_gap_partial_and_private_fields(tmp_path: Path):
    with RunRegistry(tmp_path / "registry") as registry:
        run, world = _register(registry)
        read = lambda **kw: economic_series(registry, run, "F01", "intraday-quotes", **kw)  # noqa: E731
        assert read().status == "not-ready"
        registry.transition(run, "start")
        world.mkdir()
        tape = world / "public-market-tape.jsonl"
        assert read().status == "not-ready"
        prefix = b"".join(_encode(_row(i)) for i in range(1, 4))
        tape.write_bytes(prefix + _encode(_row(4))[:20])
        result = read(limit=2)
        assert (result.available_points, result.next_cursor, result.has_more) == (3, 2, True)
        assert [r.market_window for r in result.quotes] == [1, 2]
        assert read(after=2).quotes[0].market_window == 3
        assert read(after=3).quotes == []
        assert result.verification == "unverified"
        for bad in (
            _encode(_row(1)) + _encode(_row(3)),
            _encode(_row(1)) * 2,
            prefix + b"x" * (256 * 1024 + 1),
        ):
            tape.write_bytes(bad)
            with pytest.raises(InvalidRequest):
                read()
        row = _row(2)
        row["quotes"][0]["participant_token"] = "private-marker"
        tape.write_bytes(_encode(_row(1)) + _encode(row))
        with pytest.raises(InvalidRequest, match="public economic series unavailable or invalid"):
            read()
        tape.write_bytes(prefix)
        registry.transition(run, "fail")
        assert read().run_state == "failed"


def test_completed_quote_must_match_entire_contiguous_tape(tmp_path: Path):
    with RunRegistry(tmp_path / "registry") as registry:
        run, world = _register(registry)
        registry.transition(run, "start")
        world.mkdir()
        tape = world / "public-market-tape.jsonl"
        prefix = b"".join(_encode(_row(i)) for i in range(1, 721))
        tape.write_bytes(prefix)
        registry.transition(run, "complete")
        _report(world, market_windows=720, decision_windows=180,
                market_quote_tape_sha256=sha256(prefix).hexdigest())
        read = lambda **kw: economic_series(registry, run, "F01", "intraday-quotes", **kw)  # noqa: E731
        result = read(after=719)
        assert result.available_points == 720 and len(result.quotes) == 1
        assert result.verification == "report-digest-matched"
        tape.write_bytes(prefix.replace(b'"last_price_ticks":100', b'"last_price_ticks":101', 1))
        with pytest.raises(InvalidRequest):
            read()
        # Even a forged digest won't admit missing middle history.
        missing = prefix.replace(_encode(_row(3)), b"", 1)
        tape.write_bytes(missing)
        _report(world, market_windows=720, decision_windows=180,
                market_quote_tape_sha256=sha256(missing).hexdigest())
        with pytest.raises(InvalidRequest):
            read()


def test_history_null_bars_paging_and_digest(tmp_path: Path):
    with RunRegistry(tmp_path / "registry") as registry:
        run, world = _register(registry)
        registry.transition(run, "start")
        world.mkdir()
        path = world / "public-traded-history.json"
        path.write_text("[", encoding="utf-8")
        read = lambda **kw: economic_series(registry, run, "F01", "prehistory-traded", **kw)  # noqa: E731
        assert read().status == "not-ready"
        rows = _bars()
        rows[0].update(open_ticks=100, high_ticks=101, low_ticks=99, close_ticks=101,
                       volume=7, trade_count=2)
        path.write_text(json.dumps(rows), encoding="utf-8")
        result = read(limit=2)
        assert [bar.day for bar in result.bars] == [-120, -119]
        assert result.bars[1].open_ticks is None and result.bars[1].volume == 0
        assert result.has_more and result.next_cursor == 2
        assert read(after=119).bars[0].day == -1
        registry.transition(run, "complete")
        digest = sha256(json.dumps(
            rows, sort_keys=True, separators=(",", ":"),
        ).encode()).hexdigest()
        _report(world, traded_prehistory={
            "mode": "continuous-v1", "history_days": 120, "public_bars_sha256": digest,
            "bars_without_trades": 1439, "trade_count": 2,
            "continuous_with_formal_exchange": True, "recovery_verified": True,
            "missing_bars_are_null": True, "sessions_per_day": 1, "volume_unit": "shares",
        })
        assert read().verification == "report-digest-matched"
        rows[0]["volume"] = 8
        path.write_text(json.dumps(rows), encoding="utf-8")
        with pytest.raises(InvalidRequest):
            read()
        rows[0]["volume"] = 7
        rows[1]["open_ticks"] = 100
        path.write_text(json.dumps(rows), encoding="utf-8")
        with pytest.raises(InvalidRequest):
            read()


def test_bounds_unsupported_and_link(tmp_path: Path):
    with RunRegistry(tmp_path / "registry") as registry:
        run, world = _register(registry, mode="fast-forward", history="reference")
        assert economic_series(registry, run, "F01", "prehistory-traded").status == "unsupported"
        assert economic_series(registry, run, "F01", "intraday-quotes").status == "unsupported"
        with pytest.raises(InvalidRequest):
            economic_series(registry, run, "F99", "prehistory-traded")
        with pytest.raises(InvalidRequest):
            economic_series(registry, run, "F01", "prehistory-traded", after=121)
        with pytest.raises(InvalidRequest):
            economic_series(registry, run, "F01", "prehistory-traded", limit=129)
    with RunRegistry(tmp_path / "registry2") as registry:
        run, world = _register(registry)
        registry.transition(run, "start")
        world.mkdir()
        elsewhere = tmp_path / "series.json"
        elsewhere.write_text(json.dumps(_bars()), encoding="utf-8")
        try:
            (world / "public-traded-history.json").symlink_to(elsewhere)
        except OSError:
            pytest.skip("symbolic link not available")
        with pytest.raises(InvalidRequest):
            economic_series(registry, run, "F01", "prehistory-traded")



def test_reset_traded_history_and_oversized_read(tmp_path: Path):
    with RunRegistry(tmp_path / "registry") as registry:
        run, world = _register(registry, mode="fast-forward", history="traded-v1")
        registry.transition(run, "start")
        world.mkdir()
        path = world / "public-traded-history.json"
        rows = _bars()
        path.write_text(json.dumps(rows), encoding="utf-8")
        read = lambda: economic_series(registry, run, "F01", "prehistory-traded")  # noqa: E731
        assert read().history_mode == "traded-v1"
        assert read().verification == "unverified"
        registry.transition(run, "complete")
        with pytest.raises(InvalidRequest):
            read()
        digest = sha256(json.dumps(
            rows, sort_keys=True, separators=(",", ":"),
        ).encode()).hexdigest()
        _report(world, history_mode="traded-v1", traded_prehistory={
            "mode": "traded-v1", "history_days": 120, "public_bars_sha256": digest,
            "bars_without_trades": 1440, "trade_count": 0,
            "continuous_with_formal_exchange": False, "recovery_verified": True,
            "missing_bars_are_null": True, "sessions_per_day": 1, "volume_unit": "shares",
        })
        assert read().verification == "report-digest-matched"
        with path.open("wb") as stream:
            stream.truncate(8 * 1024 * 1024 + 1)
        with pytest.raises(InvalidRequest):
            read()

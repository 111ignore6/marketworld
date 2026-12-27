"""Keep large-group diagnostic explicit; forbidden checkpoint deferral fails closed."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import (
    EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
    CheckpointSizeBudgetError,
)
from marketworld.scenarios.economic_trial import cash_baseline, main, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig


@pytest.mark.parametrize("args", [
    ["--background-group-traders", "256"],
    ["--background-group-traders", "64", "--experimental-background-group-traders", "256"],
])
def test_ordinary_cli_group_range_unchanged(tmp_path: Path, args: list[str]) -> None:
    output = tmp_path / "forbidden"
    with pytest.raises(SystemExit) as exc:
        main(["--output", str(output), *args])
    assert exc.value.code == 2
    assert not output.exists()


def test_large_group_diagnostic_does_not_change_history_admission(tmp_path: Path) -> None:
    config = WorldConfig(42, firms=12, background_traders=50)
    with pytest.raises(ValueError, match="transaction group size"):
        run_economic_trial(config, tmp_path / "no-flag", cash_baseline,
                           background_group_traders=256)
    with pytest.raises(ValueError, match="reference history"):
        run_economic_trial(config, tmp_path / "history", cash_baseline,
                           background_group_traders=256, experimental_large_background_groups=True,
                           history_mode="continuous-v1")
    assert list(tmp_path.iterdir()) == []


def test_experimental_automatic_checkpoint_omission_fails_trial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(RunManager, "_maybe_checkpoint_after_advance", lambda *_: None)
    output = tmp_path / "omitted"
    with pytest.raises(CheckpointSizeBudgetError, match="cadence differed"):
        run_economic_trial(
            WorldConfig(42, firms=12, background_traders=50), output, cash_baseline,
            background_group_traders=256, experimental_large_background_groups=True,
            checkpoint_layout=EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
            maker_policy="inventory-v1", maker_depth_multiplier=4,
        )
    assert not (output / "report.json").exists()
    failure = json.loads((output / "failure.json").read_text(encoding="utf-8"))
    assert 0 < failure["completed_windows"] < 180
    assert failure["experimental_checkpoint_cadence"] == {
        "scope": "formal_advances_and_terminal", "due_automatic": 1,
        "committed_automatic": 0, "terminal_written": False,
    }


@pytest.mark.parametrize("world_model", ["economic-world-v1", "economic-network-accounting-v2"])
@pytest.mark.parametrize("timing_mode", [
    "fast-forward", "paced-standard", "paced-accelerated", "paced-intraday", "budgeted",
])
@pytest.mark.parametrize("option", ["equity", "groups", "both"])
def test_explicit_experiment_model_timing_admission(
    tmp_path, monkeypatch, world_model, timing_mode, option,
):
    from marketworld.scenarios import economic_trial as trial
    from marketworld.scenarios.pacing import TrialTiming

    timing = TrialTiming(timing_mode, 10 if timing_mode == "budgeted" else None)
    cfg = WorldConfig(
        42, firms=5, background_traders=5, windows_per_day=timing.market_windows_per_day,
    )
    kwargs = {
        "world_model": world_model, "timing": timing, "public_information_http": True,
    }
    if option in ("equity", "both"):
        kwargs["checkpoint_layout"] = EQUITY_HISTORY_CHECKPOINT_COMPRESSION
    if option in ("groups", "both"):
        kwargs.update(background_group_traders=256, experimental_large_background_groups=True)
    if world_model == trial.DEFAULT_WORLD_MODEL and timing_mode == "fast-forward":
        # Reach the first actual world generation (thus passed all admission).
        def stop(_):
            raise RuntimeError("admitted experimental fixture")
        monkeypatch.setattr(trial, "generate_world", stop)
        with pytest.raises(RuntimeError, match="admitted experimental fixture"):
            run_economic_trial(cfg, tmp_path / "world", cash_baseline, **kwargs)
        assert (tmp_path / "world" / "failure.json").exists()
    else:
        with pytest.raises(ValueError, match="v1 fast-forward"):
            run_economic_trial(cfg, tmp_path / "world", cash_baseline, **kwargs)
        assert not (tmp_path / "world").exists()


@pytest.mark.parametrize("history_mode", ["traded-v1", "continuous-v1"])
def test_equity_experiment_other_history_modes_rejected(tmp_path, history_mode):
    with pytest.raises(ValueError, match="requires reference history"):
        run_economic_trial(
            WorldConfig(42, firms=5, background_traders=5), tmp_path / "world", cash_baseline,
            history_mode=history_mode, checkpoint_layout=EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
        )
    assert not (tmp_path / "world").exists()


@pytest.mark.integration
def test_real_combined_opt_in_semantic_parity_and_layout_admission(tmp_path):
    from hashlib import sha256

    from marketworld.scenarios.economic_trial import _replay
    from marketworld.scenarios.economic_world import generate_world
    from marketworld.scenarios.process_decider import ProcessDecider

    config = WorldConfig(42, firms=5, background_traders=5)
    script = Path(__file__).resolve().parents[1] / "examples/entrants/economic_baseline.py"
    import sys
    results = {}
    for name, options in (
        ("default", {}),
        ("combined", {
            "checkpoint_layout": EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
            "background_group_traders": 256, "experimental_large_background_groups": True,
        }),
    ):
        agent = tmp_path / f"agent-{name}"
        agent.mkdir()
        from marketworld.scenarios.batch import _agent_environment
        with ProcessDecider(
            [sys.executable, "-I", "-S", str(script), "--strategy", "equal-weight",
             "--policy-seed", "789"], agent, 10, env=_agent_environment(agent, {}),
        ) as decide:
            results[name] = run_economic_trial(
                config, tmp_path / name, decide, maker_policy="inventory-v1", range_codec="zstd-9",
                **options,
            )
        assert results[name]["recovery_verified"]
        assert results[name]["entrant_accepted"] > 0
    base, candidate = results["default"], results["combined"]
    assert "checkpoint_layout" not in base and "experimental_large_background_groups" not in base
    assert candidate["checkpoint_layout"] == EQUITY_HISTORY_CHECKPOINT_COMPRESSION
    cadence = candidate["experimental_checkpoint_cadence"]
    assert cadence["terminal_written"]
    assert cadence["due_automatic"] == cadence["committed_automatic"]
    for field in (
        "state_fingerprint", "independent_metrics", "terminal_liquidation",
        "background_submitted", "background_cancelled", "background_fills_on_actions",
        "entrant_actions", "entrant_accepted", "entrant_fills_on_actions",
        "public_projection_sha256",
    ):
        assert base[field] == candidate[field], field
    db = tmp_path / "combined" / "market.sqlite3"
    before = sha256(db.read_bytes()).hexdigest()
    world = generate_world(config)
    with pytest.raises(ValueError, match="checkpoint layout differs"):
        _replay(db, world, expected_actions=candidate)
    assert sha256(db.read_bytes()).hexdigest() == before


@pytest.mark.parametrize("args", [
    ["--experimental-equity-checkpoints", "--world-model", "economic-network-accounting-v2"],
    ["--experimental-background-group-traders", "256", "--timing-mode", "paced-standard"],
    ["--experimental-equity-checkpoints", "--history-mode", "continuous-v1"],
])
def test_cli_rejects_experiment_before_entrant_handoff(tmp_path, args):
    output, session = tmp_path / "world", tmp_path / "handoff" / "session.json"
    with pytest.raises(SystemExit) as exc:
        main(["--output", str(output), "--http-entrant-session", str(session), *args])
    assert exc.value.code == 2
    assert not output.exists() and not session.parent.exists()

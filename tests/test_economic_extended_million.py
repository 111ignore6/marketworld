"""Predeclared horizon and gate tests; not performance evidence."""
from __future__ import annotations

import importlib.util
from dataclasses import asdict
from pathlib import Path

import pytest

from marketworld.runs.experiment import MAX_EQUITY_SAMPLES
from marketworld.scenarios.economic_trial import _init_manifest
from marketworld.scenarios.economic_world import WorldConfig, generate_world

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "economic_extended_million_acceptance.py"
spec = importlib.util.spec_from_file_location("economic_extended_million_acceptance", SCRIPT)
assert spec is not None and spec.loader is not None
extended = importlib.util.module_from_spec(spec)
spec.loader.exec_module(extended)


def test_extended_world_preserves_original_admission_and_exact_360_window_prefix() -> None:
    original = WorldConfig(42, "supply_crisis", firms=100, background_traders=1000,
                           trading_days=60, real_seconds=7200)
    config = extended.experiment_config()
    with pytest.raises(ValueError, match="30 or 60"):
        WorldConfig(**asdict(config))
    world = generate_world(config)
    previous = generate_world(original)
    assert len(world.history) == 120
    assert len(world.trading) == 600
    assert len(world.truth) == 220
    assert world.history == previous.history
    assert world.trading[:360] == previous.trading
    assert world.truth[:180] == previous.truth
    assert world.firms == previous.firms
    assert world.private_events == previous.private_events
    assert (world.trading[-1].day, world.trading[-1].window) == (99, 5)
    manifest = _init_manifest(world, 4, "legacy", "reference")
    assert manifest.duration_ticks == 601
    assert len(manifest.participants) == 1001
    assert ((manifest.duration_ticks + 1) * len(manifest.participants)
            == 602_602 <= MAX_EQUITY_SAMPLES)


@pytest.mark.parametrize("override", [
    {"seed": 43}, {"firms": 99}, {"background_traders": 500}, {"trading_days": 90},
    {"real_seconds": 7200}, {"trading_days": 100.0}, {"history_days": 180}, {"fee_bps": 6},
])
def test_only_predeclared_extension_admitted(override: dict) -> None:
    values = asdict(extended.experiment_config())
    with pytest.raises(ValueError):
        extended.ExtendedMillionWorldConfig(**{**values, **override})


def fake_completed_report(action_count: int) -> dict:
    """Gate unit fixture only, never a measured run."""
    return {
        "status": "completed", "decision_windows": 600, "companies": 100,
        "background_traders": 1000, "trade_days": 100, "recovery_verified": True,
        "evaluation_error": None, "independent_metrics": {
            "observation_count": 602, "start_tick": 0, "end_tick": 601,
        },
        "checkpoint_skipped": False,
        "experimental_checkpoint_cadence": {
            "terminal_written": True, "due_automatic": 599, "committed_automatic": 599,
        },
        "checkpoint_layout": "lab-equity-history-v1",
        "experimental_large_background_groups": True, "background_group_traders": 256,
        "experimental_verified_count_fusion": True,
        "experimental_durability": {"synchronous": "FULL", "journal_mode": "delete"},
        "history_mode": "reference", "liquidity_profile": "legacy",
        "maker_policy": "inventory-v1", "maker_depth_multiplier": 4, "range_codec": "zstd-9",
        "scenario": "supply_crisis", "background_uses_public_sentiment": True,
        "formal_tick_offset": 0, "instrument_windows": 60_000,
        "observed_resource_budget": {"wall_seconds": 900, "rss_bytes": 1024**3,
                                     "workspace_bytes": 1024**3},
        "wall_seconds": 900,
        "storage_profile": {
            "durable_submit_cancel_actions": action_count,
            "sampled_peak_rss_bytes": 1024**3, "sampled_peak_workspace_bytes": 1024**3,
        },
        "timing": {"transport": "process", "mode": "fast-forward"},
        "entrant_actions": 600, "entrant_fills_on_actions": 600,
        "background_submitted": action_count - 600, "background_cancelled": 0,
        "terminal_compaction": {"fully_reclaimed": True},
    }


def test_exact_million_gate_and_actual_resource_caps() -> None:
    cfg = extended.experiment_config()
    for count, expected in ((999_999, False), (1_000_000, True)):
        report = fake_completed_report(count)
        checks = extended.acceptance_checks(report, cfg, local_smoke=False)
        assert checks["million_actions"] is expected
        assert all(checks.values()) is expected
    report = fake_completed_report(1_000_000)
    report["wall_seconds"] = 900.001
    assert not extended.acceptance_checks(report, cfg, local_smoke=False)["fixed_limits"]
    report = fake_completed_report(1_000_000)
    report["storage_profile"]["sampled_peak_workspace_bytes"] += 1
    assert not extended.acceptance_checks(report, cfg, local_smoke=False)["fixed_limits"]
    report = fake_completed_report(1_000_000)
    report["background_submitted"] -= 1
    assert not extended.acceptance_checks(report, cfg, local_smoke=False)["counts"]
    report = fake_completed_report(1_000_000)
    report["checkpoint_skipped"] = True
    assert not extended.acceptance_checks(report, cfg, local_smoke=False)["no_checkpoint_skip"]
    report = fake_completed_report(1_000_000)
    report["recovery_verified"] = False
    assert not extended.acceptance_checks(report, cfg, local_smoke=False)["recovery"]
    report = fake_completed_report(1_000_000)
    report["decision_windows"] = 599
    assert not extended.acceptance_checks(report, cfg, local_smoke=False)["complete"]


def test_partial_window_log_only_consecutive_complete_lines(tmp_path: Path) -> None:
    path = tmp_path / "public-window-evidence.jsonl"
    path.write_bytes(b'{"round":1}\n{"round":2}\n{"round":3')
    assert extended.partial_logged_windows(path)["consecutive_logged_completed_windows"] == 2


def test_fusion_required_for_candidate_admission() -> None:
    report = fake_completed_report(1_000_000)
    del report["experimental_verified_count_fusion"]
    assert not extended.acceptance_checks(
        report, extended.experiment_config(), local_smoke=False,
    )["configuration"]


def test_phase_progress_preserved_on_independent_replay_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import json

    from marketworld.runs.checkpoint import EQUITY_HISTORY_CHECKPOINT_COMPRESSION
    from marketworld.scenarios import economic_trial

    root = tmp_path / "trial"

    def fail_replay(*args: object, **kwargs: object) -> None:
        raise RuntimeError("injected independent replay failure")

    monkeypatch.setattr(economic_trial, "_replay", fail_replay)
    with pytest.raises(RuntimeError, match="injected independent replay failure"):
        economic_trial.run_economic_trial(
            WorldConfig(42, firms=5, background_traders=5), root,
            economic_trial.cash_baseline, checkpoint_layout=EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
            experimental_large_background_groups=True, background_group_traders=256,
            experimental_verified_count_fusion=True, experimental_phase_progress=True,
        )
    progress = json.loads((root / "phase-progress.json").read_text())
    milestones = progress["milestones"]
    assert milestones[-1]["phase"] == "independent_replay_started"
    matching = next(row for row in milestones if row["phase"] == "matching_committed")
    assert matching["completed_windows"] == 180
    assert matching["committed_hot_submit_cancel_actions"] > 0
    assert matching["committed_hot_submit_cancel_actions"] == (
        matching["execution_receipt_submit_cancel_actions"]
    )
    sealed = next(row for row in milestones if row["phase"] == "seal_verified")
    assert sealed["sealed_through"] == matching["committed_head_sequence"]
    assert not (root / "phase-progress.tmp").exists()
    assert not (root / "report.json").exists()
    assert json.loads((root / "failure.json").read_text())["status"] == "failed"


@pytest.mark.parametrize("flags", [
    {"experimental_verified_count_fusion": True},
    {"experimental_phase_progress": True},
    {"experimental_verified_count_fusion": True, "experimental_phase_progress": True},
])
@pytest.mark.parametrize("scope", ["ordinary", "network", "intraday", "continuous", "budgeted"])
def test_fusion_and_private_phase_flags_require_reference_v1_fast_forward_equity_lab(
    tmp_path, flags, scope,
):
    from marketworld.runs.checkpoint import EQUITY_HISTORY_CHECKPOINT_COMPRESSION
    from marketworld.scenarios.economic_trial import cash_baseline, run_economic_trial
    from marketworld.scenarios.pacing import TrialTiming

    config = WorldConfig(42, firms=5, background_traders=5)
    options = dict(flags)
    if scope != "ordinary":
        options["checkpoint_layout"] = EQUITY_HISTORY_CHECKPOINT_COMPRESSION
    if scope == "network":
        options["world_model"] = "economic-network-accounting-v2"
    elif scope == "intraday":
        config = WorldConfig(42, firms=5, background_traders=5, windows_per_day=24)
        options.update(timing=TrialTiming("paced-intraday"), public_information_http=True)
    elif scope == "continuous":
        options["history_mode"] = "continuous-v1"
    elif scope == "budgeted":
        options["timing"] = TrialTiming("budgeted", 10)
    with pytest.raises(ValueError, match="reference|fast-forward"):
        run_economic_trial(config, tmp_path / "forbidden", cash_baseline, **options)
    assert not (tmp_path / "forbidden").exists()


@pytest.mark.parametrize("args", [
    ["--experimental-verified-count-fusion"],
    ["--experimental-phase-progress"],
    ["--experimental-equity-checkpoints", "--experimental-verified-count-fusion",
     "--world-model", "economic-network-accounting-v2"],
    ["--experimental-equity-checkpoints", "--experimental-phase-progress",
     "--history-mode", "continuous-v1"],
])
def test_cli_fusion_scope_rejected_before_entrant_handoff(tmp_path, args):
    from marketworld.scenarios.economic_trial import main

    output, handoff = tmp_path / "world", tmp_path / "handoff" / "session.json"
    with pytest.raises(SystemExit) as exc:
        main(["--output", str(output), "--http-entrant-session", str(handoff), *args])
    assert exc.value.code == 2
    assert not output.exists() and not handoff.parent.exists()


def test_phase_progress_public_projection_excludes_operator_text(tmp_path):
    import json

    path = tmp_path / "phase-progress.json"
    sensitive = "operator private path or token"
    data = {
        "schema": "economic-phase-progress-v1",
        "scope": "execution diagnostics only; not a completed independent trial report",
        "milestones": [{
            "phase": "matching_committed", "elapsed_seconds": 100.5,
            "completed_windows": 180, "checkpoint_terminal_written": True,
            "committed_hot_submit_cancel_actions": 123456, "path": sensitive,
            "count_scope": sensitive,
        }],
        "private": sensitive,
    }
    path.write_text(json.dumps(data), encoding="utf-8")
    result = extended.public_phase_progress(path)
    assert sensitive not in json.dumps(result)
    assert result["milestones"][0]["committed_hot_submit_cancel_actions"] == 123456
    assert result["milestones"][0]["checkpoint_terminal_written"] is True
    data["milestones"][0]["completed_windows"] = sensitive
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="invalid phase counter"):
        extended.public_phase_progress(path)

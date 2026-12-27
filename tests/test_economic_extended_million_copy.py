"""Predeclared horizon and gate tests; not performance evidence."""
from __future__ import annotations

import importlib.util
from dataclasses import asdict
from pathlib import Path

import pytest

from marketworld.runs.experiment import MAX_EQUITY_SAMPLES
from marketworld.scenarios.economic_trial import _init_manifest
from marketworld.scenarios.economic_world import WorldConfig, generate_world

SCRIPT = (
    Path(__file__).resolve().parents[1] / "tools" / "economic_extended_million_copy_acceptance.py"
)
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
    {"windows_per_day": 24}, {"windows_per_day": 6.0},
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
        "experimental_terminal_copy_seal": True,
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
            "retained_database_bytes": 60_000_000, "sqlite_freelist_pages": 0,
        },
        "timing": {"transport": "process", "mode": "fast-forward"},
        "entrant_actions": 600, "entrant_fills_on_actions": 600,
        "background_submitted": action_count - 600, "background_cancelled": 0,
        "state_fingerprint": "fixture-state",
        "database_bytes": 60_000_000,
        "retained_authoritative_database_bytes": 400_000_000,
        "retained_candidate_database_bytes": 60_000_000,
        "retained_total_workspace_before_report_bytes": 500_000_000,
        "background_fills_on_actions": 100_000,
        "terminal_compaction": None,
        "terminal_copy_seal": {
            "verified": True, "candidate_only": True, "candidate_compact": True,
            "source_retained": True, "source_unchanged": True,
            "exact_metadata_match": True, "exact_existing_blocks_match": True,
            "durability": {"journal_mode": "delete", "synchronous": "FULL"},
            "state_fingerprint": "fixture-state", "authoritative_source": "market.sqlite3",
            "candidate_database": "market-sealed-candidate.sqlite3",
            "source_hot_submit_cancel_actions": action_count,
            "verified_locator_identities": action_count, "verified_sealed_fill_count": 100_600,
            "source_database_bytes": 400_000_000, "candidate_database_bytes": 60_000_000,
        },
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


@pytest.mark.parametrize("key,value", [
    ("source_unchanged", False), ("source_retained", False),
    ("verified_locator_identities", 999_999), ("candidate_compact", False),
    ("verified_sealed_fill_count", 100_599), ("source_database_bytes", 1),
    ("candidate_database_bytes", 1),
])
def test_copy_gate_refuses_unverified_or_inconsistent_retained_files(
    key: str, value: object,
) -> None:
    report = fake_completed_report(1_000_000)
    report["terminal_copy_seal"][key] = value
    assert not extended.acceptance_checks(
        report, extended.experiment_config(), local_smoke=False,
    )["terminal_compact_copy"]


def test_copy_gate_requires_total_retained_and_distinct_compaction_semantics() -> None:
    report = fake_completed_report(1_000_000)
    report["retained_total_workspace_before_report_bytes"] = 60_000_000
    assert not extended.acceptance_checks(
        report, extended.experiment_config(), local_smoke=False,
    )["terminal_compact_copy"]
    report = fake_completed_report(1_000_000)
    report["terminal_compaction"] = {"fully_reclaimed": True}
    assert not extended.acceptance_checks(
        report, extended.experiment_config(), local_smoke=False,
    )["terminal_compact_copy"]


def test_copy_trial_is_not_admitted_for_default_in_process_transport(tmp_path: Path) -> None:
    from marketworld.runs.checkpoint import EQUITY_HISTORY_CHECKPOINT_COMPRESSION
    from marketworld.scenarios.economic_trial import cash_baseline, run_economic_trial

    root = tmp_path / "not-admitted"
    with pytest.raises(ValueError, match="requires explicit v1 reference fused lab process mode"):
        run_economic_trial(
            WorldConfig(42, firms=5, background_traders=5), root, cash_baseline,
            checkpoint_layout=EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
            background_group_traders=256, experimental_large_background_groups=True,
            experimental_verified_count_fusion=True, experimental_phase_progress=True,
            experimental_terminal_copy_seal=True,
        )
    assert not root.exists()

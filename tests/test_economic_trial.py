"""Economic trial public boundary and fail-closed resource guard."""
import json
from pathlib import Path

import pytest

from marketworld.scenarios.economic_trial import (
    PROTOCOL,
    TrialBudget,
    TrialBudgetExceeded,
    cash_baseline,
    run_economic_trial,
)
from marketworld.scenarios.economic_world import WorldConfig


def test_actual_public_window_and_no_score_on_interrupted_entrant(tmp_path: Path) -> None:
    root = tmp_path / "private-trial"
    seen = []
    def abort(request):
        seen.append(request)
        assert request["protocol"] == PROTOCOL
        assert request["round"] == 1
        assert len(request["public_reference_history"]) == 120
        assert len(request["public_company_profiles"]) == 5
        assert set(request["world"]) <= {
            "day", "window", "macro_demand_bps", "disclosures", "news",
            "reference_ticks", "index_levels",
        }
        assert "seed" not in request and "truth" not in request
        assert "private_events" not in request and "trading" not in request
        # The first decision sees only day 0, never future windows.
        assert request["world"]["day"] == request["world"]["window"] == 0
        assert all(day["day"] < 0 for day in request["public_reference_history"])
        assert len(request["observation"]["instruments"]) == 5
        raise RuntimeError("injected entrant stop")

    with pytest.raises(RuntimeError, match="injected entrant stop"):
        run_economic_trial(WorldConfig(1, firms=5, background_traders=5), root, abort)
    assert len(seen) == 1
    failure = json.loads((root / "failure.json").read_text())
    assert failure["status"] == "failed"
    assert not (root / "report.json").exists()


def test_exceeded_resource_budget_is_not_scored(tmp_path: Path) -> None:
    root = tmp_path / "over-budget"
    with pytest.raises(TrialBudgetExceeded, match="rss_bytes"):
        run_economic_trial(
            WorldConfig(1, firms=5, background_traders=5), root, cash_baseline,
            budget=TrialBudget(rss_bytes=1),
        )
    failure = json.loads((root / "failure.json").read_text())
    assert failure["budget_exceeded"]["resource"] == "rss_bytes"
    assert failure["completed_windows"] == 0
    assert not (root / "report.json").exists()


def test_completed_trial_reports_compaction_and_independent_recovery(tmp_path: Path) -> None:
    root = tmp_path / "compacted"
    report = run_economic_trial(
        WorldConfig(1, firms=5, background_traders=5), root, cash_baseline,
    )
    assert report["recovery_verified"] is True
    assert report["terminal_compaction"]["fully_reclaimed"] is True
    storage = report["storage_profile"]
    assert storage["sqlite_freelist_pages"] == 0
    assert storage["retained_database_bytes"] == (root / "market.sqlite3").stat().st_size
    assert storage["sampled_peak_workspace_bytes"] >= storage["retained_database_bytes"]
    assert storage["durable_submit_cancel_actions"] == (
        report["background_submitted"] + report["background_cancelled"] + report["entrant_actions"]
    )
    assert report["independent_metrics"] is not None


def test_oversubscribed_custom_profile_fails_before_market_and_score(tmp_path: Path) -> None:
    root = tmp_path / "oversubscribed"
    with pytest.raises(ValueError, match="exceeds declared listed shares"):
        run_economic_trial(WorldConfig(42, firms=5, background_traders=1000), root, cash_baseline,
                           maker_depth_multiplier=4)
    assert json.loads((root / "failure.json").read_text())["completed_windows"] == 0
    assert not (root / "market.sqlite3").exists()
    assert not (root / "report.json").exists()


def test_notional_trial_replays_capped_genesis_and_prehistory(tmp_path: Path) -> None:
    from collections import Counter

    root = tmp_path / "notional"
    report = run_economic_trial(
        WorldConfig(42, firms=5, background_traders=10), root, cash_baseline,
        liquidity_profile="notional-v1", maker_policy="inventory-v1", history_mode="traded-v1",
    )
    assert report["liquidity_profile"] == "notional-v1"
    assert report["recovery_verified"]
    assert report["entrant_actions"] == 0
    assert report["traded_prehistory"]["liquidity_profile"] == "notional-v1"
    assert report["traded_prehistory"]["recovery_verified"]
    for filename in ("market-manifest.json", "prehistory-manifest.json"):
        manifest = json.loads((root / filename).read_text())
        totals = Counter()
        for participant in manifest["participants"]:
            totals.update(participant["positions"])
        assert all(0 < total <= 80_000 for total in totals.values())


def test_opt_in_verified_count_fusion_completes_formal_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from hashlib import file_digest

    from marketworld.participants.service import _EXPERIMENTAL_REGISTRATION_PROJECTION, RunManager
    from marketworld.runs.checkpoint import EQUITY_HISTORY_CHECKPOINT_COMPRESSION
    from marketworld.scenarios.economic_trial import _replay
    from marketworld.scenarios.economic_world import generate_world
    from marketworld.storage.hybrid_recovery import _HybridReadStore

    scoped_recoveries: list[bool] = []
    original_source = RunManager._checkpoint_journal_source

    def observed_source(self, *args, **kwargs):
        scoped = _EXPERIMENTAL_REGISTRATION_PROJECTION.get()
        scoped_recoveries.append(scoped)
        if scoped:
            # Fusion's existing authorizer holds the exact owned read-only
            # snapshot throughout complete chain/locator/semantic verification.
            store = self._store
            assert type(store) is _HybridReadStore
            assert store._owns_connection and store._connection.in_transaction
            assert store._connection.execute("PRAGMA query_only").fetchone()[0] == 1
            assert store._action_audit_request is not None
        yield from original_source(self, *args, **kwargs)

    monkeypatch.setattr(RunManager, "_checkpoint_journal_source", observed_source)

    config = WorldConfig(42, firms=5, background_traders=10)
    options = {
        "maker_policy": "inventory-v1",
        "checkpoint_layout": EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
        "range_codec": "zstd-9",
    }
    reference = run_economic_trial(config, tmp_path / "reference", cash_baseline, **options)
    assert scoped_recoveries and not any(scoped_recoveries)
    scoped_recoveries.clear()
    fused = run_economic_trial(
        config, tmp_path / "fused", cash_baseline,
        experimental_verified_count_fusion=True, **options,
    )
    assert scoped_recoveries.count(True) == 1
    assert not _EXPERIMENTAL_REGISTRATION_PROJECTION.get()
    assert fused["experimental_verified_count_fusion"] is True
    assert "experimental_verified_count_fusion" not in reference
    assert fused["recovery_verified"] and reference["recovery_verified"]
    for key in (
        "background_submitted", "background_cancelled", "background_fills_on_actions",
        "state_fingerprint", "independent_metrics", "terminal_liquidation",
        "public_projection_sha256",
    ):
        assert fused[key] == reference[key]


    # Independently replay the same fused trial database twice; no artifact,
    # journal, score, action count or source-byte change is permitted.
    database = tmp_path / "fused" / "market.sqlite3"
    with database.open("rb") as stream:
        original_sha = file_digest(stream, "sha256").hexdigest()
    kwargs = {
        "expected_actions": fused,
        "expected_checkpoint_layout": EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
    }
    scoped_recoveries.clear()
    old = _replay(database, generate_world(config), **kwargs)
    assert scoped_recoveries and not any(scoped_recoveries)
    scoped_recoveries.clear()
    new = _replay(database, generate_world(config), verified_count_fusion=True, **kwargs)
    assert scoped_recoveries == [True]
    assert new == old == (
        fused["state_fingerprint"], fused["independent_metrics"],
        fused["evaluation_error"], fused["terminal_liquidation"],
    )
    with database.open("rb") as stream:
        assert file_digest(stream, "sha256").hexdigest() == original_sha

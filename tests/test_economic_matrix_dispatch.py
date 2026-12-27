"""Bounded dispatch admission and evidence accounting; tiny real paired trial."""
from __future__ import annotations

import json
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

import pytest

from marketworld.scenarios import economic_matrix_dispatch as dispatch
from marketworld.scenarios.baseline_matrix import plan_baseline_matrix
from marketworld.scenarios.economic_matrix_dispatch import (
    _budget,
    _canonical,
    _commitment,
    _hash_file,
    aggregate_matrix,
    dispatch_matrix,
    load_matrix_plan,
)
from marketworld.scenarios.economic_world import WorldConfig, generate_world

SCRIPT = Path(__file__).resolve().parents[1] / "examples/entrants/economic_baseline.py"


def _save(path, data):
    path.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")


def _rehash(data):
    data["plan_sha256"] = sha256(_canonical({
        k: v for k, v in data.items() if k != "plan_sha256"
    })).hexdigest()
    return data["plan_sha256"]


def _plan(tmp_path, seeds=(701, 702)):
    contents = plan_baseline_matrix(
        seeds, policy_seed_root=789, entrant_script=SCRIPT,
        firms=5, background_traders=5,
    )
    contents["trial_settings"]["max_wall_seconds"] = 180
    contents["trial_settings"]["range_codec"] = "zstd-9"
    path = tmp_path / "plan.json"
    digest = _rehash(contents)
    _save(path, contents)
    return path, contents, load_matrix_plan(path, digest)


@pytest.mark.parametrize("change", [
    lambda p: p["trials"][0].update(trial_id="../outside"),
    lambda p: p["trials"][1]["world_config"].update(seed=123),
    lambda p: p["trials"][0]["entrant_command"].append("--unsafe"),
    lambda p: p["trials"][0].update(entrant_sha256="0" * 64),
    lambda p: p["trial_settings"].update(max_wall_seconds=99999),
    lambda p: p["trial_settings"].update(background_group_traders=65),
    lambda p: p["trial_settings"].update(maker_depth_multiplier=17),
    lambda p: p["trials"][0].update(policy_seed=p["trials"][0]["world_config"]["seed"]),
    lambda p: p["trials"][7]["world_config"].update(firms=6),
])
def test_reject_rehashed_but_structurally_invalid_plan(tmp_path, change):
    path, contents, _ = _plan(tmp_path)
    change(contents)
    digest = _rehash(contents)
    _save(path, contents)
    with pytest.raises(ValueError):
        load_matrix_plan(path, digest)


def test_original_matrix_rejects_rehashed_intraday_cadence(tmp_path):
    path, contents, _ = _plan(tmp_path)
    for row in contents["trials"]:
        row["world_config"]["windows_per_day"] = 24
    digest = _rehash(contents)
    _save(path, contents)
    with pytest.raises(ValueError, match="original six-window cadence"):
        load_matrix_plan(path, digest)


def test_expected_digest_selection_budget_and_no_overwrite(tmp_path, monkeypatch):
    path, contents, plan = _plan(tmp_path)
    with pytest.raises(ValueError, match="commitment"):
        load_matrix_plan(path, "0" * 64)
    contents["trials"][0]["policy_seed"] += 1
    _save(path, contents)
    with pytest.raises(ValueError, match="commitment"):
        load_matrix_plan(path, plan.digest)
    root = tmp_path / "never-created"
    def forbidden(*args, **kwargs):
        pytest.fail("invalid dispatch reached agent launch")
    monkeypatch.setattr(dispatch, "ProcessDecider", forbidden)
    with pytest.raises(ValueError, match="dispatch bound"):
        dispatch_matrix(plan, root, pair_ids=["normal-pair-01"], strategies=[
            "cash", "equal-weight",
        ], max_trials=1)
    with pytest.raises(ValueError, match="selection"):
        dispatch_matrix(plan, root, pair_ids=["../outside"], strategies=["cash"], max_trials=1)
    assert not root.exists()
    root.mkdir()
    with pytest.raises(FileExistsError):
        dispatch_matrix(plan, root, pair_ids=["normal-pair-01"],
                        strategies=["cash"], max_trials=1)


def _mock_dispatch(root, plan, ids):
    root.mkdir()
    (root / "entrant.py").write_bytes(SCRIPT.read_bytes())
    _save(root / "dispatch-commitment.json", _commitment(plan, ids))


def _mock_report(root, plan, trial_id, *, value, unscored=False):
    row = next(row for row in plan.trials if row["trial_id"] == trial_id)
    slot = root / trial_id
    trial = slot / "world"
    trial.mkdir(parents=True)
    cfg = row["world_config"]
    _save(trial / "world-config.json", cfg)
    (trial / "market.sqlite3").write_bytes(b"mock database for admission test only")
    world = generate_world(WorldConfig(**cfg))
    projection = sha256(_canonical({
        "history": [asdict(view) for view in world.history],
        "trading": [asdict(view) for view in world.trading],
    })).hexdigest()
    with (trial / "public-window-evidence.jsonl").open("x", encoding="utf-8") as log:
        for number, public in enumerate(world.trading, 1):
            log.write(json.dumps({
                "round": number,
                "public_window_sha256": sha256(_canonical(asdict(public))).hexdigest(),
            }) + "\n")
    settings = plan.settings
    report = {
        "protocol": dispatch.PROTOCOL, "status": "completed", "recovery_verified": True,
        "storage_engine": "v14-lab", "scenario": cfg["scenario"],
        "companies": cfg["firms"], "background_traders": cfg["background_traders"],
        "background_group_traders": settings["background_group_traders"],
        "maker_depth_multiplier": settings["maker_depth_multiplier"],
        "maker_policy": settings["maker_policy"],
        "background_uses_public_sentiment": settings["enable_public_sentiment"],
        "trade_days": cfg["trading_days"],
        "decision_windows": cfg["trading_days"] * cfg["windows_per_day"],
        "range_codec": settings["range_codec"], "history_basis": dispatch.REFERENCE_HISTORY,
        "history_mode": "reference", "paced": False,
        "observed_resource_budget": asdict(_budget(settings)),
        "terminal_compaction": {},
        "public_projection_sha256": projection, "state_fingerprint": f"mock-{trial_id}",
        "independent_metrics": None if unscored else {"total_return": value},
        "evaluation_error": "mock undefined" if unscored else None,
        "terminal_liquidation": {"full_liquidation_return": None},
    }
    _save(trial / "report.json", report)
    receipt = {
        "trial_id": trial_id, "status": "unscored" if unscored else "scored",
        "database_sha256": _hash_file(trial / "market.sqlite3"),
        "report_sha256": _hash_file(trial / "report.json"),
    }
    _save(slot / "receipt.json", receipt)
    return report


def test_aggregate_separate_roots_pairs_failure_missing_and_invalid_evidence(tmp_path, monkeypatch):
    _, _, plan = _plan(tmp_path)
    ids1 = ["normal-pair-01-cash", "normal-pair-01-equal-weight",
            "normal-pair-01-random", "normal-pair-01-momentum"]
    ids2 = ["normal-pair-02-cash", "normal-pair-02-equal-weight",
            "normal-pair-02-random", "normal-pair-02-momentum"]
    root1, root2 = tmp_path / "r1", tmp_path / "r2"
    _mock_dispatch(root1, plan, ids1)
    _mock_dispatch(root2, plan, ids2)
    reports = {}
    for root, ids, values in ((root1, ids1, (0., .1)), (root2, ids2, (0., -.2))):
        for trial_id, val in zip(ids[:2], values, strict=True):
            report = _mock_report(root, plan, trial_id, value=val)
            reports[trial_id] = report
    reports[ids1[2]] = _mock_report(root1, plan, ids1[2], value=.9, unscored=True)
    failed = root1 / ids1[3]
    failed.mkdir()
    _save(failed / "receipt.json", {"trial_id": ids1[3], "status": "failed"})
    reports[ids2[2]] = _mock_report(root2, plan, ids2[2], value=.1)
    tampered = dict(reports[ids2[2]])
    tampered["independent_metrics"] = {"total_return": 999.0}
    slot = root2 / ids2[2]
    _save(slot / "world/report.json", tampered)
    receipt = json.loads((slot / "receipt.json").read_text())
    receipt["report_sha256"] = _hash_file(slot / "world/report.json")
    _save(slot / "receipt.json", receipt)

    def replay(path, world, depth, report, liquidity_profile, **kwargs):
        assert liquidity_profile == "legacy"
        original = reports[path.parent.parent.name]
        return (original["state_fingerprint"], original["independent_metrics"],
                original["evaluation_error"], original["terminal_liquidation"])
    monkeypatch.setattr(dispatch, "_replay", replay)
    result = aggregate_matrix(plan, [root1, root2])
    assert result["counts"] == {
        "scored": 4, "unscored": 1, "failed": 1, "missing": 63, "invalid_evidence": 1,
    }
    assert result["claimed_counts"]["missing"] == 1
    assert not result["matrix_complete"]
    match = next(c for c in result["contrasts"] if (
        c["scenario"], c["reference"], c["strategy"]
    ) == ("normal", "cash", "equal-weight"))
    assert match["matched_scored_pairs"] == 2 and match["pair_coverage_complete"]
    assert match["metrics"]["total_return"]["cross_seed_summary"]["mean"] == pytest.approx(-.05)
    assert match["metrics"]["total_return"]["cross_seed_summary"]["sample_sd"] > 0
    assert match["metrics"]["full_liquidation_return"]["defined_pairs"] == 0
    assert all(c["matched_scored_pairs"] == 0 for c in result["contrasts"]
               if c["strategy"] in ("random", "momentum"))
    text = json.dumps(result)
    assert '"seed"' not in text and str(root1) not in text and "999.0" not in text
    with pytest.raises(ValueError, match="overlaps"):
        aggregate_matrix(plan, [root1, root1])


def test_failed_external_start_is_counted_no_private_exception(tmp_path, monkeypatch):
    _, _, plan = _plan(tmp_path)
    def fail(*args, **kwargs):
        raise RuntimeError("private paths and tokens cannot appear in public report")
    monkeypatch.setattr(dispatch, "ProcessDecider", fail)
    result = dispatch_matrix(
        plan, tmp_path / "run", pair_ids=["normal-pair-01"],
        strategies=["cash", "equal-weight"], max_trials=2,
    )
    assert result["claimed_counts"]["failed"] == 2
    assert result["counts"]["scored"] == 0
    assert "private paths" not in json.dumps(result)
    assert all(not item["pairs"] for item in result["contrasts"])


def test_archive_aggregation_does_not_need_original_script(tmp_path):
    source = tmp_path / "script.py"
    source.write_bytes(SCRIPT.read_bytes())
    data = plan_baseline_matrix([7], policy_seed_root=123, entrant_script=source)
    path = tmp_path / "plan.json"
    _save(path, data)
    plan = load_matrix_plan(path, data["plan_sha256"])
    destination = tmp_path / "archive"
    ids = ["normal-pair-01-cash"]
    _mock_dispatch(destination, plan, ids)
    source.unlink()
    with pytest.raises(ValueError, match="regular local file"):
        load_matrix_plan(path, data["plan_sha256"])
    archived_plan = load_matrix_plan(path, data["plan_sha256"], verify_source=False)
    result = aggregate_matrix(archived_plan, [destination])
    assert result["claimed_counts"]["missing"] == 1


@pytest.mark.integration
@pytest.mark.parametrize("liquidity_profile", ["legacy", "notional-v1", "continuous-v1"])
def test_real_two_arm_dispatch_reopens_and_does_not_score_missing_trials(
    tmp_path, liquidity_profile,
):
    if liquidity_profile == "legacy":
        _, _, plan = _plan(tmp_path, seeds=(7,))
    else:
        data = plan_baseline_matrix(
            [7], policy_seed_root=789, entrant_script=SCRIPT,
            firms=5, background_traders=10 if liquidity_profile == "continuous-v1" else 5,
            maker_policy="inventory-v1",
            liquidity_profile="notional-v1",
            history_mode="continuous-v1" if liquidity_profile == "continuous-v1" else "reference",
        )
        assert data["plan_version"] == (3 if liquidity_profile == "continuous-v1" else 2)
        data["trial_settings"]["max_wall_seconds"] = 180
        data["trial_settings"]["range_codec"] = "zstd-9"
        path = tmp_path / "plan.json"
        digest = _rehash(data)
        _save(path, data)
        plan = load_matrix_plan(path, digest)
    result = dispatch_matrix(
        plan, tmp_path / "actual", pair_ids=["normal-pair-01"],
        strategies=["cash", "equal-weight"], max_trials=2,
    )
    assert result["claimed_counts"] == {
        "scored": 2, "unscored": 0, "failed": 0, "missing": 0, "invalid_evidence": 0,
    }
    assert result["counts"]["missing"] == 33 and not result["matrix_complete"]
    matched = [c for c in result["contrasts"] if c["matched_scored_pairs"]]
    assert len(matched) == 1
    assert matched[0]["strategy"] == "equal-weight" and matched[0]["reference"] == "cash"
    assert matched[0]["metrics"]["total_return"]["defined_pairs"] == 1
    assert matched[0]["metrics"]["total_return"]["cross_seed_summary"] is None
    dimensions = result["dimensions"]
    assert dimensions["independent_metrics_not_composite"]
    assert not any(row["complete_all_scenarios"] for row in dimensions["cross_scenario_robustness"])
    own = next(row for row in dimensions["operational_reliability"] if (
        row["scenario"], row["strategy"]
    ) == ("normal", "equal-weight"))
    assert own["scored_fraction_of_claimed"] == 1.0
    root = tmp_path / "actual"
    for strategy in ("cash", "equal-weight"):
        report = json.loads((root / f"normal-pair-01-{strategy}/world/report.json").read_text())
        assert report["decision_windows"] == 180 and report["recovery_verified"]
        assert report["liquidity_profile"] == (
            "notional-v1" if liquidity_profile == "continuous-v1" else liquidity_profile
        )
        if liquidity_profile == "continuous-v1":
            assert report["traded_prehistory"]["recovery_verified"] is True
            assert report["formal_tick_offset"] == 120
        assert (report["entrant_accepted"] > 0) == (strategy == "equal-weight")


def test_v2_profile_must_be_explicit_and_cannot_reinterpret_v1(tmp_path):
    path, data, old = _plan(tmp_path)
    assert data["plan_version"] == 1 and old.settings["liquidity_profile"] == "legacy"
    data["trial_settings"]["liquidity_profile"] = "notional-v1"
    digest = _rehash(data)
    _save(path, data)
    with pytest.raises(ValueError):
        load_matrix_plan(path, digest)
    data["plan_version"] = 2
    digest = _rehash(data)
    _save(path, data)
    with pytest.raises(ValueError, match="finite liquidity"):
        load_matrix_plan(path, digest)
    data["trial_settings"]["maker_policy"] = "inventory-v1"
    digest = _rehash(data)
    _save(path, data)
    assert load_matrix_plan(path, digest).settings["liquidity_profile"] == "notional-v1"


@pytest.mark.parametrize("experimental", [
    {"checkpoint_layout": "lab-equity-history-v1"},
    {"experimental_checkpoint_cadence": {"terminal_written": True}},
    {"experimental_large_background_groups": True},
    {"experimental_durability": {"synchronous": "FULL"}},
    {"experimental_verified_count_fusion": True},
    {"experimental_phase_progress": True},
    {"experimental_terminal_copy_seal": True},
    {"terminal_copy_seal": {"verified": True}},
])
def test_matrix_rejects_uncommitted_storage_flags_even_with_rehashed_report(tmp_path, experimental):
    _, _, plan = _plan(tmp_path)
    root = tmp_path / "actual"
    trial_id = "normal-pair-01-cash"
    _mock_dispatch(root, plan, [trial_id])
    report = _mock_report(root, plan, trial_id, value=0.1)
    report.update(experimental)
    slot = root / trial_id
    _save(slot / "world/report.json", report)
    receipt = json.loads((slot / "receipt.json").read_text())
    receipt["report_sha256"] = _hash_file(slot / "world/report.json")
    _save(slot / "receipt.json", receipt)
    with pytest.raises(ValueError, match="uncommitted experimental storage"):
        dispatch._validate_report(report, plan.trials[0], plan.settings)
    result = aggregate_matrix(plan, [root])
    assert result["claimed_counts"]["invalid_evidence"] == 1
    assert result["claimed_counts"]["scored"] == 0


@pytest.mark.parametrize(("field", "candidate", "baseline"), [
    ("maker_quote_anchor_policy", "reference-on-untraded-v1", "initial-or-last-v1"),
    ("background_role_allocation_policy", "seeded-stratified-v1", "cyclic-v1"),
    ("willingness_policy", "bounded-willingness-v1", "unbounded"),
])
def test_matrix_rejects_uncommitted_market_research_policy(
    tmp_path, field, candidate, baseline,
):
    _, _, plan = _plan(tmp_path)
    root = tmp_path / "actual"
    trial_id = "normal-pair-01-cash"
    _mock_dispatch(root, plan, [trial_id])
    report = _mock_report(root, plan, trial_id, value=0.1)
    # Historical report missing optional version field remains baseline-valid.
    dispatch._validate_report(report, plan.trials[0], plan.settings)
    report[field] = baseline
    dispatch._validate_report(report, plan.trials[0], plan.settings)
    report[field] = candidate
    slot = root / trial_id
    _save(slot / "world/report.json", report)
    receipt = json.loads((slot / "receipt.json").read_text())
    receipt["report_sha256"] = _hash_file(slot / "world/report.json")
    _save(slot / "receipt.json", receipt)
    with pytest.raises(ValueError, match="uncommitted experimental"):
        dispatch._validate_report(report, plan.trials[0], plan.settings)
    result = aggregate_matrix(plan, [root])
    assert result["claimed_counts"]["invalid_evidence"] == 1
    assert result["claimed_counts"]["scored"] == 0

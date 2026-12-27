"""Explicit standalone copy mode, exact retained replay, and typed exclusion."""
from __future__ import annotations

import json
import shutil
import sys
from hashlib import file_digest
from pathlib import Path

import pytest
from pydantic import ValidationError

from marketworld.control.economics import EconomicSettings
from marketworld.runs.checkpoint import EQUITY_HISTORY_CHECKPOINT_COMPRESSION
from marketworld.scenarios.batch import _agent_environment
from marketworld.scenarios.economic_trial import (
    cash_baseline,
    main,
    run_economic_trial,
    verify_terminal_copy_trial,
)
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.process_decider import ProcessDecider


def _digest(path: Path) -> str:
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def test_copy_mode_not_typed_or_implicitly_enabled(tmp_path: Path) -> None:
    assert "experimental_terminal_copy_seal" not in EconomicSettings.model_fields
    assert (
        "experimental_terminal_copy_seal" not in EconomicSettings.model_json_schema()["properties"]
    )
    with pytest.raises(ValidationError):
        EconomicSettings.model_validate({"seed": 42, "experimental_terminal_copy_seal": True})
    output = tmp_path / "not-admitted"
    with pytest.raises(ValueError, match="requires explicit v1 reference fused lab process mode"):
        run_economic_trial(
            WorldConfig(42, firms=5, background_traders=5), output, cash_baseline,
            checkpoint_layout=EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
            background_group_traders=256, experimental_large_background_groups=True,
            experimental_verified_count_fusion=True, experimental_phase_progress=True,
            experimental_terminal_copy_seal=True,
        )
    assert not output.exists()
    with pytest.raises(SystemExit):
        main(["--output", str(output), "--experimental-terminal-copy-seal"])
    assert not output.exists()


@pytest.fixture(scope="module")
def actual_copy(tmp_path_factory: pytest.TempPathFactory) -> Path:
    parent = tmp_path_factory.mktemp("explicit-copy")
    root = parent / "world"
    agent = parent / "entrant"
    agent.mkdir()
    probe = Path(__file__).resolve().parents[1] / "examples/entrants/economic_execution_probe.py"
    with ProcessDecider(
        [sys.executable, "-I", "-S", str(probe)], agent, 30.0,
        env=_agent_environment(agent, {}),
    ) as decide:
        report = run_economic_trial(
            WorldConfig(42, firms=5, background_traders=10), root, decide,
            background_group_traders=256, experimental_large_background_groups=True,
            checkpoint_layout=EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
            experimental_verified_count_fusion=True, experimental_phase_progress=True,
            experimental_terminal_copy_seal=True, maker_depth_multiplier=4,
            maker_policy="inventory-v1", range_codec="zstd-9",
        )
    assert report["status"] == "completed"
    assert report["decision_windows"] == 180
    assert report["recovery_verified"] is True
    assert report["terminal_compaction"] is None
    assert report["experimental_terminal_copy_seal"] is True
    assert report["entrant_actions"] > 0
    assert report["entrant_fills_on_actions"] > 0
    source = root / "market.sqlite3"
    candidate = root / "market-sealed-candidate.sqlite3"
    copy = report["terminal_copy_seal"]
    assert _digest(source) == copy["source_sha256"]
    assert _digest(candidate) == copy["candidate_sha256"]
    assert report["retained_authoritative_database_bytes"] == source.stat().st_size
    assert report["retained_candidate_database_bytes"] == candidate.stat().st_size
    assert report["retained_total_workspace_before_report_bytes"] >= (
        source.stat().st_size + candidate.stat().st_size
    )
    assert report["storage_profile"]["durable_submit_cancel_actions"] == (
        copy["verified_locator_identities"]
    )
    return root


def test_actual_copy_pair_read_only_independent_cli_replay(actual_copy: Path, capsys) -> None:
    source = actual_copy / "market.sqlite3"
    candidate = actual_copy / "market-sealed-candidate.sqlite3"
    original_hashes = (_digest(source), _digest(candidate))
    report = json.loads((actual_copy / "report.json").read_text())
    main(["--output", str(actual_copy), "--verify-terminal-copy"])
    proof = json.loads(capsys.readouterr().out)
    assert proof["status"] == "verified_terminal_copy"
    assert proof["standalone_only"] is True
    assert proof["independent_score_verified"] is True
    assert proof["exact_hot_rows_match"] is True
    assert proof["state_fingerprint"] == report["state_fingerprint"]
    assert proof["retained_total_workspace_bytes"] >= (
        source.stat().st_size + candidate.stat().st_size
    )
    assert proof["durable_submit_cancel_actions"] == (
        report["storage_profile"]["durable_submit_cancel_actions"]
    )
    assert (_digest(source), _digest(candidate)) == original_hashes


@pytest.mark.parametrize("file_name", ["market.sqlite3", "market-sealed-candidate.sqlite3"])
def test_retained_copy_rejects_missing_or_changed_file(actual_copy: Path, tmp_path: Path,
                                                      file_name: str) -> None:
    root = tmp_path / "copied"
    shutil.copytree(actual_copy, root)
    (root / file_name).unlink()
    with pytest.raises(ValueError, match="regular non-symlink"):
        verify_terminal_copy_trial(root)
    shutil.copyfile(actual_copy / file_name, root / file_name)
    with (root / file_name).open("ab") as stream:
        stream.write(b"tamper")
    with pytest.raises(ValueError, match="digest differs"):
        verify_terminal_copy_trial(root)


def test_retained_copy_rejects_score_tampering(actual_copy: Path, tmp_path: Path) -> None:
    root = tmp_path / "copied"
    shutil.copytree(actual_copy, root)
    report_path = root / "report.json"
    report = json.loads(report_path.read_text())
    report["independent_metrics"]["total_return_bps"] = 12345
    report_path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="score or count differs"):
        verify_terminal_copy_trial(root)


def test_retained_copy_detects_changed_raw_nonsemantic_field_even_if_report_rehashed(
    actual_copy: Path, tmp_path: Path,
) -> None:
    import sqlite3

    root = tmp_path / "copied"
    shutil.copytree(actual_copy, root)
    source = root / "market.sqlite3"
    with sqlite3.connect(source) as db:
        db.execute(
            "UPDATE timeline SET created_at='changed' WHERE sequence="
            "(SELECT MAX(sequence) FROM timeline)"
        )
    report_path = root / "report.json"
    report = json.loads(report_path.read_text())
    report["terminal_copy_seal"]["source_sha256"] = _digest(source)
    report_path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="original hot event"):
        verify_terminal_copy_trial(root)

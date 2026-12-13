import json
import os
import sqlite3
import subprocess
from collections.abc import Sequence
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

import marketworld.benchmarks.online_storage_certification as certification
import marketworld.benchmarks.online_storage_certification_request as certification_request
from marketworld.benchmarks.online_storage_certification import (
    _certification_gates,
    _commit_online_actions,
    _json_values_equal_exact,
    _nearest_rank,
    _validate_arm_selection,
    certify,
)


def test_group_commit_latency_records_success_and_failure_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        certification, "_commands_for_pair", lambda *_args: [object()],
    )
    observations: list[dict[str, object]] = []
    latencies: list[float] = []

    class SuccessfulWriter:
        def commit(self, _commands: object) -> tuple[object, ...]:
            return (SimpleNamespace(accepted=True, trades=()),)

    assert _commit_online_actions(
        SuccessfulWriter(), 1, "buyer", "seller", "short", "matched",
        group_commit_latencies_ms=latencies,
        group_commit_observations=observations,
    ) == (1, 0)
    assert len(latencies) == 1
    assert observations[0]["status"] == "success"
    assert observations[0]["latency_ms"] == latencies[0]

    failed_observations: list[dict[str, object]] = []

    class FailedWriter:
        def commit(self, _commands: object) -> tuple[object, ...]:
            raise OSError("synthetic failure")

    with pytest.raises(OSError, match="synthetic failure"):
        _commit_online_actions(
            FailedWriter(), 1, "buyer", "seller", "short", "matched",
            group_commit_observations=failed_observations,
        )
    assert failed_observations[0]["status"] == "failed"
    assert failed_observations[0]["failure_type"] == "OSError"


def test_rejected_receipt_keeps_successful_commit_status_and_existing_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        certification, "_commands_for_pair", lambda *_args: [object()],
    )
    observations: list[dict[str, object]] = []
    latencies: list[float] = []

    class RejectedWriter:
        def commit(self, _commands: object) -> tuple[object, ...]:
            return (SimpleNamespace(accepted=False, trades=()),)

    with pytest.raises(RuntimeError, match="synthetic online action was rejected"):
        _commit_online_actions(
            RejectedWriter(), 1, "buyer", "seller", "short", "matched",
            group_commit_latencies_ms=latencies,
            group_commit_observations=observations,
        )
    assert len(latencies) == 1
    assert observations == [{
        "status": "success",
        "latency_ms": latencies[0],
        "rejected_receipts": 1,
    }]


def test_supervisor_collects_failure_artifact_and_keeps_worker_nonzero(
    tmp_path: Path,
) -> None:
    with pytest.raises(RuntimeError, match="failed with exit code 1"):
        certification._run_stage("verify", tmp_path, 1, "short")

    failure_path = tmp_path / "verify-failure.json"
    report_path = tmp_path / "verify.json"
    failure = json.loads(failure_path.read_text(encoding="utf-8"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert failure["schema"] == certification.WORKER_FAILURE_SCHEMA
    assert failure["status"] == "failed"
    assert failure["failure_type"] == "FileNotFoundError"
    assert "message" not in failure
    assert report["status"] == "failed"
    assert report["failure_artifact"] == failure_path.name
    assert report["worker_exit_code"] != 0


def test_supervisor_suppresses_sensitive_stderr_and_falls_back_from_invalid_utf8(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    real_popen = subprocess.Popen
    secret = "SENSITIVE_EXCEPTION_MESSAGE_42"
    write_failure_artifact = certification._write_worker_failure_artifact

    def launch_sensitive_failure(
        _command: object, **kwargs: object,
    ) -> subprocess.Popen[bytes]:
        assert kwargs.get("stderr") == subprocess.DEVNULL
        (tmp_path / "verify-failure.json").write_bytes(b"\xff\xfe")
        return real_popen(
            [certification.sys.executable, "-c", f"raise RuntimeError({secret!r})"],
            **kwargs,
        )

    def corrupt_supervisor_fallback(
        root: Path, stage: str, error: BaseException, **kwargs: object,
    ) -> Path:
        if kwargs.get("suffix") == "-supervisor-failure":
            path = root / f"{stage}-supervisor-failure.json"
            path.write_bytes(b"\xff\xfe")
            return path
        return write_failure_artifact(root, stage, error, **kwargs)

    monkeypatch.setattr(certification.subprocess, "Popen", launch_sensitive_failure)
    monkeypatch.setattr(
        certification, "_write_worker_failure_artifact", corrupt_supervisor_fallback,
    )
    with pytest.raises(RuntimeError, match="failed with exit code 1"):
        certification._run_stage("verify", tmp_path, 1, "short")

    captured = capfd.readouterr()
    assert secret not in captured.out
    assert secret not in captured.err
    assert not (tmp_path / "verify-failure.json").exists()
    assert (tmp_path / "verify-failure.invalid").exists()
    assert (tmp_path / "verify-supervisor-failure.invalid").exists()
    report = json.loads((tmp_path / "verify.json").read_text(encoding="utf-8"))
    assert report["status"] == "failed"
    assert report["worker_exit_code"] == 1
    assert report["failure_artifact"] is None
    assert report["failure"]["failure_type"] == "OtherError"
    assert secret not in json.dumps(report)


def test_module_worker_commit_failure_reaches_supervisor_with_partial_raw_samples(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capfd: pytest.CaptureFixture[str],
) -> None:
    stage_root = tmp_path / "stage"
    stage_root.mkdir()
    launcher = tmp_path / "worker_launcher.py"
    secret = "PRIVATE_COMMIT_EXCEPTION_TEXT"
    launcher.write_text(
        "\n".join([
            "import sys",
            "from contextlib import contextmanager",
            "from types import SimpleNamespace",
            "import marketworld.benchmarks.online_storage_certification as cert",
            "version = cert.SINGLE_RUN_ROW_LOCATOR_VERSION",
            "cert._create_market = lambda *_: (\n"
            "    SimpleNamespace(close=lambda: None), None, 'buyer', 'seller', 0\n"
            ")",
            "cert._sha256 = lambda _path: 'a' * 64",
            "cert.build_hybrid_direct = lambda *_a, **_kw: {\n"
            "    'version': version, 'exact_raw_evidence_match': True,\n"
            "    'exact_metadata_match': True,\n"
            "}",
            "cert._commands_for_pair = lambda *_a: [\n"
            "    object() for _ in range(cert.MAX_GROUP_ACTIONS)\n"
            "]",
            "class FailedWriter:",
            "    _batch_absence = False",
            "    calls = 0",
            "    def commit(self, _commands):",
            "        self.calls += 1",
            "        if self.calls == 1:",
            "            return tuple(\n"
            "                SimpleNamespace(accepted=True, trades=())\n"
            "                for _ in _commands\n"
            "            )",
            f"        raise OSError({secret!r})",
            "@contextmanager",
            "def open_group_writer(*_a, **_kw):",
            "    yield FailedWriter()",
            "cert.open_group_writer = open_group_writer",
            "cert.main(sys.argv[1:])",
            "",
        ]),
        encoding="utf-8",
    )
    real_popen = subprocess.Popen

    def launch_module_worker(
        command: Sequence[str], **kwargs: object,
    ) -> subprocess.Popen[bytes]:
        assert command[1:3] == ["-m", "marketworld.benchmarks.online_storage_certification"]
        assert kwargs.get("stderr") == subprocess.DEVNULL
        return real_popen(
            [certification.sys.executable, str(launcher), *command[3:]],
            **kwargs,
        )

    monkeypatch.setattr(certification.subprocess, "Popen", launch_module_worker)
    with pytest.raises(RuntimeError, match="failed with exit code 1"):
        certification._run_stage("online-v16", stage_root, 10, "short")

    captured = capfd.readouterr()
    assert secret not in captured.out
    assert secret not in captured.err
    raw_failure_path = stage_root / "online-v16-failure.json"
    stage_report_path = stage_root / "online-v16.json"
    raw_failure = json.loads(raw_failure_path.read_text(encoding="utf-8"))
    stage_report = json.loads(stage_report_path.read_text(encoding="utf-8"))
    observations = raw_failure["group_commit_latency"]["observations"]
    assert raw_failure["status"] == "failed"
    assert [item["status"] for item in observations] == ["success", "failed"]
    assert observations[0]["rejected_receipts"] == 0
    assert observations[1]["failure_type"] == "OSError"
    assert stage_report["status"] == "failed"
    assert stage_report["worker_exit_code"] != 0
    assert stage_report["failure"]["group_commit_latency"]["observations"] == observations
    assert secret not in raw_failure_path.read_text(encoding="utf-8")
    assert secret not in stage_report_path.read_text(encoding="utf-8")


def test_online_arm_persists_commit_failure_without_exception_message(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    version = certification.SINGLE_RUN_ROW_LOCATOR_VERSION
    monkeypatch.setattr(
        certification,
        "_create_market",
        lambda *_args: (SimpleNamespace(close=lambda: None), None, "buyer", "seller", 0),
    )
    monkeypatch.setattr(certification, "_sha256", lambda _path: "a" * 64)
    monkeypatch.setattr(
        certification,
        "build_hybrid_direct",
        lambda *_args, **_kwargs: {
            "version": version,
            "exact_raw_evidence_match": True,
            "exact_metadata_match": True,
        },
    )
    monkeypatch.setattr(
        certification, "_commands_for_pair", lambda *_args: [object()],
    )

    class FailedWriter:
        _batch_absence = False

        def commit(self, _commands: object) -> tuple[object, ...]:
            raise OSError("private synthetic detail")

    @contextmanager
    def fake_open_group_writer(*_args: object, **_kwargs: object):
        yield FailedWriter()

    monkeypatch.setattr(certification, "open_group_writer", fake_open_group_writer)

    with pytest.raises(OSError, match="private synthetic detail"):
        certification._run_online_arm(
            tmp_path, 1, "short", version=version,
            omit_locator_run_id=False,
        )

    failure = json.loads(
        (tmp_path / f"online-v{version}-failure.json").read_text(encoding="utf-8")
    )
    observation = failure["group_commit_latency"]["observations"][0]
    assert failure["status"] == "failed"
    assert observation["status"] == "failed"
    assert observation["failure_type"] == "OSError"
    assert "private synthetic detail" not in json.dumps(failure)


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ({"accepted": True}, {"accepted": 1}, False),
        ({"nested": [False]}, {"nested": [0]}, False),
        ({"sequence": 4}, {"sequence": 4}, True),
        (["order", None], ["order", None], True),
    ],
)
def test_checkpoint_evidence_json_comparison_preserves_types(
    left: object, right: object, expected: bool,
) -> None:
    assert _json_values_equal_exact(left, right) is expected


def test_online_million_gates_enforce_workspace_limit() -> None:
    arms = {
        "v10": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v11": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v13": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v14": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v15": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v16": {
            "retained_file_family_bytes": 201,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
    }

    assert _certification_gates(
        v8_bytes=1000, arms=arms, peak_workspace=1_000_000_000,
        stage_peak_rss_bytes=(100,) * 13,
        million_scale=True,
    )["sampled_workspace_peak_le_1gb"] is True
    assert _certification_gates(
        v8_bytes=1000, arms=arms, peak_workspace=1_000_000_000,
        stage_peak_rss_bytes=(100,) * 13,
        million_scale=True,
    )["v10_online_file_family_le_20pct_of_v8"] is True
    assert _certification_gates(
        v8_bytes=1000, arms=arms, peak_workspace=1_000_000_000,
        stage_peak_rss_bytes=(100,) * 13,
        million_scale=True,
    )["all_worker_stage_peak_rss_available"] is True
    assert _certification_gates(
        v8_bytes=1000, arms=arms, peak_workspace=1_000_000_001,
        stage_peak_rss_bytes=(100,) * 13,
        million_scale=True,
    )["sampled_workspace_peak_le_1gb"] is False
    assert _certification_gates(
        v8_bytes=1000, arms=arms, peak_workspace=1_000_000_000,
        stage_peak_rss_bytes=(100,) * 12 + (None,), million_scale=True,
    )["all_worker_stage_peak_rss_available"] is False
    assert _certification_gates(
        v8_bytes=1000, arms=arms, peak_workspace=1_000_000_000,
        stage_peak_rss_bytes=(100,) * 12, million_scale=True,
    )["all_worker_stage_peak_rss_available"] is False


def test_online_million_gates_require_eighty_percent_reduction() -> None:
    arms = {
        "v10": {
            "retained_file_family_bytes": 201,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v11": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v13": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v14": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v15": {
            "retained_file_family_bytes": 200,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
        "v16": {
            "retained_file_family_bytes": 201,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        },
    }

    gates = _certification_gates(
        v8_bytes=1000, arms=arms, peak_workspace=1_000_000_000,
        stage_peak_rss_bytes=(100,) * 13,
        million_scale=True,
    )

    assert gates["v10_online_full_prefix_le_50pct_of_v8"] is True
    assert gates["v10_online_file_family_le_20pct_of_v8"] is False
    assert gates["v16_online_file_family_le_20pct_of_v8"] is False


def test_online_million_finalist_pair_keeps_per_candidate_gates() -> None:
    arms = {
        "v14": {
            "retained_file_family_bytes": 199,
            "exact_independent_v8_state_match": True,
            "exact_raw_evidence_match": True,
            "source_bytes_unchanged": True,
        },
        "v16": {
            "retained_file_family_bytes": 201,
            "exact_independent_v8_state_match": False,
            "exact_raw_evidence_match": False,
            "exact_semantic_evidence_match": False,
            "source_bytes_unchanged": True,
        },
    }

    gates = _certification_gates(
        v8_bytes=1000, arms=arms, peak_workspace=1_000_000_000,
        stage_peak_rss_bytes=(100,) * 5,
        million_scale=True,
    )

    assert gates == {
        "v14_online_file_family_le_20pct_of_v8": True,
        "v14_exact_independent_v8_state_match": True,
        "v14_exact_evidence_equivalence": True,
        "v16_online_file_family_le_20pct_of_v8": False,
        "v16_exact_independent_v8_state_match": False,
        "v16_exact_evidence_equivalence": False,
        "v8_source_unchanged_during_audit": True,
        "sampled_workspace_peak_le_1gb": True,
        "all_worker_stage_peak_rss_available": True,
    }


def test_online_million_rss_gate_accepts_actual_worker_stage_counts() -> None:
    def arm() -> dict[str, object]:
        return {
            "retained_file_family_bytes": 100,
            "exact_independent_v8_state_match": True,
            "source_bytes_unchanged": True,
        }

    full_arms = {
        name: arm() for name in ("v10", "v11", "v13", "v14", "v15", "v16")
    }
    finalist_arms = {name: arm() for name in ("v14", "v16")}

    for arms, worker_stage_count in ((full_arms, 13), (finalist_arms, 5)):
        gates = _certification_gates(
            v8_bytes=1000,
            arms=arms,
            peak_workspace=1_000,
            stage_peak_rss_bytes=(100,) * worker_stage_count,
            million_scale=True,
        )
        assert gates["all_worker_stage_peak_rss_available"] is True


@pytest.mark.parametrize("invalid_peak", [None, 0, -1, 1.5, True])
def test_online_million_rss_gate_rejects_invalid_stage_values(
    invalid_peak: object,
) -> None:
    arms = {
        "v14": {
            "retained_file_family_bytes": 100,
            "exact_independent_v8_state_match": True,
            "exact_raw_evidence_match": True,
            "source_bytes_unchanged": True,
        }
    }

    gates = _certification_gates(
        v8_bytes=1000,
        arms=arms,
        peak_workspace=1_000,
        stage_peak_rss_bytes=(100, 100, invalid_peak),
        million_scale=True,
    )

    assert gates["all_worker_stage_peak_rss_available"] is False


def test_million_finalist_mode_is_explicit_and_exactly_v14_v16() -> None:
    all_arms = ("v10", "v11", "v13", "v14", "v15", "v16")
    finalists = ("v14", "v16")
    _validate_arm_selection(
        all_arms, expected_actions=1_000_000, finalist_pair=False,
    )
    _validate_arm_selection(
        finalists, expected_actions=1_000_000, finalist_pair=True,
    )

    with pytest.raises(ValueError, match="explicit V14/V16 finalist-pair"):
        _validate_arm_selection(
            finalists, expected_actions=1_000_000, finalist_pair=False,
        )
    with pytest.raises(ValueError, match="exactly V14 and V16"):
        _validate_arm_selection(
            ("v14",), expected_actions=1_000_000, finalist_pair=True,
        )


def test_million_api_requires_a_github_token_before_creating_workdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workdir = tmp_path / "million-without-token"
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    with pytest.raises(ValueError, match="GitHub token"):
        certify(
            workdir,
            pairs=500_000,
            arm_names=("v14", "v16"),
            finalist_pair=True,
        )
    assert not workdir.exists()


def test_million_api_rejects_missing_github_branch_before_screen_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workdir = tmp_path / "million-without-branch"
    monkeypatch.setenv("GITHUB_REPOSITORY", "111ignore6/marketworld")
    monkeypatch.setenv("GITHUB_SHA", "current-sha")
    monkeypatch.delenv("GITHUB_REF_NAME", raising=False)
    monkeypatch.setattr(
        certification_request,
        "validate_screen_run",
        lambda *_args, **_kwargs: pytest.fail("missing branch must fail before validation"),
    )

    with pytest.raises(ValueError, match="repository, SHA and branch"):
        certify(
            workdir,
            pairs=500_000,
            arm_names=("v14", "v16"),
            finalist_pair=True,
            screen_run_id="12345",
            screen_validation_token="explicit-test-token",
        )

    assert not workdir.exists()


def test_million_api_validates_screen_before_creating_workdir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    workdir = tmp_path / "million-with-rejected-screen"
    monkeypatch.setenv("GITHUB_REPOSITORY", "111ignore6/marketworld")
    monkeypatch.setenv("GITHUB_SHA", "current-sha")
    monkeypatch.setenv("GITHUB_REF_NAME", "work/next-stage-observatory")
    validation_calls: list[tuple[str, str]] = []

    def reject_screen(
        request: certification_request.CertificationRequest, *, repository: str,
        token: str, current_sha: str, current_branch: str, repository_root: Path,
    ) -> certification_request.ValidatedScreenRun:
        validation_calls.append((request.screen_run_id, token))
        assert repository == "111ignore6/marketworld"
        assert current_sha == "current-sha"
        assert current_branch == "work/next-stage-observatory"
        assert repository_root == Path.cwd()
        assert not workdir.exists()
        raise ValueError("referenced screen run rejected")

    monkeypatch.setattr(certification_request, "validate_screen_run", reject_screen)

    with pytest.raises(ValueError, match="screen run rejected"):
        certify(
            workdir,
            pairs=500_000,
            arm_names=("v14", "v16"),
            finalist_pair=True,
            screen_run_id="12345",
            screen_validation_token="explicit-test-token",
        )

    assert validation_calls == [("12345", "explicit-test-token")]
    assert not workdir.exists()


def test_finalist_pair_runs_as_an_isolated_small_scale_certification(
    tmp_path: Path,
) -> None:
    report = certify(
        tmp_path / "finalist-pair",
        pairs=1,
        arm_names=("v14", "v16"),
        finalist_pair=True,
        checkpoint_layout="lab-reservation-history-v1",
    )

    assert report["selected_arms"] == ["v14", "v16"]
    assert report["certification_mode"] == "small-scale-v14-v16-pair"
    assert set(report["arms"]) == {"v14", "v16"}
    assert report["report_version"] == 9
    assert report["checkpoint_layouts"] == {
        "v14": "lab-reservation-history-v1",
        "v16": "default",
    }


def test_small_scale_v14_only_lab_layout_preserves_recovery_and_semantics(
    tmp_path: Path,
) -> None:
    report = certify(
        tmp_path / "v14-lab-only",
        pairs=1,
        identifiers="long",
        range_codec="zstd-5",
        workload="resting",
        arm_names=("v14",),
        checkpoint_layout="lab-reservation-history-v1",
    )

    arm = report["arms"]["v14"]
    assert report["selected_arms"] == ["v14"]
    assert report["checkpoint_layouts"] == {
        "v14": "lab-reservation-history-v1",
    }
    assert arm["exact_independent_v8_state_match"] is True
    assert arm["exact_semantic_evidence_match"] is True
    assert arm["source_bytes_unchanged"] is True
    assert arm["candidate_bytes_unchanged"] is True
    assert arm["initial_build_seconds"] is None
    for field in (
        "write_seconds",
        "online_seal_seconds",
        "first_online_seal_seconds",
        "final_online_seal_seconds",
        "independent_recovery_seconds",
    ):
        assert arm[field] > 0
    diagnostics = arm["sqlite_storage_diagnostics"]
    assert diagnostics["sqlite_page_count"] > 0
    assert diagnostics["file_family_bytes"] == arm["file_family"]
    assert isinstance(diagnostics["sqlite_compile_options"], list)
    if diagnostics["sqlite_dbstat_available"]:
        assert isinstance(diagnostics["sqlite_object_page_bytes"], dict)
        assert diagnostics["sqlite_dbstat_unavailable_reason"] is None
    else:
        assert diagnostics["sqlite_object_page_bytes"] is None
        assert diagnostics["sqlite_dbstat_unavailable_reason"]


def test_v14_only_lab_layout_rejects_million_scale_before_workdir_creation(
    tmp_path: Path,
) -> None:
    workdir = tmp_path / "v14-lab-million"
    with pytest.raises(ValueError, match="small-scale V14-only"):
        certify(
            workdir,
            pairs=1_000_000,
            identifiers="long",
            workload="resting",
            arm_names=("v14",),
            checkpoint_layout="lab-reservation-history-v1",
        )
    assert not workdir.exists()


def test_finalist_pair_cli_selects_both_candidates_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    selected: dict[str, object] = {}

    def fake_certify(
        root: Path, *, pairs: int, identifiers: str, locator_fanout: int,
        range_codec: str, workload: str, arm_names: Sequence[str],
        checkpoint_layout: str,
        finalist_pair: bool, screen_run_id: str | None,
        screen_validation_token: str | None,
    ) -> dict[str, object]:
        selected["arm_names"] = tuple(arm_names)
        selected["checkpoint_layout"] = checkpoint_layout
        selected["finalist_pair"] = finalist_pair
        selected["screen_run_id"] = screen_run_id
        selected["screen_validation_token"] = screen_validation_token
        return {"selected_arms": list(arm_names)}

    monkeypatch.setattr(certification, "certify", fake_certify)
    certification.main([
        "--workdir", str(tmp_path / "cli"), "--pairs", "1", "--finalist-pair",
    ])

    assert selected == {
        "arm_names": ("v14", "v16"),
        "checkpoint_layout": "default",
        "finalist_pair": True,
        "screen_run_id": None,
        "screen_validation_token": None,
    }
    assert '"selected_arms": [\n    "v14",\n    "v16"\n  ]' in capsys.readouterr().out


def test_million_cli_validates_screen_and_hides_token_from_workers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("GITHUB_REPOSITORY", "111ignore6/marketworld")
    monkeypatch.setenv("GITHUB_SHA", "current-sha")
    certification_calls: dict[str, object] = {}

    def fake_certify(
        root: Path, *, pairs: int, identifiers: str, locator_fanout: int,
        range_codec: str, workload: str, arm_names: Sequence[str],
        checkpoint_layout: str,
        finalist_pair: bool, screen_run_id: str | None,
        screen_validation_token: str | None,
    ) -> dict[str, object]:
        assert "GITHUB_TOKEN" not in os.environ
        certification_calls["checkpoint_layout"] = checkpoint_layout
        certification_calls["screen_run_id"] = screen_run_id
        certification_calls["screen_validation_token"] = screen_validation_token
        return {"selected_arms": list(arm_names)}

    monkeypatch.setattr(certification, "certify", fake_certify)
    certification.main([
        "--workdir", str(tmp_path / "million"),
        "--pairs", "500000",
        "--finalist-pair",
        "--screen-run-id", "12345",
    ])

    assert certification_calls == {
        "checkpoint_layout": "default",
        "screen_run_id": "12345",
        "screen_validation_token": "test-token",
    }
    assert os.environ["GITHUB_TOKEN"] == "test-token"
    assert "selected_arms" in capsys.readouterr().out


def test_worker_subprocess_environment_excludes_github_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeProcess:
        def poll(self) -> int:
            return 0

        def wait(self) -> int:
            return 0

    def fake_popen(
        command: Sequence[str], *, stdout: object, stderr: object, env: dict[str, str],
    ) -> FakeProcess:
        captured.update(env)
        captured["stderr"] = stderr
        stdout.write('{"stage":"verify"}')  # type: ignore[attr-defined]
        return FakeProcess()

    monkeypatch.setenv("GITHUB_TOKEN", "synthetic-secret")
    monkeypatch.setattr(certification.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(certification.time, "sleep", lambda _seconds: None)

    certification._run_stage("verify", tmp_path, 1, "short")

    assert "GITHUB_TOKEN" not in captured
    assert captured["stderr"] == certification.subprocess.DEVNULL


def test_single_pair_online_schedule_keeps_partial_and_final_seals(
    tmp_path: Path,
) -> None:
    report = certify(
        tmp_path / "single-pair-online-storage",
        pairs=1,
        identifiers="short",
    )

    for arm in ("v10", "v11", "v13", "v14", "v15", "v16"):
        online = report["arms"][arm]
        assert online["online_seal_verified"] is True
        assert online["seal_phase_count"] == 2
        assert online["online_seal_phases"][-1]["through_sequence"] == (
            report["workload"]["head_sequence"]
        )


@pytest.mark.parametrize("identifiers", ["short", "long"])
def test_online_storage_candidates_full_prefix_seal_matches_v8(
    tmp_path: Path, identifiers: str,
) -> None:
    report = certify(
        tmp_path / "online-storage",
        pairs=20,
        identifiers=identifiers,
    )

    assert report["workload"]["durable_actions"] == 40
    assert report["workload"]["fills"] == 20
    assert report["workload"]["identifiers"] == identifiers
    assert report["workload"]["order_identifiers"] == (
        "sha256-128bit-hex" if identifiers == "long" else "short"
    )
    assert len(report["workload"]["source_head_hash"]) == 64
    assert report["range_block_version"] == 6
    assert report["report_version"] == 9
    assert report["checkpoint_layouts"]["v14"] == "default"
    assert report["checkpoint_layouts"]["v16"] == "default"
    assert report["range_codec"] == "zstd-19"
    assert report["stage_profile"]["schema_version"] == 1
    assert report["stage_profile"]["resource_sample_interval_seconds"] == 0.1
    assert "physical device writes" in report["stage_profile"]["byte_semantics"]
    v8_diagnostics = report["v8_sqlite_storage_diagnostics"]
    assert v8_diagnostics["sqlite_page_count"] > 0
    assert sum(v8_diagnostics["file_family_bytes"].values()) == (
        report["v8_source_file_family_bytes"]
    )
    profile_names = {
        name
        for stage in report["stages"].values()
        for name in stage["profile_stages"]
    }
    assert {
        "raw_row_read",
        "event_block_encoding",
        "compression.zstd-19",
        "decompression.zstd-19",
        "sqlite_write",
        "sqlite_commit_sync",
        "hash_verification",
        "journal_balance_reconcile",
        "account_reservation_balance_reconcile",
        "live_order_reservation_reconcile",
        "integrity_check",
        "foreign_key_check",
        "independent_recovery",
        "state_replay",
        "checkpoint_prefix_restore",
        "locator_build",
        "locator_merge",
    } <= profile_names


    sample = next(
        iter(report["stages"]["online-v13"]["profile_stages"].values())
    )
    assert {
        "calls",
        "wall_seconds",
        "cpu_seconds",
        "input_bytes",
        "output_bytes",
        "sampled_peak_rss_bytes",
        "sampled_peak_workspace_bytes",
        "sampled_peak_sqlite_sidecar_bytes",
        "resource_samples",
    } <= sample.keys()
    assert report["arms"]["v10"]["exact_independent_v8_state_match"] is True
    for arm in ("v10", "v11", "v13", "v14", "v15", "v16"):
        online = report["arms"][arm]
        diagnostics = online["sqlite_storage_diagnostics"]
        assert diagnostics["sqlite_page_count"] > 0
        assert sum(diagnostics["file_family_bytes"].values()) == (
            online["retained_file_family_bytes"]
        )
        objects = diagnostics["sqlite_object_page_bytes"]
        if objects is not None:
            assert sum(objects.values()) <= (
                diagnostics["sqlite_page_count"] * diagnostics["sqlite_page_size"]
            )
        assert online["seal_schedule"] == (
            "write-and-seal-bounded-prefixes-with-final-hot-suffix"
        )
        assert online["seal_chunk_target_percent"] == 20
        assert online["seal_chunk_pairs"] == 4
        assert online["seal_phase_count"] == 5
        assert len(online["online_seal_phases"]) == 5
        assert all(phase["verified"] for phase in online["online_seal_phases"])
        phase_sequences = [
            phase["through_sequence"] for phase in online["online_seal_phases"]
        ]
        assert phase_sequences == sorted(set(phase_sequences))
        assert phase_sequences[-1] == report["workload"]["head_sequence"]
        assert 0 < online["first_seal_through_sequence"] < report["workload"]["head_sequence"]
    assert report["arms"]["v11"]["online_seal_verified"] is True
    assert report["arms"]["v11"]["exact_independent_v8_state_match"] is True
    assert report["arms"]["v11"]["exact_raw_evidence_match"] is True
    assert report["arms"]["v11"]["exact_metadata_match"] is True
    assert report["arms"]["v11"]["source_bytes_unchanged"] is True
    assert report["arms"]["v11"]["candidate_bytes_unchanged"] is True
    assert report["arms"]["v11"]["schema_version"] == 11
    assert report["arms"]["v11"]["group_max_actions"] == 256
    assert report["arms"]["v11"]["batch_absence_prefetch"] is True
    reference_count_key = (
        "range_block_version_5_count" if identifiers == "long"
        else "range_block_version_4_count"
    )
    assert report["arms"]["v10"][reference_count_key] > 0
    assert report["arms"]["v11"][reference_count_key] > 0
    assert report["arms"]["v13"][reference_count_key] > 0
    vacuum = report["arms"]["v11"]["first_incremental_vacuum"]
    assert vacuum["free_pages_before"] >= vacuum["free_pages_after"]
    assert vacuum["bytes_reclaimed"] >= 0
    assert not (tmp_path / "online-storage" / "online-v11.sqlite3").exists()
    assert not (tmp_path / "online-storage" / "online-v10.sqlite3").exists()
    assert report["arms"]["v13"]["online_seal_verified"] is True
    assert report["arms"]["v13"]["exact_independent_v8_state_match"] is True
    assert report["arms"]["v13"]["exact_raw_evidence_match"] is True
    assert report["arms"]["v13"]["source_bytes_unchanged"] is True
    assert report["arms"]["v13"]["schema_version"] == 13
    assert report["arms"]["v13"]["group_max_actions"] == 256
    assert report["arms"]["v13"]["locator_segment_count"] > 0
    assert report["arms"]["v13"]["locator_payload_bytes"] > 0
    assert report["arms"]["v13"]["locator_fingerprint_bits"] == 32
    assert report["arms"]["v13"]["locator_segment_bytes_written"] >= (
        report["arms"]["v13"]["locator_payload_bytes"]
    )
    assert report["arms"]["v13"][reference_count_key] > 0
    assert not (tmp_path / "online-storage" / "online-v13.sqlite3").exists()
    assert report["arms"]["v14"]["online_seal_verified"] is True
    assert report["arms"]["v14"]["exact_independent_v8_state_match"] is True
    assert report["arms"]["v14"]["schema_version"] == 14
    assert report["arms"]["v14"]["kway_locator_fanout"] == 8
    assert report["arms"]["v14"]["locator_segment_count"] > 0
    assert report["arms"]["v14"]["locator_fingerprint_bits"] == 32
    assert not (tmp_path / "online-storage" / "online-v14.sqlite3").exists()
    assert (tmp_path / "online-storage" / "online-v15.sqlite3").is_file()
    assert report["arms"]["v15"]["schema_version"] == 15
    assert report["arms"]["v15"]["range_block_version_6_count"] > 0
    assert report["arms"]["v15"]["exact_independent_v8_state_match"] is True
    with sqlite3.connect(tmp_path / "online-storage" / "online-v15.sqlite3") as db:
        assert db.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type IN ('view','trigger') "
            "AND name LIKE '%fingerprint%'",
        ).fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM sealed_action_fingerprint_runs").fetchone()[0] == 1

    assert (tmp_path / "online-storage" / "online-v16.sqlite3").is_file()
    assert report["arms"]["v16"]["schema_version"] == 16
    assert report["arms"]["v16"]["single_run_row_locator"] is True
    assert report["arms"]["v16"]["locator_fingerprint_bits"] == 32
    assert report["arms"]["v16"]["range_block_version_6_count"] > 0
    assert report["arms"]["v16"]["exact_independent_v8_state_match"] is True
    with sqlite3.connect(tmp_path / "online-storage" / "online-v16.sqlite3") as db:
        assert db.execute(
            "SELECT type,name FROM sqlite_master WHERE name LIKE '%fingerprint%' "
            "ORDER BY type,name",
        ).fetchall() == [("table", "sealed_action_fingerprint_single")]
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("range_codec", ("zstd-5", "zstd-9"))
def test_online_storage_uses_selected_codec_for_every_seal(
    tmp_path: Path, range_codec: str,
) -> None:
    report = certify(
        tmp_path / f"online-storage-{range_codec}",
        pairs=20,
        identifiers="short",
        range_codec=range_codec,
    )

    assert report["range_codec"] == range_codec
    assert report["arms"]["v10"]["range_codec"] == range_codec
    assert report["range_block_version"] == 6
    profile_names = {
        name
        for stage in report["stages"].values()
        for name in stage["profile_stages"]
    }
    assert f"compression.{range_codec}" in profile_names
    assert f"decompression.{range_codec}" in profile_names
    for arm in ("v15", "v16"):
        with sqlite3.connect(
            tmp_path / f"online-storage-{range_codec}" / f"online-{arm}.sqlite3",
        ) as db:
            assert db.execute(
                "SELECT DISTINCT codec FROM sealed_blocks ORDER BY codec",
            ).fetchall() == [(range_codec,)]


@pytest.mark.parametrize(
    ("workload", "actions", "fills"),
    [
        ("matched", 16, 8),
        ("resting", 8, 0),
        ("cancel", 16, 0),
        ("multi", 16, 8),
        ("mixed", 14, 4),
    ],
)
def test_online_workload_shapes_recover_exactly(
    tmp_path: Path, workload: str, actions: int, fills: int,
) -> None:
    report = certify(
        tmp_path / f"online-{workload}",
        pairs=8,
        identifiers="short",
        range_codec="zstd-5",
        workload=workload,
        arm_names=("v14",),
    )

    assert report["workload"]["scenario"] == workload
    assert report["workload"]["durable_actions"] == actions
    assert report["workload"]["fills"] == fills
    assert report["arms"]["v14"]["workload_scenario"] == workload
    assert report["arms"]["v14"]["exact_independent_v8_state_match"] is True
    assert report["arms"]["v14"]["exact_raw_evidence_match"] is True
    latency = report["arms"]["v14"]["group_commit_latency_ms"]
    assert latency["samples"] > 0
    assert latency["p50"] <= latency["p95"] <= latency["p99"]


def test_online_latency_percentiles_use_nearest_rank() -> None:
    assert _nearest_rank([4, 1, 3, 2], 0.50) == 2
    assert _nearest_rank([4, 1, 3, 2], 0.95) == 4


def test_million_actions_require_all_storage_arms_before_workdir_creation(
    tmp_path: Path,
) -> None:
    root = tmp_path / "cancel-million-subset"
    with pytest.raises(ValueError, match="requires every storage arm"):
        certify(
            root,
            pairs=500_000,
            identifiers="short",
            workload="cancel",
            arm_names=("v14",),
        )
    assert not root.exists()


def test_trade_suffix_limit_preserves_small_schedule_and_whole_groups() -> None:
    for workload in ("matched", "multi"):
        assert certification._seal_pair_limit(50_000, workload) == 10_000
        cap = certification._seal_pair_limit(500_000, workload)
        assert cap < 100_000
        assert 2 * cap % certification.MAX_GROUP_ACTIONS == 0
    assert certification._seal_pair_limit(1_000_000, "resting") == 200_000


def test_lab_skip_requires_matching_v8_head_and_absent_marker(tmp_path: Path) -> None:
    assert not certification._reference_skipped_checkpoint(tmp_path)
    source = tmp_path / "v8.sqlite3"
    with sqlite3.connect(source) as db:
        db.execute("CREATE TABLE runs(run_id,head_sequence,head_hash)")
        db.execute("CREATE TABLE timeline(run_id,event_type)")
        db.execute("INSERT INTO runs VALUES(?,7,?)", (certification.RUN_ID, b"test"))
    db.close()
    reference = {
        "head_sequence": 7, "source_head_hash": b"test".hex(),
        "checkpoint_skipped": "state_exceeds_budget",
    }
    evidence = tmp_path / "generate-v8.json"
    evidence.write_text(json.dumps({"result": reference}), encoding="utf8")
    before = source.read_bytes()
    assert certification._reference_skipped_checkpoint(tmp_path)
    assert source.read_bytes() == before
    evidence.write_text(json.dumps({"result": dict(reference, head_sequence=8)}))
    with pytest.raises(RuntimeError, match="skip evidence"):
        certification._reference_skipped_checkpoint(tmp_path)
    evidence.write_text(json.dumps({"result": reference}))
    with sqlite3.connect(source) as db:
        db.execute("INSERT INTO timeline VALUES(?, 'checkpoint_created')", (certification.RUN_ID,))
    db.close()
    with pytest.raises(RuntimeError, match="skip evidence"):
        certification._reference_skipped_checkpoint(tmp_path)



def test_lab_skips_due_automatic_checkpoint_when_v8_has_no_marker(
    tmp_path: Path,
) -> None:
    from unittest.mock import patch

    layout = "lab-reservation-history-v1"
    pairs = 576  # mixed exceeds the 1,000-event automatic checkpoint interval
    with patch.object(
        certification.RunManager, "checkpoint_run",
        side_effect=certification.CheckpointSizeBudgetError("test reference budget"),
    ):
        ref = certification._generate_reference(tmp_path / "v8.sqlite3", pairs, "long", "mixed")
    assert ref["checkpoint_skipped"] == "state_exceeds_budget"
    (tmp_path / "generate-v8.json").write_text(json.dumps({"result": ref}))
    arm = certification._run_online_arm(
        tmp_path, pairs, "long", version=certification.K_WAY_SINGLE_RUN_VERSION,
        omit_locator_run_id=False, kway_locator_fanout=4,
        workload="mixed", range_codec="zstd-5", checkpoint_layout=layout,
    )
    assert arm["checkpoint_skipped"] == "reference_exceeds_budget"
    assert arm["head_sequence"] == ref["head_sequence"]
    assert arm["source_head_hash"] == ref["source_head_hash"]
    (tmp_path / "online-v14.json").write_text(json.dumps({"result": arm}))
    result = certification._verify_reference(
        tmp_path, pairs, "long", ("v14",), checkpoint_layout=layout,
    )
    assert result["verified"] and result["arms"]["v14"]["exact_raw_evidence_match"]

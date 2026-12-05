import subprocess
import sys
from pathlib import Path

import pytest

import marketworld.benchmarks.online_storage_certification_request as request_module
from marketworld.benchmarks.online_storage_certification_request import (
    CertificationRequest,
    ValidatedScreenRun,
    parse_request,
    validate_screen_run,
)


def test_parse_million_action_request_and_marker_overrides() -> None:
    request = parse_request(
        pairs="500000",
        certification_mode="all-arms",
        workload="matched",
        screen_run_id="12345",
        marker_text=(
            "MW_ONLINE_STORAGE_PAIRS=571429\n"
            "MW_ONLINE_STORAGE_MODE=finalist-pair\n"
            "MW_ONLINE_STORAGE_WORKLOAD=mixed\n"
            "MW_ONLINE_STORAGE_SCREEN_RUN=67890\n"
        ),
    )

    assert request == CertificationRequest(
        pairs=571429,
        certification_mode="finalist-pair",
        workload="mixed",
        screen_run_id="67890",
    )


@pytest.mark.parametrize(
    ("pairs", "workload"),
    [("499999", "matched"), ("999999", "resting"), ("571428", "mixed")],
)
def test_parse_rejects_sub_million_workloads(pairs: str, workload: str) -> None:
    with pytest.raises(ValueError, match="only .* actions"):
        parse_request(
            pairs=pairs,
            certification_mode="finalist-pair",
            workload=workload,
            screen_run_id="12345",
        )


@pytest.mark.parametrize(
    "marker",
    [
        "MW_ONLINE_STORAGE_UNKNOWN=value",
        "  MW_ONLINE_STORAGE_UNKNOWN=value",
        "MW_ONLINE_STORAGE_MODE\n",
        "MW_ONLINE_STORAGE_MODE=all-arms\nMW_ONLINE_STORAGE_MODE=finalist-pair",
        "MW_ONLINE_STORAGE_PAIRS=500000\nMW_ONLINE_STORAGE_PAIRS=500001",
    ],
)
def test_parse_rejects_unknown_malformed_and_duplicate_marker_entries(marker: str) -> None:
    with pytest.raises(ValueError):
        parse_request(
            pairs="500000",
            certification_mode="all-arms",
            workload="matched",
            screen_run_id="12345",
            marker_text=marker,
        )


def test_parse_requires_successful_screen_run_identifier() -> None:
    with pytest.raises(ValueError, match="screen run ID"):
        parse_request(
            pairs="500000",
            certification_mode="finalist-pair",
            workload="matched",
            screen_run_id="",
        )


def test_preflight_cli_exports_validated_screen_id_and_commit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    output = tmp_path / "github-output.txt"
    marker = tmp_path / "unused-marker.txt"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "online-storage-certification-request",
            "--pairs", "500000",
            "--mode", "finalist-pair",
            "--workload", "matched",
            "--screen-run-id", "12345",
            "--marker", str(marker),
            "--output", str(output),
        ],
    )
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("GITHUB_REPOSITORY", "111ignore6/marketworld")
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")
    monkeypatch.setenv("GITHUB_SHA", "current-sha")
    monkeypatch.setenv("GITHUB_REF_NAME", "work/next-stage-observatory")
    monkeypatch.setattr(
        request_module,
        "validate_screen_run",
        lambda *_args, **_kwargs: ValidatedScreenRun(
            run_id="12345",
            screen_sha="screen-sha",
            current_sha="current-sha",
        ),
    )

    request_module.main()

    assert output.read_text(encoding="utf-8").splitlines() == [
        "pairs=500000",
        "certification_mode=finalist-pair",
        "workload=matched",
        "screen_run_id=12345",
        "screen_commit_sha=screen-sha",
    ]


def test_assert_screen_code_unchanged_protects_benchmark_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    diff_command: list[str] = []

    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if command[1] == "rev-parse":
            return subprocess.CompletedProcess(command, 0, stdout="current-sha\n", stderr="")
        if command[1] == "status":
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        if command[1] == "cat-file":
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        if command[1] == "diff":
            diff_command.extend(command)
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(request_module.subprocess, "run", fake_run)

    request_module._assert_screen_code_unchanged(
        screen_sha="screen-sha", current_sha="current-sha", repository_root=tmp_path,
    )

    assert "src/marketworld" in diff_command
    assert "native" in diff_command
    assert request_module.SCREEN_WORKFLOW_PATH in diff_command
    assert ".github/workflows/online-storage-certification.yml" in diff_command
    assert "pyproject.toml" in diff_command
    assert not any(argument.startswith(":!") for argument in diff_command)


def test_assert_screen_code_unchanged_rejects_legacy_screen_without_preflight(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if command[1] == "rev-parse":
            return subprocess.CompletedProcess(command, 0, stdout="current-sha\n", stderr="")
        if command[1] == "status":
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        if command[1] == "cat-file":
            return subprocess.CompletedProcess(command, 1, stdout="", stderr="missing")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(request_module.subprocess, "run", fake_run)

    with pytest.raises(ValueError, match="predates the certification preflight"):
        request_module._assert_screen_code_unchanged(
            screen_sha="legacy-sha", current_sha="current-sha", repository_root=tmp_path,
        )


@pytest.mark.parametrize(
    ("head_sha", "working_tree", "message"),
    [
        ("other-sha", "", "exact clean GitHub source commit"),
        ("current-sha", " M src/marketworld/storage/store.py", "uncommitted measurement"),
    ],
)
def test_assert_screen_code_unchanged_rejects_dirty_or_wrong_checkout(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    head_sha: str, working_tree: str, message: str,
) -> None:
    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        output = head_sha if command[1] == "rev-parse" else working_tree
        return subprocess.CompletedProcess(command, 0, stdout=output, stderr="")

    monkeypatch.setattr(request_module.subprocess, "run", fake_run)

    with pytest.raises(ValueError, match=message):
        request_module._assert_screen_code_unchanged(
            screen_sha="screen-sha", current_sha="current-sha", repository_root=tmp_path,
        )


@pytest.mark.parametrize(
    "changed_path",
    [
        "src/marketworld/scenarios/market.py",
        "src/marketworld/benchmarks/online_storage_certification.py",
        "src/marketworld/benchmarks/online_storage_certification_request.py",
        "native/block-kernel/src/lib.rs",
        ".github/workflows/online-storage-certification.yml",
    ],
)
def test_assert_screen_code_unchanged_rejects_measurement_source_diffs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    changed_path: str,
) -> None:
    def fake_run(command: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if command[1] == "rev-parse":
            return subprocess.CompletedProcess(command, 0, stdout="current-sha\n", stderr="")
        if command[1] == "status":
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        output = (
            f"{changed_path}\n" if command[1] == "diff" else ""
        )
        return subprocess.CompletedProcess(command, 0, stdout=output, stderr="")

    monkeypatch.setattr(request_module.subprocess, "run", fake_run)

    with pytest.raises(ValueError, match="market, simulation, benchmark"):
        request_module._assert_screen_code_unchanged(
            screen_sha="screen-sha", current_sha="current-sha", repository_root=tmp_path,
        )


def test_validate_screen_run_checks_workflow_identity_and_source_ancestry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    request = CertificationRequest(500000, "finalist-pair", "matched", "12345")
    responses = iter(
        [
            {
                "workflow_id": 7,
                "name": "online-storage-workload-screen",
                "event": "push",
                "head_branch": "work/next-stage-observatory",
                "status": "completed",
                "conclusion": "success",
                "head_sha": "screen-sha",
            },
            {"id": 7, "path": request_module.SCREEN_WORKFLOW_PATH},
            {"status": "ahead"},
        ]
    )
    urls: list[str] = []
    code_checks: list[tuple[str, str]] = []

    def fake_github_json(url: str, token: str) -> dict[str, object]:
        urls.append(url)
        assert token == "test-token"
        return next(responses)

    def fake_code_check(
        *, screen_sha: str, current_sha: str, repository_root: Path,
    ) -> None:
        code_checks.append((screen_sha, current_sha))
        assert repository_root == tmp_path

    monkeypatch.setattr(request_module, "_github_json", fake_github_json)
    monkeypatch.setattr(request_module, "_assert_screen_code_unchanged", fake_code_check)

    proof = validate_screen_run(
        request,
        repository="111ignore6/marketworld",
        token="test-token",
        current_sha="current-sha",
        current_branch="work/next-stage-observatory",
        repository_root=tmp_path,
    )

    assert urls == [
        "https://api.github.com/repos/111ignore6/marketworld/actions/runs/12345",
        "https://api.github.com/repos/111ignore6/marketworld/actions/workflows/"
        "online-storage-workload-screen.yml",
        "https://api.github.com/repos/111ignore6/marketworld/compare/"
        "screen-sha...current-sha",
    ]
    assert code_checks == [("screen-sha", "current-sha")]
    assert isinstance(proof, ValidatedScreenRun)
    assert proof.run_id == request.screen_run_id
    assert proof.screen_sha == "screen-sha"
    assert proof.current_sha == "current-sha"


def test_validate_screen_run_rejects_screen_from_another_branch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    request = CertificationRequest(500000, "finalist-pair", "matched", "12345")
    responses = iter(
        [
            {
                "workflow_id": 7,
                "name": "online-storage-workload-screen",
                "event": "push",
                "head_branch": "work/storage-next",
                "status": "completed",
                "conclusion": "success",
                "head_sha": "screen-sha",
            },
            {"id": 7, "path": request_module.SCREEN_WORKFLOW_PATH},
        ]
    )
    monkeypatch.setattr(request_module, "_github_json", lambda *_args: next(responses))
    monkeypatch.setattr(
        request_module,
        "_assert_screen_code_unchanged",
        lambda **_kwargs: pytest.fail("cross-branch screen must be rejected first"),
    )

    with pytest.raises(ValueError, match="successful full push-triggered"):
        validate_screen_run(
            request,
            repository="111ignore6/marketworld",
            token="test-token",
            current_sha="current-sha",
            current_branch="work/next-stage-observatory",
            repository_root=tmp_path,
        )


@pytest.mark.parametrize(
    ("workflow", "run"),
    [
        ({"id": 7, "path": "other.yml"}, {"workflow_id": 7}),
        (
            {"id": 7, "path": request_module.SCREEN_WORKFLOW_PATH},
            {"workflow_id": 8},
        ),
    ],
)
def test_validate_screen_run_rejects_wrong_workflow(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
    workflow: dict[str, object], run: dict[str, object],
) -> None:
    request = CertificationRequest(500000, "finalist-pair", "matched", "12345")
    valid_run = {
        "workflow_id": 7,
        "name": "online-storage-workload-screen",
        "event": "push",
        "head_branch": "work/storage-next",
        "status": "completed",
        "conclusion": "success",
        "head_sha": "screen-sha",
        **run,
    }
    responses = iter([valid_run, workflow])
    monkeypatch.setattr(
        request_module,
        "_github_json",
        lambda *_args: next(responses),
    )
    monkeypatch.setattr(
        request_module,
        "_assert_screen_code_unchanged",
        lambda **_kwargs: pytest.fail("wrong workflow must be rejected first"),
    )

    with pytest.raises(ValueError, match="successful full push-triggered"):
        validate_screen_run(
            request,
            repository="111ignore6/marketworld",
            token="test-token",
            current_sha="current-sha",
            current_branch="work/next-stage-observatory",
            repository_root=tmp_path,
        )


def test_validate_screen_run_rejects_focused_dispatch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    request = CertificationRequest(500000, "finalist-pair", "matched", "12345")
    responses = iter(
        [
            {
                "workflow_id": 7,
                "name": "online-storage-workload-screen",
                "event": "workflow_dispatch",
                "head_branch": "work/next-stage-observatory",
                "status": "completed",
                "conclusion": "success",
                "head_sha": "screen-sha",
            },
            {"id": 7, "path": request_module.SCREEN_WORKFLOW_PATH},
        ]
    )
    monkeypatch.setattr(
        request_module,
        "_github_json",
        lambda *_args: next(responses),
    )
    monkeypatch.setattr(
        request_module,
        "_assert_screen_code_unchanged",
        lambda **_kwargs: pytest.fail("focused dispatch must be rejected first"),
    )

    with pytest.raises(ValueError, match="successful full push-triggered"):
        validate_screen_run(
            request,
            repository="111ignore6/marketworld",
            token="test-token",
            current_sha="current-sha",
            current_branch="work/next-stage-observatory",
            repository_root=tmp_path,
        )

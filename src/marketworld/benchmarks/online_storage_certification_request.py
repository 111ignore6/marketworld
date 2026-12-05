"""Validate and trace requests for the million-action storage workflow."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from marketworld.benchmarks.online_storage_certification import _workload_totals

CertificationMode = Literal["all-arms", "finalist-pair"]
WORKLOADS = ("matched", "resting", "cancel", "multi", "mixed")
MARKER_KEYS = {
    "MW_ONLINE_STORAGE_PAIRS": "pairs",
    "MW_ONLINE_STORAGE_MODE": "certification_mode",
    "MW_ONLINE_STORAGE_WORKLOAD": "workload",
    "MW_ONLINE_STORAGE_SCREEN_RUN": "screen_run_id",
}
SCREEN_WORKFLOW_PATH = ".github/workflows/online-storage-workload-screen.yml"
REQUEST_RUNNER_PATH = "src/marketworld/benchmarks/online_storage_certification_request.py"
PROTECTED_SCREEN_PATHS = (
    "src/marketworld", "native", SCREEN_WORKFLOW_PATH,
    ".github/workflows/online-storage-certification.yml", "pyproject.toml",
)


@dataclass(frozen=True)
class CertificationRequest:
    pairs: int
    certification_mode: CertificationMode
    workload: str
    screen_run_id: str


@dataclass(frozen=True)
class ValidatedScreenRun:
    run_id: str
    screen_sha: str
    current_sha: str


def parse_request(
    *, pairs: str, certification_mode: str, workload: str, screen_run_id: str,
    marker_text: str | None = None,
) -> CertificationRequest:
    """Parse request defaults/marker values and reject ambiguous inputs."""
    values = {
        "pairs": pairs,
        "certification_mode": certification_mode,
        "workload": workload,
        "screen_run_id": screen_run_id,
    }
    seen: set[str] = set()
    if marker_text is not None:
        for line_number, line in enumerate(marker_text.splitlines(), start=1):
            line = line.strip()
            if not line or line.startswith("#") or not line.startswith("MW_ONLINE_STORAGE_"):
                continue
            if "=" not in line:
                raise ValueError(f"malformed online storage marker at line {line_number}")
            key, value = line.split("=", maxsplit=1)
            target = MARKER_KEYS.get(key.strip())
            if target is None:
                raise ValueError(f"unknown online storage marker key: {key.strip()}")
            if target in seen:
                raise ValueError(f"duplicate online storage marker key: {key.strip()}")
            seen.add(target)
            values[target] = value.strip()

    if not values["pairs"].isascii() or not values["pairs"].isdigit():
        raise ValueError("certification pairs must be an ASCII integer")
    try:
        pair_count = int(values["pairs"])
    except ValueError as exc:
        raise ValueError("certification pairs must be an integer") from exc
    if not 1 <= pair_count <= 1_000_000:
        raise ValueError("certification pairs must be in 1..1000000")
    selected_mode = values["certification_mode"]
    if selected_mode not in ("all-arms", "finalist-pair"):
        raise ValueError("invalid online storage certification mode")
    selected_workload = values["workload"]
    if selected_workload not in WORKLOADS:
        raise ValueError("invalid online storage workload")
    actions, _fills = _workload_totals(pair_count, selected_workload)
    if actions < 1_000_000:
        raise ValueError(
            f"million-action certification requested but workload has only {actions} actions"
        )
    screen_run_id = values["screen_run_id"]
    if not screen_run_id.isascii() or not screen_run_id.isdigit() or int(screen_run_id) <= 0:
        raise ValueError("million certification requires a successful complete 100k screen run ID")
    return CertificationRequest(
        pair_count,
        selected_mode,  # type: ignore[arg-type]
        selected_workload,
        screen_run_id,
    )


def _github_json(url: str, token: str) -> dict[str, object]:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        result = json.load(response)
    if not isinstance(result, dict):
        raise ValueError("GitHub API returned an invalid object")
    return result


def _assert_screen_code_unchanged(
    *, screen_sha: str, current_sha: str, repository_root: Path,
) -> None:
    current_head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repository_root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if current_head != current_sha:
        raise ValueError("certification must use the exact clean GitHub source commit")
    working_tree = subprocess.run(
        [
            "git", "status", "--porcelain", "--untracked-files=all", "--",
            *PROTECTED_SCREEN_PATHS,
        ],
        cwd=repository_root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    if working_tree:
        raise ValueError(
            "certification source tree has uncommitted measurement or workflow changes"
        )
    subprocess.run(
        ["git", "fetch", "--no-tags", "--depth=1", "origin", screen_sha],
        cwd=repository_root,
        check=True,
    )
    request_module_in_screen = subprocess.run(
        ["git", "cat-file", "-e", f"{screen_sha}:{REQUEST_RUNNER_PATH}"],
        cwd=repository_root,
        check=False,
        capture_output=True,
        text=True,
    ).returncode == 0
    if not request_module_in_screen:
        raise ValueError(
            "the 100k screen predates the certification preflight; rerun the full "
            "screen after committing the current source"
        )
    changed = subprocess.run(
        [
            "git", "diff", "--name-only", screen_sha, current_sha, "--",
            *PROTECTED_SCREEN_PATHS,
        ],
        cwd=repository_root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    if changed:
        raise ValueError(
            "market, simulation, benchmark, storage, native or dependency code changed after "
            f"the 100k run: {', '.join(changed)}"
        )


def validate_screen_run(
    request: CertificationRequest, *, repository: str, token: str,
    current_sha: str, current_branch: str, repository_root: Path,
) -> ValidatedScreenRun:
    """Require a complete successful push screen using the same benchmark code."""
    if not current_branch:
        raise ValueError("certification source branch is unavailable")
    api = f"https://api.github.com/repos/{repository}"
    run = _github_json(f"{api}/actions/runs/{request.screen_run_id}", token)
    workflow = _github_json(
        f"{api}/actions/workflows/online-storage-workload-screen.yml", token,
    )
    if (
        workflow.get("path") != SCREEN_WORKFLOW_PATH
        or run.get("workflow_id") != workflow.get("id")
        or run.get("name") != "online-storage-workload-screen"
        # workflow_dispatch intentionally runs only the focused long/resting
        # attribution slice. Only the push path runs all 80 report cells and
        # the summary job whose validator rejects an incomplete matrix.
        or run.get("event") != "push"
        or run.get("head_branch") != current_branch
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
    ):
        raise ValueError(
            "referenced 100k run is not the successful full push-triggered "
            "workload-screen workflow"
        )
    screen_sha = run.get("head_sha")
    if not isinstance(screen_sha, str) or not screen_sha:
        raise ValueError("the 100k screen has no source commit")
    comparison = _github_json(
        f"{api}/compare/{screen_sha}...{current_sha}", token,
    )
    if comparison.get("status") not in {"ahead", "identical"}:
        raise ValueError("the 100k screen is not an ancestor of the current certification code")
    _assert_screen_code_unchanged(
        screen_sha=screen_sha, current_sha=current_sha,
        repository_root=repository_root,
    )
    return ValidatedScreenRun(
        run_id=request.screen_run_id,
        screen_sha=screen_sha,
        current_sha=current_sha,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", required=True)
    parser.add_argument("--mode", choices=("all-arms", "finalist-pair"), required=True)
    parser.add_argument("--workload", choices=WORKLOADS, required=True)
    parser.add_argument("--screen-run-id", default="")
    parser.add_argument("--marker", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    marker_text = (
        args.marker.read_text(encoding="utf-8")
        if os.environ.get("GITHUB_EVENT_NAME") == "push" else None
    )
    resolved = parse_request(
        pairs=args.pairs, certification_mode=args.mode,
        workload=args.workload, screen_run_id=args.screen_run_id,
        marker_text=marker_text,
    )
    proof = validate_screen_run(
        resolved,
        repository=os.environ["GITHUB_REPOSITORY"],
        token=os.environ["GITHUB_TOKEN"],
        current_sha=os.environ["GITHUB_SHA"],
        current_branch=os.environ["GITHUB_REF_NAME"],
        repository_root=Path.cwd(),
    )
    with args.output.open("a", encoding="utf-8") as output:
        print(f"pairs={resolved.pairs}", file=output)
        print(f"certification_mode={resolved.certification_mode}", file=output)
        print(f"workload={resolved.workload}", file=output)
        print(f"screen_run_id={resolved.screen_run_id}", file=output)
        print(f"screen_commit_sha={proof.screen_sha}", file=output)


if __name__ == "__main__":
    main()

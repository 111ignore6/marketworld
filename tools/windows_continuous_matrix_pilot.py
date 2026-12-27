"""Operator-only bounded Windows continuous-v3 engineering pilot, never a formal holdout."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any, Final

from marketworld.scenarios.baseline_matrix import SCENARIOS, STRATEGIES, plan_baseline_matrix
from marketworld.scenarios.economic_matrix_dispatch import (
    MatrixPlan,
    _canonical,
    _commitment,
    _hash_file,
    aggregate_matrix,
    load_matrix_plan,
)

# Public engineering constants, NOT a secret leaderboard holdout or evidence of
# cross-seed robustness. The assembled plan (including all absolute paths and
# per-pair seeds) remains in the operator-private directory.
ENGINEERING_SEED: Final = 7
POLICY_ROOT: Final = 789
GROUPS: Final = (
    ("normal", "speculation"),
    ("supply_crisis", "information_noise"),
    ("transition",),
)
PLAN_SETTINGS: Final = {
    "background_group_traders": 16, "maker_depth_multiplier": 1,
    "maker_policy": "inventory-v1", "liquidity_profile": "notional-v1",
    "history_mode": "continuous-v1", "enable_public_sentiment": True,
    "compact_terminal_storage": True, "range_codec": "zstd-9",
    "decision_timeout_seconds": 10, "max_wall_seconds": 180,
    "max_rss_mib": 1024, "max_workspace_mib": 1024,
}
DIMENSIONS: Final = (
    "economic_return", "risk", "liquidity", "cross_scenario_robustness", "operational_reliability",
)
STATUSES: Final = ("scored", "unscored", "failed", "missing", "invalid_evidence")
MAX_PUBLIC_BYTES: Final = 8 * 1024 * 1024


@dataclass(frozen=True)
class Launch:
    returncode: int | None
    timed_out: bool
    cleanup_verified: bool
    started: bool
    wall_seconds: float


def _read(path: Path) -> dict[str, Any]:
    with path.open("rb") as stream:
        raw = stream.read(MAX_PUBLIC_BYTES + 1)
    if len(raw) > MAX_PUBLIC_BYTES:
        raise ValueError("pilot JSON exceeds byte budget")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("invalid pilot JSON object")
    return value


def _write(path: Path, value: object) -> None:
    with path.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def _launch(command: list[str], env: dict[str, str], timeout: int) -> Launch:
    """Bound each subprocess; never print command arguments or raw child output."""
    start = time.monotonic()
    try:
        process = subprocess.Popen(
            command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, shell=False,
        )
    except OSError:
        return Launch(None, False, True, False, time.monotonic() - start)
    try:
        code = process.wait(timeout=timeout)
        return Launch(code, False, True, True, time.monotonic() - start)
    except subprocess.TimeoutExpired:
        # The real pilot is Windows-only. Kill the complete worker tree before
        # considering any partial evidence or launching another group. A failed
        # cleanup is not a pass and prevents further worker/aggregate launches.
        cleanup = False
        try:
            taskkill = Path(env["SystemRoot"]) / "System32" / "taskkill.exe"
            killed = subprocess.run(
                [str(taskkill), "/T", "/F", "/PID", str(process.pid)],
                env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, timeout=15, check=False,
            )
            cleanup = killed.returncode == 0
        except (OSError, KeyError, subprocess.TimeoutExpired):
            pass
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            cleanup = False
            try:
                process.kill()
                process.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        return Launch(process.poll(), True, cleanup, True, time.monotonic() - start)


def _planner_command(entry: list[str], entrant: Path, runtime: Path, output: Path) -> list[str]:
    return [
        *entry, "marketworld.scenarios.baseline_matrix",
        "--world-seeds", str(ENGINEERING_SEED), "--policy-seed-root", str(POLICY_ROOT),
        "--entrant-script", str(entrant), "--interpreter", str(runtime),
        "--firms", "5", "--background-traders", "10", "--trading-days", "30",
        "--maker-policy", "inventory-v1", "--liquidity-profile", "notional-v1",
        "--history-mode", "continuous-v1", "--output", str(output),
    ]


def _expected_policy_seed(scenario: str) -> int:
    payload = f"economic-baseline-policy-v1:{POLICY_ROOT}:{scenario}:0".encode()
    return int.from_bytes(sha256(payload).digest()[:16], "big")


def _commit_pilot_plan(draft_path: Path, plan_path: Path, entrant: Path) -> MatrixPlan:
    draft = _read(draft_path)
    # First admit the real planner's output. Then commit the explicit pilot
    # group/codec/budget policy BEFORE any dispatch; never mutate a pinned plan.
    original = load_matrix_plan(draft_path, draft["plan_sha256"])
    if (
        draft["plan_version"] != 3 or original.paired_seed_count != 1
        or len(original.trials) != 35 or original.artifact != entrant.resolve(strict=True)
        or original.settings["history_mode"] != "continuous-v1"
        or original.settings["liquidity_profile"] != "notional-v1"
        or original.settings["maker_policy"] != "inventory-v1"
        or any(
            t["world_config"]["firms"] != 5 or t["world_config"]["background_traders"] != 10
            or t["world_config"]["trading_days"] != 30
            or t["world_config"]["seed"] != ENGINEERING_SEED
            or t["policy_seed"] != _expected_policy_seed(t["world_config"]["scenario"])
            for t in original.trials
        )
    ):
        raise ValueError("unexpected pilot plan profile")
    draft["trial_settings"] = dict(PLAN_SETTINGS)
    draft["plan_sha256"] = sha256(_canonical({
        key: value for key, value in draft.items() if key != "plan_sha256"
    })).hexdigest()
    _write(plan_path, draft)
    return load_matrix_plan(plan_path, draft["plan_sha256"])


def _selected(plan: MatrixPlan, scenarios: tuple[str, ...]) -> list[str]:
    return [row["trial_id"] for row in plan.trials
            if row["world_config"]["scenario"] in scenarios]


def _dispatch_command(
    entry: list[str], plan_path: Path, plan: MatrixPlan, root: Path, scenarios: tuple[str, ...],
) -> list[str]:
    chosen = _selected(plan, scenarios)
    if len(chosen) != len(scenarios) * len(STRATEGIES) or not 1 <= len(chosen) <= 14:
        raise ValueError("pilot dispatch group exceeds bound")
    command = [
        *entry, "marketworld.scenarios.economic_matrix_dispatch",
        "--plan", str(plan_path), "--expected-plan-sha256", plan.digest,
        "dispatch", "--root", str(root),
    ]
    for scenario in scenarios:
        command.extend(("--pair-id", f"{scenario}-pair-01"))
    for strategy in STRATEGIES:
        command.extend(("--strategy", strategy))
    command.extend(("--max-trials", str(len(chosen))))
    return command


def _admitted(root: Path, plan: MatrixPlan, scenarios: tuple[str, ...]) -> bool:
    try:
        return (
            not root.is_symlink()
            and _read(root / "dispatch-commitment.json") == _commitment(
                plan, _selected(plan, scenarios),
            )
            and _hash_file(root / "entrant.py", 1024 * 1024) == plan.artifact_hash
        )
    except (OSError, KeyError, TypeError, ValueError):
        return False


def _aggregate_command(
    entry: list[str], plan_path: Path, plan: MatrixPlan, roots: list[Path], output: Path,
) -> list[str]:
    command = [
        *entry, "marketworld.scenarios.economic_matrix_dispatch",
        "--plan", str(plan_path), "--expected-plan-sha256", plan.digest, "aggregate",
    ]
    for root in roots:
        command.extend(("--root", str(root)))
    command.extend(("--output", str(output)))
    return command


def _public_guard(value: Any, forbidden_paths: tuple[str, ...]) -> None:
    """Reject private report/command/path fields; never publish a raw report."""
    if isinstance(value, dict):
        for key, child in value.items():
            if key in {
                "seed", "world_seed", "policy_seed", "policy_seed_root", "world_config",
                "entrant_command", "entrant_sha256", "database_sha256", "report_sha256",
                "participant_tokens", "request_hash", "password", "private_plan",
            } or "token" in key.lower():
                raise ValueError("private field in pilot public artifact")
            _public_guard(child, forbidden_paths)
    elif isinstance(value, list):
        for child in value:
            _public_guard(child, forbidden_paths)
    elif isinstance(value, str) and any(
        path.casefold() in value.casefold() for path in forbidden_paths if path
    ):
        raise ValueError("local path in pilot public artifact")


def _validate_public(
    value: dict[str, Any], plan: MatrixPlan, admitted_ids: set[str],
    forbidden_paths: tuple[str, ...],
) -> None:
    expected_fields = {
        "report_version", "plan_sha256", "history_mode", "scope", "planned_trials",
        "claimed_trials", "counts", "claimed_counts", "matrix_complete", "trials",
        "contrasts", "dimensions",
    }
    if (
        set(value) != expected_fields or value["report_version"] != 1
        or value["plan_sha256"] != plan.digest or value["history_mode"] != "continuous-v1"
        or value["planned_trials"] != 35 or value["claimed_trials"] != len(admitted_ids)
        or not isinstance(value["trials"], list) or len(value["trials"]) != 35
    ):
        raise ValueError("invalid pilot aggregate identity")
    expected_ids = [t["trial_id"] for t in plan.trials]
    if [row["trial_id"] for row in value["trials"]] != expected_ids:
        raise ValueError("pilot result catalog differs")
    if any(
        set(row) != {"trial_id", "status"} or row["status"] not in STATUSES
        for row in value["trials"]
    ):
        raise ValueError("invalid trial result status")
    all_counts = Counter(row["status"] for row in value["trials"])
    claimed = Counter(row["status"] for row in value["trials"] if row["trial_id"] in admitted_ids)
    if (
        value["counts"] != {key: all_counts[key] for key in STATUSES}
        or value["claimed_counts"] != {key: claimed[key] for key in STATUSES}
        or value["matrix_complete"] is not (all_counts["scored"] == 35)
    ):
        raise ValueError("pilot aggregate coverage differs")
    dimensions = value["dimensions"]
    if (
        not isinstance(dimensions, dict)
        or set(dimensions) != {"version", "independent_metrics_not_composite", *DIMENSIONS}
        or dimensions["independent_metrics_not_composite"] is not True
    ):
        raise ValueError("pilot aggregate lacks five independent dimensions")
    # One engineering seed per scenario cannot supply across-seed estimates.
    for row in value["contrasts"]:
        for metric in row["metrics"].values():
            if metric["cross_seed_summary"] is not None:
                raise ValueError("single-seed pilot cannot produce cross-seed statistics")
    _public_guard(value, forbidden_paths)


def _system_environment(output: Path) -> dict[str, str]:
    env = dict(os.environ)
    system_root = os.environ["SystemRoot"]
    env["PATH"] = system_root + "\\System32;" + system_root
    env["PYTHONHOME"] = str(output / "missing-python-home")
    env["LOCALAPPDATA"] = str(output / "用户 数据")
    return env


def _safe_summary(
    plan: MatrixPlan, result: dict[str, Any], groups: list[dict[str, Any]],
    *, aggregate_completed: bool, dry_run: bool, package_sha256: str | None,
    final_launch: Launch | None = None,
) -> dict[str, Any]:
    all_scored = result["counts"]["scored"] == 35
    status = (
        "planned-only" if dry_run else
        "passed" if all_scored and aggregate_completed and all(
            group["returncode"] == 0 and not group["timed_out"] for group in groups
        ) else "incomplete"
    )
    return {
        "status": status, "scope": "engineering pilot only; not 175-trial certification",
        "plan_version": 3, "plan_sha256": plan.digest,
        "package_sha256": package_sha256,
        "firms": 5, "background_traders": 10, "historical_sessions_per_day": 1,
        "history_days": 120, "formal_windows_per_trial": 180,
        "scenarios": list(SCENARIOS), "strategies": list(STRATEGIES),
        "paired_seeds_per_scenario": 1, "planned_trials": 35,
        "committed_settings": PLAN_SETTINGS, "group_dispatches": groups,
        "aggregate_completed": aggregate_completed,
        "aggregate_process": ({
            "returncode": final_launch.returncode, "timed_out": final_launch.timed_out,
            "cleanup_verified": final_launch.cleanup_verified,
            "wall_seconds": final_launch.wall_seconds,
            "started": final_launch.started,
        } if final_launch is not None else None),
        "pilot_all_trials_scored": all_scored, "formal_benchmark_certified": False,
        "counts": result["counts"], "claimed_counts": result["claimed_counts"],
        "independent_dimensions": list(DIMENSIONS),
    }


def _dry_run(entrant: Path, private: Path, public: Path) -> None:
    draft_path, plan_path = private / "draft-plan.json", private / "private-plan.json"
    _write(draft_path, plan_baseline_matrix(
        [ENGINEERING_SEED], policy_seed_root=POLICY_ROOT, entrant_script=entrant,
        firms=5, background_traders=10, maker_policy="inventory-v1",
        liquidity_profile="notional-v1", history_mode="continuous-v1",
    ))
    plan = _commit_pilot_plan(draft_path, plan_path, entrant)
    selections = [_selected(plan, group) for group in GROUPS]
    sizes = [len(group) for group in selections]
    if sizes != [14, 14, 7] or len({item for group in selections for item in group}) != 35:
        raise ValueError("dry-run groups differ")
    empty = aggregate_matrix(plan, [])
    _validate_public(empty, plan, set(), (str(private),))
    _write(public / "aggregate.json", empty)
    _write(public / "summary.json", _safe_summary(
        plan, empty, [], aggregate_completed=False, dry_run=True, package_sha256=None,
    ))
    print("Dry-run planned 35 trials in 14/14/7 groups; zero dispatched.")


def run_pilot(app: Path, output: Path, package_sha256: str) -> int:
    private, public = output / "operator-private", output / "public"
    private.mkdir()
    public.mkdir()
    runtime = app / "runtime/python.exe"
    entrant = app / "entrants/economic_baseline.py"
    entry = [str(runtime), "-IB", "-X", "utf8", "-m"]
    env = _system_environment(output)
    draft_path, plan_path = private / "draft-plan.json", private / "private-plan.json"
    planned = _launch(_planner_command(entry, entrant, runtime, draft_path), env, 30)
    if planned.returncode != 0 or planned.timed_out or not planned.cleanup_verified:
        _write(public / "summary.json", {
            "status": "incomplete", "stage": "planner", "planned_trials": 35,
            "scored_trials": 0, "planner_returncode": planned.returncode,
            "timed_out": planned.timed_out, "cleanup_verified": planned.cleanup_verified,
            "formal_benchmark_certified": False,
        })
        return 1
    plan = _commit_pilot_plan(draft_path, plan_path, entrant)
    groups = []
    admitted_roots: list[Path] = []
    admitted_ids: set[str] = set()
    cleanup_ok = True
    forbidden = (str(private), str(output), str(app))
    for index, scenarios in enumerate(GROUPS, 1):
        root = private / f"配对 组 {index}"
        size = len(_selected(plan, scenarios))
        command = _dispatch_command(entry, plan_path, plan, root, scenarios)
        if cleanup_ok:
            launched = _launch(command, env, 1200 if size == 14 else 600)
            admitted = launched.cleanup_verified and _admitted(root, plan, scenarios)
            if admitted:
                admitted_roots.append(root)
                admitted_ids.update(_selected(plan, scenarios))
            cleanup_ok = launched.cleanup_verified
        else:
            launched = Launch(None, False, False, False, 0.0)
            admitted = False
        group_counts = None
        if admitted:
            try:
                interim = _read(root / "public-aggregate.json")
                _validate_public(interim, plan, set(_selected(plan, scenarios)), forbidden)
                group_counts = interim["claimed_counts"]
            except (OSError, KeyError, TypeError, ValueError):
                pass
        groups.append({
            "group": index, "scenarios": list(scenarios), "selected_trials": size,
            "returncode": launched.returncode, "timed_out": launched.timed_out,
            "cleanup_verified": launched.cleanup_verified, "started": launched.started,
            "wall_seconds": launched.wall_seconds, "admitted_for_replay": admitted,
            "independently_verified_group_counts": group_counts,
        })
        # Normal code 1 means a failed/unscored/invalid arm; continue other
        # groups regardless, since their independent commitments remain valid.
        print(f"Group {index}: {size} selected; process exit {launched.returncode}.", flush=True)

    aggregate_completed = False
    candidate = private / "combined-candidate.json"
    final: Launch | None = None
    if cleanup_ok and admitted_roots:
        final = _launch(_aggregate_command(
            entry, plan_path, plan, admitted_roots, candidate,
        ), env, 900)
        if final.returncode in (0, 1) and not final.timed_out:
            try:
                result = _read(candidate)
                _validate_public(result, plan, admitted_ids, forbidden)
                aggregate_completed = True
            except (OSError, KeyError, TypeError, ValueError):
                aggregate_completed = False
    if not aggregate_completed:
        # No valid final replay means no asserted scores. Truthful empty
        # aggregate keeps the entire planned denominator visible, while group
        # process/admission metadata remains separately in summary.
        result = aggregate_matrix(plan, [])
        _validate_public(result, plan, set(), forbidden)
    _write(public / "aggregate.json", result)
    summary = _safe_summary(
        plan, result, groups, aggregate_completed=aggregate_completed,
        dry_run=False, package_sha256=package_sha256, final_launch=final,
    )
    _public_guard(summary, forbidden)
    _write(public / "summary.json", summary)
    print(json.dumps({"status": summary["status"], "counts": result["counts"]}))
    return 0 if summary["status"] == "passed" else 1


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--package-sha256")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--entrant-script", type=Path)
    args = parser.parse_args()
    if args.dry_run:
        if args.entrant_script is None:
            parser.error("dry-run requires --entrant-script")
    elif (
        os.name != "nt" or args.app is None or not isinstance(args.package_sha256, str)
        or re.fullmatch(r"[0-9a-f]{64}", args.package_sha256) is None
    ):
        parser.error("actual pilot requires Windows app and exact package SHA256")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    try:
        if args.dry_run:
            private, public = output / "operator-private", output / "public"
            private.mkdir()
            public.mkdir()
            _dry_run(args.entrant_script.resolve(strict=True), private, public)
        else:
            raise SystemExit(run_pilot(
                args.app.resolve(strict=True), output, args.package_sha256,
            ))
    except Exception:  # noqa: BLE001 - no raw private path/command traceback in CI
        public = output / "public"
        public.mkdir(exist_ok=True)
        if not (public / "summary.json").exists():
            _write(public / "summary.json", {
                "status": "incomplete", "stage": "operator_pilot",
                "formal_benchmark_certified": False,
            })
        print("Pilot did not complete; inspect only public summary.", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()

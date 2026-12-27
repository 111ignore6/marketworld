"""Phase4.1 five-shard engineering benchmark; no formal holdout or ranking."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import subprocess
import sys
import time
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any, Final

from marketworld.evaluation.economic_dimensions import economic_dimensions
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
ENGINEERING_SEEDS: Final = (7, 19, 42, 103, 271)
POLICY_ROOT: Final = 789
GROUPS: Final = ((1, 2), (3, 4), (5,))
PLAN_SETTINGS: Final = {
    "background_group_traders": 64, "maker_depth_multiplier": 1,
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
SOURCE_RE: Final = re.compile(r"[0-9a-f]{40}")
DIGEST_RE: Final = re.compile(r"[0-9a-f]{64}")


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


def make_plan(entrant: Path, runtime: str, private: Path) -> MatrixPlan:
    draft = plan_baseline_matrix(
        ENGINEERING_SEEDS, policy_seed_root=POLICY_ROOT, entrant_script=entrant,
        interpreter=str(Path(runtime).resolve()), firms=20, background_traders=100, trading_days=30,
        maker_policy="inventory-v1", liquidity_profile="notional-v1",
        history_mode="continuous-v1",
    )
    draft["trial_settings"] = dict(PLAN_SETTINGS)
    draft["plan_sha256"] = sha256(_canonical({
        key: value for key, value in draft.items() if key != "plan_sha256"
    })).hexdigest()
    path = private / "private-plan.json"
    _write(path, draft)
    plan = load_matrix_plan(path, draft["plan_sha256"])
    if len(plan.trials) != 175 or plan.paired_seed_count != 5 or draft["plan_version"] != 3:
        raise ValueError("unexpected Phase4.1 plan")
    return plan


def portable_commitment(plan: MatrixPlan, source_sha: str, package_sha: str) -> str:
    """Normalize only verified local interpreter and script path positions."""
    rows = []
    for trial in plan.trials:
        row = dict(trial)
        command = row["entrant_command"]
        row["entrant_command"] = ["<portable-runtime>", *command[1:3],
                                  "<packaged-entrant>", *command[4:]]
        rows.append(row)
    return sha256(_canonical({
        "commitment_version": 1, "plan_version": 3, "source_sha256": source_sha,
        "package_sha256": package_sha, "entrant_sha256": plan.artifact_hash,
        "trial_settings": plan.settings, "trials": rows,
    })).hexdigest()


def pairs_for(scenario: str, group: int) -> tuple[str, ...]:
    return tuple(f"{scenario}-pair-{index:02d}" for index in GROUPS[group])


def _selected(plan: MatrixPlan, pairs: tuple[str, ...]) -> list[str]:
    return [row["trial_id"] for row in plan.trials if row["pair_id"] in pairs]


def _dispatch_command(
    entry: list[str], plan_path: Path, plan: MatrixPlan, root: Path, pairs: tuple[str, ...],
) -> list[str]:
    chosen = _selected(plan, pairs)
    if len(chosen) not in (7, 14):
        raise ValueError("dispatch group exceeds bound")
    command = [
        *entry, "marketworld.scenarios.economic_matrix_dispatch",
        "--plan", str(plan_path), "--expected-plan-sha256", plan.digest,
        "dispatch", "--root", str(root),
    ]
    for pair in pairs:
        command.extend(("--pair-id", pair))
    for strategy in STRATEGIES:
        command.extend(("--strategy", strategy))
    command.extend(("--max-trials", str(len(chosen))))
    return command


def _admitted(root: Path, plan: MatrixPlan, pairs: tuple[str, ...]) -> bool:
    try:
        return (
            not root.is_symlink()
            and _read(root / "dispatch-commitment.json") == _commitment(
                plan, _selected(plan, pairs),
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


def _counts(ids, statuses):
    actual = Counter(statuses[key] for key in ids)
    return {key: actual[key] for key in STATUSES}


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _validate_public(value, plan, scenario, claimed_ids, forbidden_paths=()):
    """Validate the public projection, not an assertion of remote raw-DB replay."""
    empty = aggregate_matrix(plan, [])
    known = [row["trial_id"] for row in plan.trials]
    allowed = set(_selected(plan, tuple(f"{scenario}-pair-{i:02d}" for i in range(1, 6))))
    if (
        set(value) != set(empty) or value["report_version"] != 1
        or value["history_mode"] != "continuous-v1" or value["scope"] != empty["scope"]
        or value["planned_trials"] != 175 or value["matrix_complete"] is not False
        or not DIGEST_RE.fullmatch(value["plan_sha256"])
        or len(claimed_ids) != len(set(claimed_ids)) or not set(claimed_ids) <= allowed
        or value["claimed_trials"] != len(claimed_ids)
        or [row["trial_id"] for row in value["trials"]] != known
        or any(set(row) != {"trial_id", "status"} or row["status"] not in STATUSES
               for row in value["trials"])
    ):
        raise ValueError("shard inventory differs")
    status = {row["trial_id"]: row["status"] for row in value["trials"]}
    if (
        any(status[key] != "missing" for key in set(known) - set(claimed_ids))
        or value["counts"] != _counts(known, status)
        or value["claimed_counts"] != _counts(claimed_ids, status)
    ):
        raise ValueError("shard coverage differs")
    if len(value["contrasts"]) != len(empty["contrasts"]):
        raise ValueError("shard contrast inventory differs")
    for row, blank in zip(value["contrasts"], empty["contrasts"], strict=True):
        if row["scenario"] != scenario:
            if row != blank:
                raise ValueError("foreign scenario contrast")
            continue
        if (
            set(row) != set(blank)
            or any(row[k] != blank[k] for k in (
                "scenario", "strategy", "reference", "expected_pairs",
            ))
            or set(row["metrics"]) != set(blank["metrics"])
        ):
            raise ValueError("contrast identity differs")
        expected_pairs = [
            f"{scenario}-pair-{i:02d}" for i in range(1, 6)
            if status[f"{scenario}-pair-{i:02d}-{row['strategy']}"] == "scored"
            and status[f"{scenario}-pair-{i:02d}-{row['reference']}"] == "scored"
        ]
        if (
            [pair["pair_id"] for pair in row["pairs"]] != expected_pairs
            or row["matched_scored_pairs"] != len(expected_pairs)
            or row["pair_coverage_complete"] is not (len(expected_pairs) == 5)
        ):
            raise ValueError("contrast matched-pair coverage differs")
        for pair in row["pairs"]:
            if (set(pair) != {"pair_id", "strategy_minus_reference"}
                or set(pair["strategy_minus_reference"]) != set(blank["metrics"])
                or any(v is not None and not _finite(v)
                       for v in pair["strategy_minus_reference"].values())):
                raise ValueError("invalid paired deltas")
        for metric, summary in row["metrics"].items():
            values = [p["strategy_minus_reference"][metric] for p in row["pairs"]
                      if p["strategy_minus_reference"][metric] is not None]
            expected = {
                "defined_pairs": len(values), "undefined_or_missing_pairs": 5 - len(values),
                "cross_seed_summary": ({
                    "mean": statistics.mean(values), "median": statistics.median(values),
                    "sample_sd": statistics.stdev(values), "min": min(values), "max": max(values),
                } if len(values) >= 2 else None),
            }
            if summary != expected:
                raise ValueError("contrast summary differs from paired evidence")
    dims = value["dimensions"]
    if set(dims) != set(empty["dimensions"]) or any(
        dims[key] != empty["dimensions"][key] for key in (
            "version", "independent_metrics_not_composite",
        )
    ):
        raise ValueError("dimension metadata differs")
    # Only group statistics (not raw private evidence) cross runners. Check
    # shape/counts and derive all reliability and robustness from covered IDs.
    statuses = {key: {"status": st, "metrics": {}} for key, st in status.items()}
    derived = economic_dimensions(
        plan.trials, statuses, set(claimed_ids), value["contrasts"],
        scenarios=SCENARIOS, strategies=STRATEGIES, seeds_per_scenario=5,
    )
    for category in DIMENSIONS:
        if category in ("operational_reliability", "cross_scenario_robustness"):
            if dims[category] != derived[category]:
                raise ValueError("reliability or robustness differs")
            continue
        if len(dims[category]) != len(empty["dimensions"][category]):
            raise ValueError("dimension group coverage differs")
        for row, blank in zip(dims[category], empty["dimensions"][category], strict=True):
            if row["scenario"] != scenario:
                if row != blank:
                    raise ValueError("foreign scenario dimension")
                continue
            if (set(row) != set(blank)
                or any(row[k] != blank[k] for k in ("scenario", "strategy", "planned"))
                or set(row["metrics"]) != set(blank["metrics"])):
                raise ValueError("dimension group differs")
            scored = sum(status[f"{scenario}-pair-{i:02d}-{row['strategy']}"] == "scored"
                         for i in range(1, 6))
            for metric in row["metrics"].values():
                n = metric["defined_count"]
                if (
                    set(metric) != {"defined_count", "missing_or_undefined_count",
                                    "single_observation", "sample_summary"}
                    or type(n) is not int or not 0 <= n <= scored
                    or metric["missing_or_undefined_count"] != 5 - n
                    or (n == 1 and not _finite(metric["single_observation"]))
                    or (n != 1 and metric["single_observation"] is not None)
                    or (n < 2 and metric["sample_summary"] is not None)
                ):
                    raise ValueError("dimension metric coverage differs")
                if n >= 2:
                    summary = metric["sample_summary"]
                    if (
                        not isinstance(summary, dict)
                        or set(summary) != {"mean", "median", "sample_sd", "min", "max"}
                        or not all(_finite(v) for v in summary.values())
                        or not summary["min"] <= summary["mean"] <= summary["max"]
                        or not summary["min"] <= summary["median"] <= summary["max"]
                        or summary["sample_sd"] < 0
                    ):
                        raise ValueError("dimension sample summary invalid")
    _public_guard(value, forbidden_paths)


def _system_environment(output: Path) -> dict[str, str]:
    env = dict(os.environ)
    system_root = os.environ["SystemRoot"]
    env["PATH"] = system_root + "\\System32;" + system_root
    env["PYTHONHOME"] = str(output / "missing-python-home")
    env["LOCALAPPDATA"] = str(output / "用户 数据")
    return env


def _metadata(plan, source, package):
    return {
        "shard_version": 1, "plan_version": 3, "source_commit": source,
        "package_sha256": package, "baseline_artifact_sha256": plan.artifact_hash,
        "portable_plan_sha256": portable_commitment(plan, source, package),
        "settings": PLAN_SETTINGS, "firms": 20, "background_traders": 100,
        "history_days": 120, "formal_windows": 180, "paired_seeds": 5,
        "formal_holdout_certified": False,
    }


def _envelope(plan, source, package, scenario, result, claimed, launches, replay, dry=False):
    return {
        **_metadata(plan, source, package), "scenario": scenario,
        "local_plan_sha256": plan.digest, "claimed_trial_ids": claimed,
        "groups": launches, "local_independent_replay_completed": replay,
        "dry_run": dry, "aggregate_sha256": sha256(_canonical(result)).hexdigest(),
        "aggregate": result,
    }


def _group_record(index, size, launched, admitted):
    return {
        "group": index, "selected_trials": size, "returncode": launched.returncode,
        "timed_out": launched.timed_out, "cleanup_verified": launched.cleanup_verified,
        "started": launched.started, "wall_seconds": launched.wall_seconds,
        "admitted_for_replay": admitted,
    }


def run_shard(app, output, source, package, scenario):
    private, public = output / "operator-private", output / "public"
    private.mkdir()
    public.mkdir()
    runtime = app / "runtime/python.exe"
    entrant = app / "entrants/economic_baseline.py"
    entry = [str(runtime), "-IB", "-X", "utf8", "-m"]
    env = _system_environment(output)
    plan = make_plan(entrant, str(runtime), private)
    plan_path = private / "private-plan.json"
    forbidden = (str(private), str(output), str(app))
    admitted_roots = []
    claimed = []
    launches = []
    cleanup_ok = True
    for index in range(3):
        pairs = pairs_for(scenario, index)
        selected = _selected(plan, pairs)
        root = private / f"配对 组 {index + 1}"
        if cleanup_ok:
            launched = _launch(
                _dispatch_command(entry, plan_path, plan, root, pairs), env,
                2700 if len(selected) == 14 else 1400,
            )
            admitted = launched.cleanup_verified and _admitted(root, plan, pairs)
            if admitted:
                admitted_roots.append(root)
                claimed.extend(selected)
            cleanup_ok = launched.cleanup_verified
        else:
            launched = Launch(None, False, False, False, 0.0)
            admitted = False
        launches.append(_group_record(index + 1, len(selected), launched, admitted))
        print(
            f"Group {index + 1}: {len(selected)} selected; exit {launched.returncode}.",
            flush=True,
        )
    replay = False
    candidate = private / "independent-aggregate.json"
    if cleanup_ok and admitted_roots:
        launch = _launch(
            _aggregate_command(entry, plan_path, plan, admitted_roots, candidate), env, 1200,
        )
        if launch.returncode in (0, 1) and not launch.timed_out and launch.cleanup_verified:
            try:
                result = _read(candidate)
                if result["plan_sha256"] != plan.digest:
                    raise ValueError("local plan digest differs")
                _validate_public(result, plan, scenario, claimed, forbidden)
                replay = True
            except (OSError, ValueError, KeyError, TypeError):
                pass
    if not replay:
        result, claimed = aggregate_matrix(plan, []), []
    envelope = _envelope(plan, source, package, scenario, result, claimed, launches, replay)
    _write(public / "shard.json", envelope)
    return int(not (replay and result["counts"]["scored"] == 35
                   and all(row["returncode"] == 0 for row in launches)))


def admit_shard(value, plan, source, package, scenario, *, dry_run=False):
    meta = _metadata(plan, source, package)
    if (
        set(value) != set(meta) | {"scenario", "local_plan_sha256", "claimed_trial_ids",
                                   "groups", "local_independent_replay_completed", "dry_run",
                                   "aggregate_sha256", "aggregate"}
        or any(value[k] != v for k, v in meta.items()) or value["scenario"] != scenario
        or value["dry_run"] is not dry_run or not DIGEST_RE.fullmatch(value["local_plan_sha256"])
        or value["aggregate"]["plan_sha256"] != value["local_plan_sha256"]
        or value["aggregate_sha256"] != sha256(_canonical(value["aggregate"])).hexdigest()
        or type(value["local_independent_replay_completed"]) is not bool
    ):
        raise ValueError("shard commitment differs")
    groups = value["groups"]
    if len(groups) != (0 if dry_run else 3):
        raise ValueError("shard group inventory differs")
    admitted = []
    stopped = False
    for i, group in enumerate(groups):
        expected = _group_record(i + 1, len(GROUPS[i]) * 7,
                                 Launch(None, False, False, False, 0.0), False)
        if (
            set(group) != set(expected) or group["group"] != i + 1
            or group["selected_trials"] != expected["selected_trials"]
            or any(type(group[key]) is not bool for key in (
                "started", "timed_out", "cleanup_verified", "admitted_for_replay",
            ))
            or (group["returncode"] is not None and type(group["returncode"]) is not int)
            or not _finite(group["wall_seconds"]) or group["wall_seconds"] < 0
            or (stopped and group["started"])
            or (group["admitted_for_replay"]
                and not (group["started"] and group["cleanup_verified"]))
        ):
            raise ValueError("invalid shard process coverage")
        stopped |= not group["cleanup_verified"]
        if group["admitted_for_replay"]:
            admitted.extend(_selected(plan, pairs_for(scenario, i)))
    replay = value["local_independent_replay_completed"]
    if (replay and (stopped or not admitted or dry_run)
        or value["claimed_trial_ids"] != (admitted if replay else [])):
        raise ValueError("shard claimed coverage differs from local replay")
    _validate_public(value["aggregate"], plan, scenario, value["claimed_trial_ids"])
    return value


def combine(plan, source, package, candidates, *, dry_run=False):
    """Join only disjoint, validated scenario projections; no score imputation."""
    empty = aggregate_matrix(plan, [])
    accepted = {}
    invalid = []
    for scenario in SCENARIOS:
        rows = candidates.get(scenario, [])
        if len(rows) != 1:
            if rows:
                invalid.append(scenario)
            continue
        try:
            accepted[scenario] = admit_shard(rows[0], plan, source, package, scenario,
                                              dry_run=dry_run)
        except (KeyError, ValueError, TypeError, OverflowError):
            invalid.append(scenario)
    claimed = set()
    statuses = {}
    for scenario in SCENARIOS:
        shard = accepted.get(scenario)
        aggregate = shard["aggregate"] if shard else empty
        if shard:
            ids = set(shard["claimed_trial_ids"])
            if claimed & ids:
                raise ValueError("overlapping shard trial assignments")
            claimed.update(ids)
        own = set(_selected(plan, tuple(f"{scenario}-pair-{i:02d}" for i in range(1, 6))))
        statuses.update({row["trial_id"]: row["status"]
                         for row in aggregate["trials"] if row["trial_id"] in own})
    contrasts = []
    for scenario in SCENARIOS:
        aggregate = accepted.get(scenario, {}).get("aggregate", empty)
        contrasts.extend(row for row in aggregate["contrasts"] if row["scenario"] == scenario)
    dims = economic_dimensions(
        plan.trials, {key: {"status": st, "metrics": {}} for key, st in statuses.items()},
        claimed, contrasts, scenarios=SCENARIOS, strategies=STRATEGIES, seeds_per_scenario=5,
    )
    for category in ("economic_return", "risk", "liquidity"):
        dims[category] = [
            row for scenario in SCENARIOS
            for row in accepted.get(scenario, {}).get("aggregate", empty)["dimensions"][category]
            if row["scenario"] == scenario
        ]
    counts = _counts(statuses, statuses)
    complete = (
        not dry_run and not invalid and len(accepted) == 5 and counts["scored"] == 175
        and all(shard["local_independent_replay_completed"] and all(
            group["returncode"] == 0 and not group["timed_out"] for group in shard["groups"]
        ) for shard in accepted.values())
    )
    return {
        **_metadata(plan, source, package),
        "status": "planned-only" if dry_run else "passed" if complete else "incomplete",
        "planned_trials": 175, "claimed_trials": len(claimed), "counts": counts,
        "claimed_counts": _counts(claimed, statuses), "engineering_matrix_complete": complete,
        "accepted_scenarios": list(accepted), "invalid_scenarios": invalid,
        "missing_scenarios": [s for s in SCENARIOS if s not in accepted and s not in invalid],
        "shards": [{
            "scenario": scenario, "aggregate_sha256": shard["aggregate_sha256"],
            "local_plan_sha256": shard["local_plan_sha256"],
            "local_independent_replay_completed": shard["local_independent_replay_completed"],
            "claimed_trials": len(shard["claimed_trial_ids"]),
            "counts": _counts(
                _selected(plan, tuple(f"{scenario}-pair-{i:02d}" for i in range(1, 6))),
                statuses,
            ),
        } for scenario, shard in accepted.items()],
        "trials": [{"trial_id": row["trial_id"], "status": statuses[row["trial_id"]]}
                   for row in plan.trials],
        "contrasts": contrasts, "dimensions": dims,
        "scope": "engineering baseline matrix; no ranking, live-model or holdout certification",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("shard", "combine", "dry-run"))
    parser.add_argument("--app", type=Path)
    parser.add_argument("--archive", type=Path)
    parser.add_argument("--source-commit", required=True)
    parser.add_argument("--scenario", choices=SCENARIOS)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--entrant-script", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if not SOURCE_RE.fullmatch(args.source_commit):
        parser.error("exact source commit required")
    dry = args.mode == "dry-run"
    if dry:
        if args.entrant_script is None:
            parser.error("dry-run requires entrant script")
    elif args.app is None or args.archive is None or os.name != "nt":
        parser.error("actual engineering runs require exact Windows package archive and app")
    if args.mode == "shard" and args.scenario is None:
        parser.error("shard requires one scenario")
    if args.mode == "combine" and args.input is None:
        parser.error("combine requires artifact input directory")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    try:
        package = "0" * 64 if dry else _hash_file(args.archive, 1024 * 1024 * 1024)
        if args.mode == "shard":
            raise SystemExit(run_shard(
                args.app.resolve(strict=True), output, args.source_commit, package, args.scenario,
            ))
        private = output / "operator-private"
        public = output / "public"
        private.mkdir()
        public.mkdir()
        entrant = args.entrant_script if dry else args.app / "entrants/economic_baseline.py"
        runtime = sys.executable if dry else str(args.app / "runtime/python.exe")
        plan = make_plan(entrant, runtime, private)
        candidates = {}
        if dry:
            for scenario in SCENARIOS:
                candidates[scenario] = [_envelope(
                    plan, args.source_commit, package, scenario, aggregate_matrix(plan, []),
                    [], [], False, True,
                )]
        else:
            expected = {f"phase41-{scenario}-{args.source_commit}": scenario
                        for scenario in SCENARIOS}
            for folder in args.input.iterdir():
                if folder.name not in expected or not folder.is_dir():
                    raise ValueError("unexpected artifact identity")
                scenario = expected[folder.name]
                try:
                    candidates.setdefault(scenario, []).append(_read(folder / "shard.json"))
                except (OSError, ValueError):
                    candidates.setdefault(scenario, []).append({})
        result = combine(plan, args.source_commit, package, candidates, dry_run=dry)
        _write(public / "matrix.json", result)
        print(json.dumps({"status": result["status"], "counts": result["counts"]}))
        raise SystemExit(int(not dry and not result["engineering_matrix_complete"]))
    except Exception:  # noqa: BLE001 - private paths/seeds/commands not printed
        print("Matrix operation failed; no complete score asserted.", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()

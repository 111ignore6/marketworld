"""Exact installed native 720/180 Windows clock qualification; no official score."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from marketworld.control.economics import _reject_research_report
from marketworld.evaluation.native_intraday_snapshot import (
    audit_native_paced_market_snapshot,
    native_paced_snapshot_commitment,
)
from marketworld.scenarios.economic_matrix_dispatch import _validate_report
from marketworld.scenarios.economic_trial import _init_manifest
from marketworld.scenarios.economic_world import WorldConfig, generate_world
from marketworld.scenarios.native_paced_research_contract import (
    NativePacedResearchPlan,
    native_clock_properties,
    native_paced_manifest,
    require_native_host,
    validate_native_timing,
)
from marketworld.scenarios.run_native_paced_research import run_native_paced_research

REPO = Path(__file__).resolve().parent.parent
PROBES = {
    "economic_intraday_probe.py": (
        "fc38cfe94d64c58510c9e22e96287978022188a48dd396561f35500584914233"
    ),
    "economic_information_probe.py": (
        "d28139d6be68a43a10997bac281ba5f690b952f9aee0650b52377d01164b107f"
    ),
    "economic_execution_probe.py": (
        "05c09bfae3eae4adcfd701f9baffd40df0a0fe607e49493b2f07342b1bdfbb74"
    ),
}
SEED = 42


def sha(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, indent=2, allow_nan=False), encoding="utf-8")


def require(ok: bool, label: str) -> None:
    if not ok:
        raise ValueError(label)


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=REPO, text=True).strip()


def verify_preflight_continuation() -> dict[str, str]:
    """Retain both failed hour attempts and measured coarse Windows clock diagnostic."""
    refs = {
        "coarse_short_diagnostic_anchor": "d0d4a034805d3f68fce37d189b87f45395107074",
        "coarse_short_diagnostic_tree": "53f0f83270f5ce4b68e78712fb37fcabe6b65f4f",
        "first_short_diagnostic_anchor": "f7b21b5cd39de4492446547339bccf37c91fdccb",
        "first_short_diagnostic_tree": "cefecb4eb2af282d7ea7779d0f914924e0197060",
        "unqualified_real_hour_anchor": "e9f87ad8a078895a18d2c668026726a814d2f1e8",
        "unqualified_real_hour_tree": "855c7ca6c5db1f57703dac48af05d993e557b8ed",
        "original_native_anchor": "ed9084ab79e826ea57dcc4f2a5405841c9597a7f",
        "original_native_tree": "88a9534b5ddcf5c1d9787b07f9cf50bfb81877b0",
        "remote_injected_source_parent": "b7e78e0528b81b5047c967042e261eb34a14c1d9",
        "remote_injected_source_tree": "77980b7ec21f7aefcb5709019b1798cf9e262c23",
        "research_base": "b460a541d7ad20e7b02febac245ed5e15abd117a",
    }
    for key, revision in (
        ("coarse_short_diagnostic_anchor", "HEAD^1"),
        ("coarse_short_diagnostic_tree", "HEAD^1^{tree}"),
        ("first_short_diagnostic_anchor", "HEAD^1^1"),
        ("first_short_diagnostic_tree", "HEAD^1^1^{tree}"),
        ("unqualified_real_hour_anchor", "HEAD^1^1^1"),
        ("unqualified_real_hour_tree", "HEAD^1^1^1^{tree}"),
        ("original_native_anchor", "HEAD^1^1^1^1"),
        ("original_native_tree", "HEAD^1^1^1^1^{tree}"),
        ("remote_injected_source_parent", "HEAD^1^1^1^1^1"),
        ("remote_injected_source_tree", "HEAD^1^1^1^1^1^{tree}"),
        ("research_base", "HEAD^1^1^1^1^1^1"),
    ):
        require(
            git("rev-parse", revision) == refs[key], f"exact continuation ancestry differs: {key}"
        )
    fixture_paths = {
        "tools/native_paced_qualification.py",
        "tests/test_native_paced_research_contract.py",
    }
    highres_paths = fixture_paths | {
        "src/marketworld/scenarios/economic_trial.py",
        "src/marketworld/scenarios/native_paced_research_contract.py",
        "src/marketworld/evaluation/native_intraday_snapshot.py",
    }

    def changed(a: str, b: str) -> set[str]:
        return set(git("diff", "--name-only", a, b, "--").splitlines())

    require(
        changed("HEAD^1", "HEAD") == highres_paths,
        "precision repair changed unexpected source/runtime/probe files",
    )
    require(
        changed("HEAD^1^1", "HEAD^1") == fixture_paths,
        "short fixture correction changed unexpected source/runtime/probe files",
    )
    require(
        changed("HEAD^1^1^1", "HEAD^1^1")
        == highres_paths
        | {
            ".github/workflows/windows-native-paced-research.yml",
            ".github/workflows/windows-native-paced-clock-diagnostic-v2.yml",
        },
        "clock repair changed unexpected source/runtime/probe files",
    )
    return refs


def attest(source: str, tree: str, plan: NativePacedResearchPlan) -> dict[str, Any]:
    require_native_host()
    ancestry = verify_preflight_continuation()
    require(
        git("rev-parse", "HEAD") == source and git("rev-parse", "HEAD^{tree}") == tree,
        "source/tree differs",
    )
    require(
        subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], cwd=REPO).returncode == 0,
        "tracked checkout modified",
    )
    module_hashes = native_paced_manifest(plan, {}, "")["source_file_sha256"]
    for rel, expected in module_hashes.items():
        resolved_module = importlib.import_module("marketworld." + rel[:-3].replace("/", "."))
        assert resolved_module.__file__ is not None
        loaded = Path(resolved_module.__file__).resolve()
        require(not loaded.is_relative_to(REPO.resolve()), "installed module required")
        require(
            sha(loaded) == expected == sha(REPO / "src/marketworld" / rel),
            f"loaded module differs: {rel}",
        )
    for name, expected in PROBES.items():
        require(sha(REPO / "examples/entrants" / name) == expected, f"probe changed: {name}")
    return {
        "source": source,
        "tree": tree,
        **ancestry,
        "tested_local_injected_source_identity": "214a006d60b2870972e2b49e1fc035f5660be1bd",
        "loaded_module_sha256": module_hashes,
        "probe_sha256": PROBES,
        "qualification_tool_sha256": sha(Path(__file__)),
        "plan": plan.identity(),
        "plan_sha256": plan.commitment,
        "native_clock_properties": native_clock_properties(),
    }


def independent(world_root: Path, report: dict[str, Any]) -> dict[str, Any]:
    config = WorldConfig(
        **json.loads((world_root / "world-config.json").read_text(encoding="utf-8"))
    )
    plan = NativePacedResearchPlan(config.seed)
    require(config.seed == SEED and plan.identity() == report["paced_edition_plan"], "wrong case")
    world = generate_world(config)
    manifest = _init_manifest(
        world,
        1,
        "notional-v1",
        "continuous-v1",
        background_role_allocation_policy="seeded-stratified-v1",
    )
    validate_native_timing(report, final=True)
    return audit_native_paced_market_snapshot(world_root, world, manifest, report)


PUBLIC_FAILURE_FILES = (
    "native-decision-clock.jsonl",
    "public-window-evidence.jsonl",
    "public-market-tape.jsonl",
)
PRIVATE_FAILURE_FILES = (
    "market.sqlite3",
    "market.sqlite3-wal",
    "market.sqlite3-shm",
    "market.sqlite3-journal",
    "world-config.json",
    "market-manifest.json",
    "public-traded-history.json",
    "private-operator-decision-exchanges.jsonl",
    "private-paced-edition.json",
    "private-native-failed-draft-report.json",
    "research-report.json",
    "failure.json",
)


def _safe_fields(
    value: Any, keys: tuple[str, ...], *, strings: tuple[str, ...] = ()
) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    safe = {}
    for key in keys:
        if key not in value:
            continue
        field = value[key]
        if field is None or type(field) is bool or _finite(field):
            safe[key] = field
        elif type(field) is str and (
            field in strings
            or (
                key.endswith("_sha256")
                and len(field) == 64
                and all(c in "0123456789abcdef" for c in field)
            )
        ):
            safe[key] = field
    return safe


def _safe_native_timing(value: Any) -> dict[str, Any]:
    safe = _safe_fields(
        value,
        (
            "mode",
            "decision_budget_seconds",
            "market_window_period_seconds",
            "decision_stride",
            "decision_period_seconds",
            "external_decision_enforced",
            "transport",
            "process_spawn_seconds",
            "http_listener_start_seconds",
            "http_ready_wait_seconds",
            "preformal_setup_seconds",
            "formal_window_seconds",
            "elapsed_since_formal_start_including_failure_cleanup",
            "terminal_finalize_seconds",
            "seal_and_independent_replay_seconds",
            "completed_decision_wall_seconds",
        ),
        strings=("paced-intraday", "process"),
    )
    if isinstance(value, dict) and "schedule" in value:
        safe["schedule"] = _safe_fields(
            value["schedule"],
            (
                "scheduled_windows",
                "completed_windows",
                "active_window",
                "schedule_finished",
                "period_seconds",
                "nominal_formal_seconds",
                "observed_formal_seconds",
                "last_sampled_elapsed_seconds",
                "scheduled_wait_seconds",
                "max_start_lag_seconds",
                "closing_lag_seconds",
                "wake_tolerance_seconds",
            ),
        )
    return safe


def retain_failure_evidence(world: Path, evidence: Path) -> dict[str, Any]:
    """Preserve incomplete evidence, never private raw contents or a qualified result."""
    evidence.mkdir(parents=True, exist_ok=True)
    result: dict[str, Any] = {
        "status": "partial-unqualified-evidence",
        "real_time_qualified": False,
        "score_eligible": False,
        "ranking_eligible": False,
        "public_files": {},
        "private_commitments": {},
        "missing_files": [],
    }
    for public, names in ((True, PUBLIC_FAILURE_FILES), (False, PRIVATE_FAILURE_FILES)):
        for name in names:
            path = world / name
            if not path.is_file() or path.is_symlink():
                result["missing_files"].append(name)
                continue
            entry = {"sha256": sha(path), "bytes": path.stat().st_size}
            if public:
                shutil.copyfile(path, evidence / name)
                require(sha(evidence / name) == entry["sha256"], "partial evidence copy differs")
                with (evidence / name).open("rb") as stream:
                    entry["rows"] = sum(1 for _ in stream)
                result["public_files"][name] = entry
            else:
                result["private_commitments"][name] = entry
    # Only generated timing numbers and booleans are public. Do not publish
    # failure reports, account snapshots, raw action transcripts or DB bytes.
    raw = world / "failure.json"
    if raw.is_file() and not raw.is_symlink():
        try:
            failure = json.loads(raw.read_text(encoding="utf-8"))
            result.update(
                _safe_fields(
                    failure,
                    (
                        "completed_market_windows",
                        "completed_decisions",
                        "wall_seconds",
                    ),
                )
            )
            if "timing" in failure:
                result["timing"] = _safe_native_timing(failure["timing"])
            for name, allowed, enums in (
                (
                    "timing_failure",
                    (
                        "window",
                        "stage",
                        "scheduled_seconds",
                        "observed_seconds",
                        "late_seconds",
                        "decision_budget_seconds",
                        "observed_seconds_including_timeout_cleanup",
                    ),
                    (
                        "window_start",
                        "decision_admission",
                        "window_actions",
                        "window_commit",
                        "formal_close",
                        "monotonic_clock",
                        "external_decision_timeout",
                        "action_admission",
                    ),
                ),
                (
                    "budget_exceeded",
                    ("resource", "observed", "limit"),
                    ("wall_seconds", "rss_bytes", "workspace_bytes"),
                ),
            ):
                if name in failure:
                    result[name] = _safe_fields(failure[name], allowed, strings=enums)
        except (ValueError, OSError):
            result["timing_summary_unreadable"] = True
    for name in ("private-native-failed-draft-report.json", "research-report.json"):
        path = world / name
        if path.is_file() and not path.is_symlink():
            try:
                draft = json.loads(path.read_text(encoding="utf-8"))
                result["draft_clock_provenance"] = _safe_fields(
                    draft.get("research_clock_provenance"),
                    (
                        "clock_mode",
                        "decision_clock_schema",
                        "monotonic_clock",
                        "clock_monotonic",
                        "clock_adjustable",
                        "clock_resolution_seconds",
                        "clock_implementation",
                        "sleeper",
                        "actual_unpatched_clock_verified",
                        "formal_monotonic_elapsed_seconds",
                        "formal_perf_counter_elapsed_seconds",
                        "decision_clock_sha256",
                        "actual_wall_elapsed_seconds",
                        "external_transport",
                        "transcript_sha256",
                        "market_windows",
                        "decision_windows",
                        "real_time_qualified",
                        "ranking_eligible",
                        "nominal_formal_seconds",
                    ),
                    strings=(
                        "native-perf-counter-ns-wall-clock-v3",
                        "native-perf-counter-nested-v3",
                        "time.perf_counter_ns",
                        "QueryPerformanceCounter()",
                        "clock_gettime(CLOCK_MONOTONIC)",
                        "time.sleep",
                        "operator-recorded-process",
                    ),
                )
            except (ValueError, OSError):
                result["draft_timing_unreadable"] = True
            break
    write(evidence / "partial-evidence.json", result)
    return result


def run(source: str, tree: str, world: Path, evidence: Path) -> None:
    plan = NativePacedResearchPlan(SEED)
    evidence.mkdir(parents=True, exist_ok=False)
    inputs = attest(source, tree, plan)
    write(evidence / "input.json", inputs)
    try:
        command = [
            sys.executable,
            "-I",
            "-S",
            str(REPO / "examples/entrants/economic_intraday_probe.py"),
        ]
        report = run_native_paced_research(plan, world, command)
        report_path = world / "research-report.json"
        retained = json.loads(report_path.read_text(encoding="utf-8"))
        require(report == retained, "writer report differs")
        commitment = native_paced_snapshot_commitment(world)
        report_hash = sha(report_path)
        proof = independent(world, retained)
        require(proof.get("real_time_qualified") is True, "independent native replay failed")
        require(
            native_paced_snapshot_commitment(world) == commitment
            and sha(report_path) == report_hash,
            "independent replay changed evidence",
        )
        require(attest(source, tree, plan) == inputs, "source changed during run")
        for gate in (
            lambda: _reject_research_report(report),
            lambda: _validate_report(report, {}, {}),
        ):
            try:
                gate()
            except ValueError:
                pass
            else:
                raise ValueError("official admission accepted research-only report")
        # Never publish private account/tape/transcript. Publish raw clock and public
        # release/quote rows, plus exact hashes of private evidence and proof.
        for name in (
            "native-decision-clock.jsonl",
            "public-window-evidence.jsonl",
            "public-market-tape.jsonl",
        ):
            shutil.copyfile(world / name, evidence / name)
            require(sha(evidence / name) == commitment[name], "raw evidence copy differs")
        resources = {
            name: report.get(name)
            for name in (
                "wall_seconds",
                "window_p95_ms",
                "window_p99_ms",
                "database_bytes",
                "resource_samples",
                "timing",
                "research_clock_provenance",
            )
        }
        for field in (
            "sampled_peak_rss_bytes",
            "sampled_peak_workspace_bytes",
            "durable_submit_cancel_actions",
        ):
            resources[field] = report["storage_profile"][field]
        exchanges = [
            json.loads(line)
            for line in (world / "private-operator-decision-exchanges.jsonl")
            .read_text(encoding="utf-8")
            .splitlines()
        ]
        hold_decisions = sum(not row["decision"]["actions"] for row in exchanges)
        require(len(exchanges) == 180, "actual transport coverage differs")
        counters = {
            name: report[name]
            for name in (
                "entrant_actions",
                "entrant_accepted",
                "entrant_fills_on_actions",
                "background_fills_on_actions",
            )
        }
        counters.update(
            actual_hold_decisions=hold_decisions,
            actual_nonhold_decisions=len(exchanges) - hold_decisions,
        )
        raw_value = proof["valuation"]
        value = {
            "decision_close_mark_curve": raw_value["decision_close_mark_curve"],
            "market_time_mark_curve": raw_value["market_time_mark_curve"],
            "formal_cadence": raw_value["formal_cadence"],
            "terminal_execution": {
                k: raw_value["terminal_execution"][k]
                for k in (
                    "fully_executable",
                    "full_liquidation_return",
                    "marked_inventory_executable_fraction",
                    "book_mark_return_not_executable",
                )
            },
        }
        result = {
            "status": "native-real-hour-research-qualified",
            "input": inputs,
            "research_only": True,
            "score_eligible": False,
            "ranking_eligible": False,
            "real_time_qualified": True,
            "market_windows": report["market_windows"],
            "decision_windows": report["decision_windows"],
            "report_sha256": report_hash,
            "artifacts": commitment,
            "proof_provenance": proof["provenance"],
            "valuation": value,
            "actual_transport_counts": counters,
            "resources": resources,
        }
        validate_qualification_summary(result)
        write(evidence / "result.json", result)
    except BaseException:
        # Do not mark incomplete or unverified source as a completed result.
        failure = {
            "status": "incomplete-or-rejected",
            "input": inputs,
            "real_time_qualified": False,
            "score_eligible": False,
            "ranking_eligible": False,
        }
        p = world / "failure.json"
        if p.is_file():
            raw = json.loads(p.read_text(encoding="utf-8"))
            for key in (
                "completed_market_windows",
                "completed_decisions",
                "timing_failure",
                "budget_exceeded",
                "wall_seconds",
            ):
                if key in raw:
                    failure[key] = raw[key]
        try:
            retain_failure_evidence(world, evidence)
        except Exception as retention_error:
            failure["retention_error_type"] = type(retention_error).__name__
        write(evidence / "failure.json", failure)
        raise


def _finite(value: Any) -> bool:
    return type(value) in (float, int) and math.isfinite(value)


def validate_qualification_summary(result: dict[str, Any]) -> None:
    resources = result["resources"]
    for key in (
        "wall_seconds",
        "window_p95_ms",
        "window_p99_ms",
        "database_bytes",
        "sampled_peak_rss_bytes",
        "sampled_peak_workspace_bytes",
        "durable_submit_cancel_actions",
    ):
        value = resources.get(key)
        require(_finite(value) and value > 0, f"missing/nonpositive resource: {key}")
    require(resources["wall_seconds"] <= 4500, "wall budget exceeded")
    counts = result["actual_transport_counts"]
    for key in (
        "entrant_actions",
        "entrant_accepted",
        "entrant_fills_on_actions",
        "background_fills_on_actions",
        "actual_hold_decisions",
        "actual_nonhold_decisions",
    ):
        count = counts.get(key)
        require(type(count) is int and count >= 0, f"bad actual count: {key}")
    require(
        counts["actual_hold_decisions"] + counts["actual_nonhold_decisions"] == 180
        and 0 < counts["actual_nonhold_decisions"] <= counts["entrant_actions"]
        and 0 < counts["entrant_accepted"] <= counts["entrant_actions"]
        and counts["entrant_fills_on_actions"] > 0
        and counts["background_fills_on_actions"] > 0,
        "incomplete actual probe counts",
    )
    value = result["valuation"]
    curves = []
    for key, count, stride in (
        ("decision_close_mark_curve", 180, 4),
        ("market_time_mark_curve", 720, 1),
    ):
        item = value.get(key)
        require(isinstance(item, dict), "missing risk curve")
        require(
            item["period_count"] == count
            and item["period_ticks"] == stride
            and item["observation_count"] == count + 1
            and item["start_tick"] == 120
            and item["end_tick"] == 840,
            "wrong risk grid",
        )
        for field in (
            "initial_equity_minor",
            "final_equity_minor",
            "total_return",
            "maximum_drawdown",
            "period_volatility",
            "downside_deviation",
            "positive_period_ratio",
        ):
            require(_finite(item.get(field)), f"invalid risk metric: {field}")
        require(
            item["initial_equity_minor"] > 0
            and item["final_equity_minor"] >= 0
            and math.isclose(
                item["total_return"],
                item["final_equity_minor"] / item["initial_equity_minor"] - 1,
                rel_tol=1e-12,
                abs_tol=1e-12,
            ),
            "risk equity/return differs",
        )
        curves.append(item)
    for field in ("initial_equity_minor", "final_equity_minor", "total_return"):
        require(curves[0][field] == curves[1][field], "dual grid equity/return differs")
    terminal = value["terminal_execution"]
    require(type(terminal["fully_executable"]) is bool, "invalid liquidation state")
    coverage = terminal["marked_inventory_executable_fraction"]
    require(
        coverage is None or (_finite(coverage) and 0 <= coverage <= 1),
        "invalid liquidation coverage",
    )
    liquid = terminal["full_liquidation_return"]
    require(
        (liquid is not None and _finite(liquid))
        if terminal["fully_executable"]
        else liquid is None,
        "invalid fully executable return",
    )


def validate_raw_decision_rows(rows: list[dict[str, Any]]) -> None:
    require(len(rows) == 180, "raw decision row coverage differs")
    for i, row in enumerate(rows, 1):
        require(
            set(row)
            == {
                "round",
                "market_window",
                "logical_tick",
                "scheduled_start_ns",
                "deadline_ns",
                "admitted_ns",
                "response_ns",
                "process_started_ns",
                "process_response_ns",
                "budget_ns",
            }
            and all(type(v) is int for v in row.values()),
            "malformed raw decision clock row",
        )
        window = 1 + (i - 1) * 4
        require(
            row["round"] == i
            and row["market_window"] == window
            and row["logical_tick"] == window + 120
            and row["deadline_ns"] == window * 5_000_000_000
            and row["budget_ns"] == 2_000_000_000
            and row["scheduled_start_ns"] == (window - 1) * 5_000_000_000
            and row["scheduled_start_ns"]
            <= row["admitted_ns"]
            <= row["deadline_ns"] - row["budget_ns"]
            and row["admitted_ns"]
            <= row["process_started_ns"]
            < row["process_response_ns"]
            <= row["response_ns"]
            <= row["deadline_ns"]
            and row["response_ns"] - row["admitted_ns"] <= row["budget_ns"],
            "raw decision clock gate failed",
        )


def check(evidence: Path, source: str, tree: str) -> None:
    result = json.loads((evidence / "result.json").read_text(encoding="utf-8"))
    original = json.loads((evidence / "input.json").read_text(encoding="utf-8"))
    require(
        result["input"] == original == attest(source, tree, NativePacedResearchPlan(SEED)),
        "qualification identity differs",
    )
    require(not (evidence / "failure.json").exists(), "failure evidence exists")
    require(
        result["real_time_qualified"] is True
        and result["score_eligible"] is False
        and result["ranking_eligible"] is False
        and result["market_windows"] == 720
        and result["decision_windows"] == 180,
        "qualification result incomplete",
    )
    for name in (
        "native-decision-clock.jsonl",
        "public-window-evidence.jsonl",
        "public-market-tape.jsonl",
    ):
        require(sha(evidence / name) == result["artifacts"][name], "raw evidence hash differs")
    for name, count in (
        ("native-decision-clock.jsonl", 180),
        ("public-window-evidence.jsonl", 720),
        ("public-market-tape.jsonl", 720),
    ):
        require(len((evidence / name).read_bytes().splitlines()) == count, "raw cadence differs")
    clock = result["resources"]["research_clock_provenance"]
    validate_native_timing(
        {
            "real_time_qualified": True,
            "research_clock_provenance": clock,
            "timing": result["resources"]["timing"],
        },
        final=True,
    )
    validate_qualification_summary(result)
    rows = [
        json.loads(line)
        for line in (evidence / "native-decision-clock.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    validate_raw_decision_rows(rows)
    releases = [
        json.loads(line)
        for line in (evidence / "public-window-evidence.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    for i, row in enumerate(rows):
        release = releases[i * 4]
        require(
            release["decision_round"] == i + 1
            and release["decision_wall_seconds"]
            == (row["process_response_ns"] - row["process_started_ns"]) / 1_000_000_000,
            "raw public release and nested process duration differ",
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True)
    parser.add_argument("--tree", required=True)
    parser.add_argument("--world", type=Path)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--retain-failure", action="store_true")
    args = parser.parse_args()
    if args.check and args.retain_failure:
        parser.error("check and failure retention are mutually exclusive")
    if args.retain_failure:
        if args.world is None:
            parser.error("world output required")
        retain_failure_evidence(args.world, args.evidence)
    elif args.check:
        check(args.evidence, args.source, args.tree)
    else:
        if args.world is None:
            parser.error("world output required")
        run(args.source, args.tree, args.world, args.evidence)


if __name__ == "__main__":
    main()

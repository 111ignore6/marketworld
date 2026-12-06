"""Fixed-contract request routing and artifact filtering for SQLite profiling."""

from __future__ import annotations

import math
import re
from typing import Any

MARKER_PATH = ".github/benchmark-requests/sqlite-transaction-profile.json"
SAFE_BRANCH = "refs/heads/work/next-stage-observatory"
SCHEMA_REQUEST = "marketworld-sqlite-transaction-profile-request-v1"
SCHEMA_PROFILE = "marketworld-sqlite-transaction-profile-v1"
RANDOMIZATION_SEED = 20261206
EXPECTED = {
    "schema": SCHEMA_REQUEST,
    "pairs": 3,
    "cycles_per_arm_per_pair": 100,
    "warmup_cycles_per_arm": 7,
    "randomization_seed": RANDOMIZATION_SEED,
    "rss_sample_interval_ms": 250,
}
MIN_AVAILABLE_MEMORY_BYTES = 4 * 1024**3
MIN_FREE_BYTES_PER_FILESYSTEM = 5 * 1024**3
PROFILE_STAGES = {
    "sqlite_store_lock_wait",
    "sqlite_begin_immediate",
    "sqlite_transaction_body",
    "sqlite_commit_sync",
}
PROFILE_FIELDS = {"calls", "wall_seconds", "cpu_seconds", "input_bytes", "output_bytes"}
REQUEST_TYPES = {"observation", "submit_order", "cancel_order"}
PROFILE_LIMITATIONS = [
    (
        "stage-level RSS and workspace are not reported; RSS is sampled per worker, and "
        "workspace is sampled for the full output and fixture directories"
    ),
    (
        "the profiler's first sample per stage adds synchronous RSS/workspace sampling "
        "outside that stage's timer but inside request latency"
    ),
]
FORBIDDEN_REPORT_TEXT = (
    "bearer ",
    "mw-measure-000000",
    "idempotency-key",
    "price_ticks",
    "quantity_lots",
    "participant_secret",
    "access_token",
    "order_payload",
    "server.log",
    "python_executable",
    "password",
    "authorization",
)
WINDOWS_ABSOLUTE_PATH = re.compile(
    r"(?<![A-Za-z0-9])(?:[A-Za-z]:[\\/]|\\\\[^\\/\s]+[\\/][^\\/\s]+(?=$|[\\/]|[\s\"',;]))",
)
POSIX_ABSOLUTE_PATH = re.compile(r"(?<![\w/])/(?:[^/\s]+/)*[^/\s]+")


def validate_push_request(
    request: Any,
    *,
    before_sha: str,
    event_sha: str,
    event_parent_sha: str,
    event_ref: str,
    changed_paths: set[str],
) -> dict[str, str]:
    """Accept a single marker-only commit pinned to its exact parent source."""
    if not re.fullmatch(r"[0-9a-f]{40}", before_sha):
        raise ValueError("push parent SHA must be a full lowercase Git SHA")
    if not re.fullmatch(r"[0-9a-f]{40}", event_sha):
        raise ValueError("push event SHA must be a full lowercase Git SHA")
    if event_parent_sha != before_sha:
        raise ValueError("marker commit must be a single commit directly on its parent SHA")
    if event_ref != SAFE_BRANCH:
        raise ValueError("request marker is accepted only on the dedicated benchmark branch")
    if changed_paths != {MARKER_PATH}:
        raise ValueError("request push must change only the request marker")
    if not isinstance(request, dict):
        raise ValueError("request marker must contain a JSON object")
    if set(request) != set(EXPECTED) | {"request_id", "base_code_sha"}:
        raise ValueError("request marker has missing or unknown fields")
    if any(request.get(key) != value for key, value in EXPECTED.items()):
        raise ValueError("request marker differs from the fixed benchmark contract")
    request_id = request.get("request_id")
    if not isinstance(request_id, str) or not re.fullmatch(
        r"[A-Za-z0-9_-]{8,96}",
        request_id,
    ):
        raise ValueError("request ID must contain 8-96 safe identifier characters")
    if request.get("base_code_sha") != before_sha:
        raise ValueError("base_code_sha must equal the marker commit parent")
    return {"request_id": request_id, "benchmark_source_sha": before_sha}


def validate_resource_gate(gate: Any) -> None:
    """Require RAM and free space at the actual output and Python TEMP paths."""
    if not isinstance(gate, dict):
        raise ValueError("resource gate must be a JSON object")
    if gate.get("status") != "pass":
        raise ValueError("resource preflight did not pass")
    available = gate.get("available_memory_bytes")
    if type(available) is not int or available < MIN_AVAILABLE_MEMORY_BYTES:
        raise ValueError("available memory is below 4 GiB")
    temp_key = (
        "temp_filesystem_free_bytes"
        if "temp_filesystem_free_bytes" in gate
        else "scratch_filesystem_free_bytes"
    )
    for name in ("output_filesystem_free_bytes", temp_key):
        value = gate.get(name)
        if type(value) is not int or value < MIN_FREE_BYTES_PER_FILESYSTEM:
            raise ValueError(f"{name} is unknown or below 5 GiB")


def _safe_sha256(value: Any) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _safe_number(value: Any, *, minimum: float = 0.0, maximum: float = 1e15) -> bool:
    return type(value) in {int, float} and math.isfinite(value) and minimum <= value <= maximum


def _nearest_rank(samples: list[int], percent: int) -> int:
    ordered = sorted(samples)
    return ordered[max(1, math.ceil(percent * len(ordered) / 100)) - 1]


def _contains_absolute_path(value: Any) -> bool:
    if isinstance(value, str):
        return bool(WINDOWS_ABSOLUTE_PATH.search(value) or POSIX_ABSOLUTE_PATH.search(value))
    if isinstance(value, dict):
        return any(
            _contains_absolute_path(key) or _contains_absolute_path(item)
            for key, item in value.items()
        )
    if isinstance(value, (list, tuple)):
        return any(_contains_absolute_path(item) for item in value)
    return False


def _pick(source: Any, keys: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(source, dict):
        return {}
    return {key: source[key] for key in keys if key in source}


def _validate_completed_report_basic(report: Any, expected_sha: str) -> None:
    from marketworld.benchmarks.request_observations import (
        _compare_pair,
        balanced_transaction_profile_orders,
    )

    if not isinstance(report, dict):
        raise ValueError("profile report must be a JSON object")
    if report.get("schema_version") != SCHEMA_PROFILE:
        raise ValueError("profile report schema is not recognized")
    if report.get("status") != "completed":
        raise ValueError("profile experiment is incomplete")
    identity = report.get("identity")
    if (
        not isinstance(identity, dict)
        or identity.get("commit_sha") != expected_sha
        or identity.get("worktree_clean") is not True
    ):
        raise ValueError("profile report identity does not match the fixed parent SHA")
    experiment = report.get("experiment")
    if not isinstance(experiment, dict):
        raise ValueError("profile experiment contract is missing")
    if (
        experiment.get("arms") != ["profile-off", "profile-on"]
        or experiment.get("cycles_per_arm_per_pair") != 100
        or experiment.get("warmup_cycles_per_arm") != 7
        or experiment.get("randomization_seed") != EXPECTED["randomization_seed"]
        or experiment.get("observation_writer") != "disabled for both arms"
        or experiment.get("durability") != {"journal_mode": "delete", "synchronous": 2}
        or experiment.get("byte_semantics", "").find("not physical") < 0
    ):
        raise ValueError("profile report differs from the fixed experiment contract")
    orders = balanced_transaction_profile_orders(3, RANDOMIZATION_SEED)
    expected_orders = [
        ["profile-off" if arm == "profile-off" else "profile-on" for arm in order]
        for order in orders
    ]
    if experiment.get("pair_orders") != expected_orders:
        raise ValueError("profile report does not contain the fixed alternating block order")
    runs = report.get("runs")
    if not isinstance(runs, list) or len(runs) != 6:
        raise ValueError("profile report must contain six arm runs")
    expected_pairs = {f"pair-{index:02d}" for index in range(1, 4)}
    expected_arm_orders = {
        f"pair-{index:02d}": {arm: position for position, arm in enumerate(order, start=1)}
        for index, order in enumerate(orders, start=1)
    }
    seen: set[tuple[str, str]] = set()
    for run in runs:
        if not isinstance(run, dict) or run.get("status") != "completed":
            raise ValueError("profile report contains a missing or failed arm")
        block, arm = run.get("pair_block_id"), run.get("arm")
        if block not in expected_pairs or arm not in {"profile-off", "profile-on"}:
            raise ValueError("profile report contains an unexpected arm identity")
        if (block, arm) in seen:
            raise ValueError("profile report contains a duplicate arm")
        if run.get("arm_order") != expected_arm_orders[str(block)].get(str(arm)):
            raise ValueError("profile run order differs from the alternating block contract")
        seen.add((block, arm))
        run_identity = run.get("identity")
        if (
            not isinstance(run_identity, dict)
            or run_identity.get("commit_sha") != expected_sha
            or run_identity.get("worktree_clean") is not True
        ):
            raise ValueError("run identity differs from the fixed parent SHA")
        input_data = run.get("input", {})
        if (
            input_data.get("measured_cycles") != 100
            or input_data.get("warmup_cycles") != 7
            or input_data.get("measured_requests") != 300
            or input_data.get("warmup_requests") != 21
            or input_data.get("durability") != {"journal_mode": "delete", "synchronous": 2}
        ):
            raise ValueError("run input does not match the fixed durability and load contract")
        observations = run.get("observations", {})
        latency_by_type = observations.get("latency_ns_by_type", {})
        if (
            not isinstance(latency_by_type, dict)
            or set(latency_by_type) != {"observation", "submit_order", "cancel_order"}
            or any(
                not isinstance(metrics, dict)
                or metrics.get("n_observations") != 100
                or not {"p50_ns", "p95_ns", "p99_ns", "tail_status"}.issubset(metrics)
                for metrics in latency_by_type.values()
            )
        ):
            raise ValueError("run is missing expected request-type observations")
        validation = run.get("validation", {})
        if (
            validation.get("independent_recovery") is not True
            or validation.get("hash_chain_verified") is not True
            or validation.get("durability") != {"journal_mode": "delete", "synchronous": 2}
            or validation.get("trade_count") != 0
            or validation.get("active_benchmark_orders") != 0
            or validation.get("buyer_cash_minor_matches_fixture") is not True
            or validation.get("buyer_reservations_zero") is not True
            or validation.get("buyer_positions_zero") is not True
        ):
            raise ValueError("run is missing independent recovery or ledger evidence")
        instrumentation = run.get("instrumentation", {})
        if instrumentation.get("observations_enabled") is not False:
            raise ValueError("request observations must be disabled in both arms")
        profile = instrumentation.get("sqlite_transaction_stage_profile", {})
        if profile.get("enabled") is not (arm == "profile-on"):
            raise ValueError("profile instrumentation arm label is inconsistent")
        stages = profile.get("stages")
        if arm == "profile-on":
            if not isinstance(stages, dict) or set(stages) != PROFILE_STAGES:
                raise ValueError("profile-on report is missing required SQLite stages")
            for stage in stages.values():
                if not isinstance(stage, dict) or not PROFILE_FIELDS.issubset(stage):
                    raise ValueError("profile-on stage metrics are incomplete")
                if (
                    not isinstance(stage["calls"], int)
                    or stage["calls"] <= 0
                    or any(
                        not isinstance(stage[key], (int, float)) or stage[key] < 0
                        for key in ("wall_seconds", "cpu_seconds")
                    )
                    or any(
                        not isinstance(stage[key], int) or stage[key] < 0
                        for key in ("input_bytes", "output_bytes")
                    )
                ):
                    raise ValueError("profile-on stage metrics are invalid")
        elif stages is not None:
            raise ValueError("profile-off report must not expose stage measurements")
        shutdown = run.get("shutdown", {})
        if shutdown.get("worker_shutdown_complete") is not True:
            raise ValueError("run is missing graceful shutdown evidence")
        if arm == "profile-on" and any(stage["calls"] <= 0 for stage in stages.values()):
            raise ValueError("profile-on stage counters must be positive")
    if seen != {(block, arm) for block in expected_pairs for arm in ("profile-off", "profile-on")}:
        raise ValueError("profile report does not contain both arms in every block")
    validation_pairs = report.get("pair_validation")
    if (
        not isinstance(validation_pairs, list)
        or len(validation_pairs) != 3
        or any(
            not isinstance(item, dict) or item.get("status") != "valid" for item in validation_pairs
        )
    ):
        raise ValueError("profile report contains invalid or missing paired results")
    for block in expected_pairs:
        arms = {run["arm"]: run for run in runs if run["pair_block_id"] == block}
        status, _reason = _compare_pair(
            arms["profile-off"],
            arms["profile-on"],
        )
        if status != "valid":
            raise ValueError("profile-on/off response or recovered state differs")
    gates = report.get("resource_gates")
    expected_gates = {
        "preflight",
        "workspace",
        "sampled_server_rss",
        "database_file_family",
        "independent_recovery",
        "graceful_shutdown",
        "paired_semantic_equivalence",
    }
    if (
        not isinstance(gates, dict)
        or set(gates) != expected_gates
        or any(gate.get("status") != "pass" for gate in gates.values())
    ):
        raise ValueError("profile report contains failed or missing resource gates")
    serialized = str(report).lower()
    if any(needle in serialized for needle in FORBIDDEN_REPORT_TEXT):
        raise ValueError("profile report contains private request or host material")


def _validate_completed_report(report: Any, expected_sha: str) -> None:
    from marketworld.benchmarks.request_observations import balanced_transaction_profile_orders

    _validate_completed_report_basic(report, expected_sha)
    identity = report["identity"]
    if (
        re.fullmatch(r"[0-9a-f]{40}", expected_sha) is None
        or not isinstance(identity.get("python_version"), str)
        or re.fullmatch(r"3\.12\.\d+", identity["python_version"]) is None
        or not _safe_sha256(identity.get("dependency_fingerprint_sha256"))
    ):
        raise ValueError("report identity has malformed version or SHA fields")
    experiment = report["experiment"]
    for key in ("cycles_per_arm_per_pair", "warmup_cycles_per_arm", "randomization_seed"):
        if type(experiment.get(key)) is not int:
            raise ValueError("experiment integer fields must not be booleans or strings")
    exact_text = {
        "workload": "authenticated V10 observation/order/cancel loopback trace",
        "observation_writer": "disabled for both arms",
        "profile_scope": "stage metrics reset after warmup; measured transactions only",
        "interpretation": (
            "instrumentation-overhead diagnostic; profile-on latencies are not baseline data"
        ),
        "byte_semantics": (
            "stage input/output bytes are logical payload counters, not physical writes"
        ),
    }
    if any(experiment.get(key) != value for key, value in exact_text.items()):
        raise ValueError("report contains an unexpected experiment string or enum")
    if experiment.get("limitations") != PROFILE_LIMITATIONS:
        raise ValueError("report contains unexpected limitation text")
    orders = balanced_transaction_profile_orders(3, RANDOMIZATION_SEED)
    block_ids = [f"pair-{index:02d}" for index in range(1, 4)]
    validation_pairs = report["pair_validation"]
    if [item.get("pair_block_id") for item in validation_pairs] != block_ids:
        raise ValueError("pair validation IDs are not unique expected blocks")
    for run in report["runs"]:
        if (
            type(run.get("arm_order")) is not int
            or run["arm_order"]
            != orders[block_ids.index(run["pair_block_id"])].index(
                run["arm"],
            )
            + 1
        ):
            raise ValueError("run order does not match the fixed alternating sequence")
        if run["identity"].get("python_version") != identity["python_version"]:
            raise ValueError("run Python version differs from the allowlisted identity")
        input_data = run["input"]
        if any(
            type(input_data.get(key)) is not int
            for key in (
                "measured_cycles",
                "warmup_cycles",
                "measured_requests",
                "warmup_requests",
                "initial_database_bytes",
            )
        ):
            raise ValueError("input counters and fixture size must be integers")
        if (
            not _safe_sha256(input_data.get("sha256"))
            or not _safe_sha256(input_data.get("initial_database_sha256"))
            or type(input_data.get("initial_database_bytes")) is not int
            or input_data["initial_database_bytes"] <= 0
        ):
            raise ValueError("input hash or fixture byte count is malformed")
        observations = run["observations"]
        if (
            not _safe_sha256(observations.get("response_body_sha256"))
            or not _safe_sha256(observations.get("response_trace_sha256"))
            or not isinstance(observations.get("http_status_sequence"), list)
            or len(observations["http_status_sequence"]) != 300
            or any(
                type(status) is not int or status != 200
                for status in observations["http_status_sequence"]
            )
            or type(observations.get("response_body_bytes")) is not int
            or observations["response_body_bytes"] < 0
            or not _safe_number(observations.get("elapsed_seconds"), minimum=0.000001)
            or not _safe_number(
                observations.get("throughput_requests_per_second"),
                minimum=0.000001,
            )
        ):
            raise ValueError("response hashes or timing fields are malformed")
        if set(observations["latency_ns_by_type"]) != REQUEST_TYPES:
            raise ValueError("unexpected request-type measurement names")
        for metrics in observations["latency_ns_by_type"].values():
            if (
                type(metrics.get("n_observations")) is not int
                or metrics["n_observations"] != 100
                or metrics.get("tail_status") != "insufficient_tail_samples"
            ):
                raise ValueError("latency sample count or tail-status enum is invalid")
            samples = metrics.get("latency_ns")
            if (
                not isinstance(samples, list)
                or len(samples) != 100
                or any(
                    type(value) is not int or not 0 <= value <= 60_000_000_000 for value in samples
                )
            ):
                raise ValueError("latency samples must contain 100 bounded pure integers")
            if any(
                type(metrics.get(f"p{percent}_ns")) is not int
                or metrics[f"p{percent}_ns"] != _nearest_rank(samples, percent)
                for percent in (50, 95, 99)
            ):
                raise ValueError("latency percentiles do not match their integer samples")
        expected_throughput = 300 / observations["elapsed_seconds"]
        if not math.isclose(
            observations["throughput_requests_per_second"],
            expected_throughput,
            rel_tol=1e-12,
            abs_tol=1e-9,
        ):
            raise ValueError("throughput does not agree with 300 requests and elapsed time")
        validation = run["validation"]
        for key in ("head_sequence", "market_revision", "trade_count", "active_benchmark_orders"):
            if type(validation.get(key)) is not int:
                raise ValueError("recovery counters must be integers")
        if any(
            not _safe_sha256(validation.get(name))
            for name in (
                "state_fingerprint",
                "ledger_fingerprint",
                "evidence_head_sha256",
            )
        ):
            raise ValueError("recovery fingerprints are malformed")
        resources = run.get("resources", {})
        if (
            not _safe_number(resources.get("server_cpu_seconds"))
            or type(resources.get("peak_rss_sampled_bytes")) is not int
            or not 0 < resources["peak_rss_sampled_bytes"] <= 1_000_000_000
            or type(resources.get("database_file_family_after_bytes")) is not int
            or not 0 < resources["database_file_family_after_bytes"] <= 1_000_000_000
        ):
            raise ValueError("per-run resource measurements are malformed")
        profile = run["instrumentation"]["sqlite_transaction_stage_profile"]
        for stage in (profile.get("stages") or {}).values():
            if (
                type(stage.get("calls")) is not int
                or stage["calls"] <= 0
                or not _safe_number(stage.get("wall_seconds"))
                or not _safe_number(stage.get("cpu_seconds"))
                or type(stage.get("input_bytes")) is not int
                or stage["input_bytes"] < 0
                or type(stage.get("output_bytes")) is not int
                or stage["output_bytes"] < 0
            ):
                raise ValueError("stage timings, counters, or byte fields are malformed")
    gates = report["resource_gates"]
    validate_resource_gate(gates["preflight"])
    preflight = gates["preflight"]
    if any(
        type(preflight.get(key)) is not int or preflight[key] <= 0
        for key in (
            "total_memory_bytes",
            "required_available_memory_bytes",
            "required_free_bytes_per_filesystem",
        )
    ):
        raise ValueError("resource preflight memory and threshold fields are malformed")
    for key in ("sampled_server_rss", "database_file_family"):
        gate = gates[key]
        values = gate.get("observations")
        if (
            not isinstance(values, list)
            or len(values) != 6
            or any(type(value) is not int or not 0 < value <= 1_000_000_000 for value in values)
            or type(gate.get("limit_bytes")) is not int
            or gate["limit_bytes"] != 1_000_000_000
        ):
            raise ValueError(f"resource gate {key} has malformed observations")
    workspace = gates["workspace"]
    if (
        type(workspace.get("peak_sampled_bytes")) is not int
        or not 0 <= workspace["peak_sampled_bytes"] <= 1_000_000_000
        or type(workspace.get("sample_count")) is not int
        or workspace["sample_count"] <= 0
        or type(workspace.get("sampling_errors")) is not int
        or workspace["sampling_errors"] != 0
        or type(workspace.get("limit_bytes")) is not int
        or workspace["limit_bytes"] != 1_000_000_000
    ):
        raise ValueError("workspace resource measurements are malformed")


def build_profile_artifact(report: Any, *, request_id: str, expected_sha: str) -> dict[str, Any]:
    """Validate a complete run and produce a strict, privacy-filtered artifact."""
    if re.fullmatch(r"[A-Za-z0-9_-]{8,96}", request_id) is None:
        raise ValueError("request ID is malformed")
    _validate_completed_report(report, expected_sha)
    experiment = report["experiment"]
    artifact_runs: list[dict[str, Any]] = []
    for run in report["runs"]:
        observations = run["observations"].get("latency_ns_by_type", {})
        latency = {
            name: _pick(
                metrics,
                (
                    "n_observations",
                    "p50_ns",
                    "p95_ns",
                    "p99_ns",
                    "tail_status",
                    "latency_ns",
                ),
            )
            for name, metrics in observations.items()
        }
        validation = run["validation"]
        profile = run["instrumentation"]["sqlite_transaction_stage_profile"]
        artifact_runs.append(
            {
                "run_id": f"{run['pair_block_id']}-{run['arm']}",
                "pair_block_id": run["pair_block_id"],
                "arm": run["arm"],
                "arm_order": run["arm_order"],
                "status": run["status"],
                "measurements": {
                    "elapsed_seconds": run["observations"]["elapsed_seconds"],
                    "throughput_requests_per_second": run["observations"][
                        "throughput_requests_per_second"
                    ],
                    "latency_ns_by_type": latency,
                    "server_cpu_seconds": run["resources"].get("server_cpu_seconds"),
                    "peak_rss_sampled_bytes": run["resources"].get("peak_rss_sampled_bytes"),
                    "database_file_family_after_bytes": run["resources"][
                        "database_file_family_after_bytes"
                    ],
                    "sqlite_transaction_stage_profile": {
                        "enabled": profile["enabled"],
                        "stages": profile["stages"],
                    },
                },
                "validation": _pick(
                    validation,
                    (
                        "independent_recovery",
                        "hash_chain_verified",
                        "state_fingerprint",
                        "ledger_fingerprint",
                        "head_sequence",
                        "market_revision",
                        "evidence_head_sha256",
                        "durability",
                        "trade_count",
                        "active_benchmark_orders",
                        "buyer_cash_minor_matches_fixture",
                        "buyer_reservations_zero",
                        "buyer_positions_zero",
                    ),
                ),
            }
        )
    safe_gates = {
        name: _pick(
            gate,
            (
                "status",
                "peak_sampled_bytes",
                "sample_count",
                "sampling_errors",
                "limit_bytes",
                "observations",
                "available_memory_bytes",
                "required_available_memory_bytes",
                "output_filesystem_free_bytes",
                "scratch_filesystem_free_bytes",
                "temp_filesystem_free_bytes",
            ),
        )
        for name, gate in report["resource_gates"].items()
    }
    artifact = {
        "schema_version": "marketworld-sqlite-transaction-profile-artifact-v1",
        "request_id": request_id,
        "status": "completed",
        "identity": _pick(
            report["identity"],
            (
                "commit_sha",
                "worktree_clean",
                "python_version",
                "dependency_fingerprint_sha256",
            ),
        ),
        "experiment": _pick(
            experiment,
            (
                "workload",
                "arms",
                "pair_orders",
                "cycles_per_arm_per_pair",
                "warmup_cycles_per_arm",
                "randomization_seed",
                "observation_writer",
                "durability",
                "profile_scope",
                "interpretation",
                "byte_semantics",
                "limitations",
            ),
        ),
        "pair_validation": [
            _pick(pair, ("pair_block_id", "status")) for pair in report["pair_validation"]
        ],
        "resource_gates": safe_gates,
        "runs": artifact_runs,
        "artifact_allowlist": [
            "profile-report.json",
            "runs/pair-XX-profile-off.json",
            "runs/pair-XX-profile-on.json",
            "resource-check.json",
        ],
    }
    if any(needle in str(artifact).lower() for needle in FORBIDDEN_REPORT_TEXT):
        raise ValueError("filtered profile artifact contains private request material")
    if _contains_absolute_path(artifact):
        raise ValueError("filtered profile artifact contains an absolute filesystem path")
    return artifact


def build_incomplete_profile_artifact(
    report: Any,
    *,
    request_id: str,
    expected_sha: str,
    failure_code: str,
) -> dict[str, Any]:
    """Keep only non-sensitive run counts and statuses when validation fails."""
    if not re.fullmatch(r"[a-z0-9_]{1,64}", failure_code):
        failure_code = "validation_failed"
    runs = report.get("runs", []) if isinstance(report, dict) else []
    if not isinstance(runs, list):
        runs = []
    counts: dict[str, int] = {}
    for run in runs:
        status = run.get("status") if isinstance(run, dict) else "invalid_record"
        if not isinstance(status, str) or not re.fullmatch(r"[a-z_]{1,32}", status):
            status = "invalid_record"
        counts[status] = counts.get(status, 0) + 1
    return {
        "schema_version": "marketworld-sqlite-transaction-profile-artifact-v1",
        "request_id": request_id,
        "status": "incomplete",
        "identity": {"commit_sha": expected_sha},
        "failure_code": failure_code,
        "run_count": len(runs),
        "run_status_counts": counts,
        "artifact_allowlist": ["profile-report.json", "resource-check.json"],
    }

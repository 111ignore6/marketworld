import json
import tempfile
from collections import Counter
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

import marketworld.benchmarks.request_observations as benchmark
from marketworld.benchmarks.request_observations import (
    MAX_TOTAL_REQUESTS,
    OBSERVATION_FILE_LIMIT_BYTES,
    _arm_drop_reason,
    _compare_arm_group,
    _compare_pair,
    _count_jsonl_records,
    _count_v10_trades_read_only,
    _cpu_percent_for_window,
    _drop_reason,
    _flush_counts_complete,
    _safe_transaction_profile_payload,
    _start_worker,
    _stop_worker,
    _trading_cycle,
    _trading_input_sha256,
    _update_response_trace,
    _wait_for_observation_lines,
    _worker,
    _writer_shutdown_counts_complete,
    _writer_shutdown_summary,
    balanced_orders,
    balanced_three_arm_orders,
    balanced_transaction_profile_orders,
    percentile,
    run_benchmark,
    run_transaction_profile_benchmark,
)
from marketworld.benchmarks.resource_probe import linux_memory_bytes

_INTEGRATION_MIN_AVAILABLE_RAM = 4 * 1024**3
_INTEGRATION_MIN_FREE_DISK = 5 * 1024**3


def _integration_resource_block_reason(
    available_memory: int | None, output_free_disk: int | None,
    scratch_free_disk: int | None,
) -> str | None:
    if (
        available_memory is None or output_free_disk is None
        or scratch_free_disk is None
    ):
        return "available memory or required filesystem space could not be measured"
    if available_memory < _INTEGRATION_MIN_AVAILABLE_RAM:
        return "available memory is below 4 GiB"
    if (
        output_free_disk < _INTEGRATION_MIN_FREE_DISK
        or scratch_free_disk < _INTEGRATION_MIN_FREE_DISK
    ):
        return "output or scratch filesystem free space is below 5 GiB"
    return None


def test_integration_resource_preflight_fails_closed() -> None:
    assert _integration_resource_block_reason(
        4 * 1024**3, 5 * 1024**3, 5 * 1024**3,
    ) is None
    assert "memory" in str(_integration_resource_block_reason(
        1, 9 * 1024**3, 9 * 1024**3,
    ))
    assert "filesystem" in str(_integration_resource_block_reason(
        9 * 1024**3, 1, 9 * 1024**3,
    ))
    assert "filesystem" in str(_integration_resource_block_reason(
        9 * 1024**3, 9 * 1024**3, 1,
    ))
    assert _integration_resource_block_reason(
        None, 9 * 1024**3, 9 * 1024**3,
    ) is not None
    assert _integration_resource_block_reason(
        9 * 1024**3, None, 9 * 1024**3,
    ) is not None
    assert _integration_resource_block_reason(
        9 * 1024**3, 9 * 1024**3, None,
    ) is not None


@pytest.mark.skipif(not benchmark.sys.platform.startswith("linux"), reason="Linux probe only")
def test_linux_memory_probe_reports_host_and_available_memory() -> None:
    diagnostics: dict[str, object] = {}
    total_memory, available_memory = linux_memory_bytes(diagnostics=diagnostics)

    assert isinstance(total_memory, int) and total_memory > 0
    if available_memory is None:
        assert diagnostics.get("status") in {
            "host_meminfo_incomplete", "cgroup_metadata_unreadable",
            "cgroup_membership_missing", "matching_memory_mount_missing",
            "mount_hides_ancestor_limits", "v2_memory_controller_not_confirmed",
            "ancestor_file_probe_failed", "ancestor_limit_or_usage_incomplete",
        }, diagnostics
    else:
        assert isinstance(available_memory, int) and available_memory >= 0
        assert diagnostics.get("status") == "confirmed"


def test_v10_read_only_trade_count_closes_connection_before_file_removal(tmp_path) -> None:
    database_path = tmp_path / "trade-count.sqlite3"
    connection = benchmark.sqlite3.connect(database_path)
    try:
        connection.execute("CREATE TABLE action_trades (run_id TEXT NOT NULL)")
        connection.execute("INSERT INTO action_trades (run_id) VALUES (?)", ("run-a",))
        connection.commit()
    finally:
        connection.close()

    assert _count_v10_trades_read_only(database_path, "run-a") == 1

    database_path.unlink()
    assert not database_path.exists()


def _write_memory_probe_fixture(
    tmp_path, *, version: str, omit_current: bool = False,
    subtree_mount: bool = False, omit_root_files: bool = False,
    invalid_field: str | None = None, disable_controller: bool = False,
) -> tuple[Path, Path]:
    proc = tmp_path / "proc"
    sys_root = tmp_path / "root"
    (proc / "self").mkdir(parents=True)
    (proc / "meminfo").write_text(
        "MemTotal:       16384000 kB\nMemAvailable:   10240000 kB\n", encoding="ascii",
    )
    cgroup_mount = "/sys/fs/cgroup/memory" if version == "v1" else "/sys/fs/cgroup"
    mount_root = "/tenant" if version == "v1" and subtree_mount else "/"
    member_prefix = "/tenant" if version == "v1" and subtree_mount else ""
    member = f"{member_prefix}/slice/parent/child"
    (proc / "self/cgroup").write_text(
        f"5:memory:{member}\n" if version == "v1" else f"0::{member}\n",
        encoding="ascii",
    )
    fs = "cgroup cgroup rw,memory" if version == "v1" else "cgroup2 cgroup rw"
    (proc / "self/mountinfo").write_text(
        f"31 22 0:28 {mount_root} {cgroup_mount} rw - {fs}\n", encoding="ascii",
    )
    names = (
        ("memory.limit_in_bytes", "memory.usage_in_bytes")
        if version == "v1" else ("memory.max", "memory.current")
    )
    base = sys_root / cgroup_mount.lstrip("/")
    directories = [base, base / "slice", base / "slice/parent", base / "slice/parent/child"]
    limits_gib = (12, 6, 5, 8) if version == "v1" else (12, 5, 6, 8)
    for directory, limit_gib in zip(directories, limits_gib, strict=True):
        directory.mkdir(parents=True, exist_ok=True)
        if version == "v2":
            (directory / "cgroup.controllers").write_text("memory", encoding="ascii")
            (directory / "cgroup.subtree_control").write_text(
                "memory" if directory != directories[-1] and not (
                    disable_controller and directory == directories[2]
                ) else "", encoding="ascii",
            )
        if omit_root_files and directory == base:
            continue
        if version == "v1" and limit_gib == 12:
            limit = str((1 << 63) - 1)
        else:
            limit = str(limit_gib * 1024**3) if version == "v1" else f"{limit_gib * 1024**3}"
        if invalid_field == "limit" and directory == directories[2]:
            limit = "not-an-integer"
        (directory / names[0]).write_text(limit, encoding="ascii")
        if not (omit_current and directory == directories[1]):
            current = "not-an-integer" if (
                invalid_field == "current" and directory == directories[2]
            ) else str(1 * 1024**3)
            (directory / names[1]).write_text(current, encoding="ascii")
    return proc, sys_root


@pytest.mark.parametrize("version, expected_gib", [("v1", 4), ("v2", 4)])
def test_linux_memory_probe_applies_nested_cgroup_ancestor_limit(
    tmp_path, version: str, expected_gib: int,
) -> None:
    proc, sys_root = _write_memory_probe_fixture(tmp_path, version=version)

    total_memory, available_memory = linux_memory_bytes(proc, sys_root)

    assert total_memory == 16_384_000 * 1024
    assert available_memory == expected_gib * 1024**3


@pytest.mark.parametrize(
    "mode", ("missing_membership", "missing_mount", "incomplete_ancestor"),
)
def test_linux_memory_probe_fails_closed_on_unconfirmed_cgroup(
    tmp_path, mode: str,
) -> None:
    proc, sys_root = _write_memory_probe_fixture(
        tmp_path, version="v2", omit_current=mode == "incomplete_ancestor",
    )
    if mode == "missing_membership":
        (proc / "self/cgroup").write_text("", encoding="ascii")
    elif mode == "missing_mount":
        (proc / "self/mountinfo").write_text("", encoding="ascii")

    total_memory, available_memory = linux_memory_bytes(proc, sys_root)

    assert total_memory == 16_384_000 * 1024
    assert available_memory is None


def test_linux_memory_probe_fails_closed_for_subtree_mount_with_hidden_ancestors(
    tmp_path,
) -> None:
    proc, sys_root = _write_memory_probe_fixture(
        tmp_path, version="v1", subtree_mount=True,
    )

    total_memory, available_memory = linux_memory_bytes(proc, sys_root)

    assert total_memory == 16_384_000 * 1024
    assert available_memory is None


def test_linux_memory_probe_reports_expected_root_interface_absence_without_fallback(
    tmp_path,
) -> None:
    proc, sys_root = _write_memory_probe_fixture(
        tmp_path, version="v2", omit_root_files=True,
    )
    diagnostics: dict[str, object] = {}

    total_memory, available_memory = linux_memory_bytes(proc, sys_root, diagnostics)

    assert total_memory == 16_384_000 * 1024
    assert available_memory is None
    assert diagnostics["file_state"] == "missing"
    assert diagnostics["file_kind"] == "limit"
    assert diagnostics["ancestor_level"] == 3
    assert diagnostics["memory_controller_state"] == "enabled"


@pytest.mark.parametrize("field", ("limit", "current"))
def test_linux_memory_probe_reports_parse_failures_by_safe_field_enum(
    tmp_path, field: str,
) -> None:
    proc, sys_root = _write_memory_probe_fixture(
        tmp_path, version="v2", invalid_field=field,
    )
    diagnostics: dict[str, object] = {}

    _total_memory, available_memory = linux_memory_bytes(proc, sys_root, diagnostics)

    assert available_memory is None
    assert diagnostics["file_state"] == "parse_invalid"
    assert diagnostics["file_kind"] == field
    assert diagnostics["ancestor_level"] == 1


def test_linux_memory_probe_distinguishes_disabled_v2_memory_controller(tmp_path) -> None:
    proc, sys_root = _write_memory_probe_fixture(
        tmp_path, version="v2", disable_controller=True,
    )
    diagnostics: dict[str, object] = {}

    _total_memory, available_memory = linux_memory_bytes(proc, sys_root, diagnostics)

    assert available_memory is None
    assert diagnostics["status"] == "v2_memory_controller_not_confirmed"
    assert diagnostics["memory_controller_state"] == "disabled"
    assert diagnostics["memory_controller_level"] == 2


def test_linux_memory_probe_distinguishes_unreadable_cgroup_field(
    tmp_path, monkeypatch,
) -> None:
    proc, sys_root = _write_memory_probe_fixture(tmp_path, version="v2")
    unreadable = sys_root / "sys/fs/cgroup/slice/parent/memory.current"
    original_read_text = Path.read_text

    def read_text(path: Path, *args, **kwargs) -> str:
        if path == unreadable:
            raise PermissionError("fixture unreadable")
        return original_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_text)
    diagnostics: dict[str, object] = {}

    _total_memory, available_memory = linux_memory_bytes(proc, sys_root, diagnostics)

    assert available_memory is None
    assert diagnostics["file_state"] == "unreadable"
    assert diagnostics["file_kind"] == "current"
    assert diagnostics["ancestor_level"] == 1


def test_percentile_uses_nearest_rank() -> None:
    assert percentile([50, 10, 40, 20, 30], 50) == 30
    assert percentile([50, 10, 40, 20, 30], 95) == 50


def test_balanced_orders_are_reproducible_and_balanced() -> None:
    orders = balanced_orders(7, 41)

    assert orders == balanced_orders(7, 41)
    counts = Counter(orders)
    assert abs(counts[("off", "on")] - counts[("on", "off")]) == 1


def test_three_arm_orders_balance_each_arm_position() -> None:
    orders = balanced_three_arm_orders(6, 41)
    assert orders == balanced_three_arm_orders(6, 41)
    assert Counter(order[position] for order in orders for position in range(3)) == {
        "off": 6, "synchronous": 6, "batched": 6,
    }


def test_transaction_profile_orders_alternate_and_balance_positions() -> None:
    orders = balanced_transaction_profile_orders(4, 20261206)
    assert orders == balanced_transaction_profile_orders(4, 20261206)
    assert set(orders) == {
        ("profile-off", "profile-on"), ("profile-on", "profile-off"),
    }
    assert sum(order[0] == "profile-off" for order in orders) == 2
    assert sum(order[1] == "profile-off" for order in orders) == 2


def test_transaction_profile_payload_whitelists_numeric_sqlite_stages() -> None:
    payload = _safe_transaction_profile_payload({
        "sqlite_commit_sync": {
            "calls": 2, "wall_seconds": 1.5, "cpu_seconds": 0.5,
            "input_bytes": 128, "output_bytes": 128,
            "sampled_peak_rss_bytes": 123456,
        },
        "sqlite_write": {"calls": 9},
        "sql_secret": {"calls": 1},
    })
    assert payload == {
        "schema_version": benchmark.SCHEMA_SQLITE_TRANSACTION_PROFILE,
        "byte_semantics": (
            "sqlite_commit_sync input/output bytes are logical payload counters, "
            "not physical SQLite, WAL, or device writes"
        ),
        "stages": {
            "sqlite_commit_sync": {
                "calls": 2, "wall_seconds": 1.5, "cpu_seconds": 0.5,
                "input_bytes": 128, "output_bytes": 128,
            },
        },
    }


def test_profiled_worker_writes_redacted_failure_report(
    tmp_path: Path, monkeypatch,
) -> None:
    def fail_worker(*_args, **_kwargs):
        raise RuntimeError("sensitive test detail")

    monkeypatch.setattr(benchmark, "_worker_server", fail_worker)
    profile_path = tmp_path / "transaction-profile.json"
    with pytest.raises(RuntimeError, match="sensitive test detail"):
        _worker(1, None, "synchronous", None, profile_path)

    payload = json.loads(profile_path.read_text(encoding="utf-8"))
    assert payload == {
        "collection_status": "worker_failed",
        "schema_version": benchmark.SCHEMA_SQLITE_TRANSACTION_PROFILE,
        "byte_semantics": (
            "sqlite_commit_sync input/output bytes are logical payload counters, "
            "not physical SQLite, WAL, or device writes"
        ),
        "stages": {},
    }


def test_transaction_profile_runner_records_failed_preflight(
    tmp_path: Path, monkeypatch,
) -> None:
    monkeypatch.setattr(benchmark, "_memory_bytes", lambda: (16 * 1024**3, 1 * 1024**3))
    output = tmp_path / "profile-output"
    result = run_transaction_profile_benchmark(
        output, pairs=1, cycles=1, warmup_cycles=0,
    )
    assert result["status"] == "incomplete"
    assert result["runs"] == []
    gate = result["resource_gates"]["preflight"]
    assert gate["total_memory_bytes"] == 16 * 1024**3
    assert gate["available_memory_bytes"] == 1 * 1024**3
    assert gate["required_available_memory_bytes"] == 4 * 1024**3
    assert isinstance(gate["output_filesystem_free_bytes"], int)
    assert isinstance(gate["scratch_filesystem_free_bytes"], int)
    assert gate["required_free_bytes_per_filesystem"] == 5 * 1024**3
    assert gate["status"] == "fail_closed"
    report = json.loads(
        (output / "transaction-profile-report.json").read_text(encoding="utf-8")
    )
    assert report["resource_gates"]["preflight"] == gate
    assert all(
        item["status"] == "not_run"
        for key, item in report["resource_gates"].items() if key != "preflight"
    )


@pytest.mark.parametrize("scratch_free", (1 * 1024**3, None))
def test_transaction_profile_preflight_checks_temp_volume_and_fails_closed(
    tmp_path: Path, monkeypatch, scratch_free: int | None,
) -> None:
    monkeypatch.setattr(benchmark, "_memory_bytes", lambda: (16 * 1024**3, 8 * 1024**3))
    temp_root = Path(tempfile.gettempdir())

    def fake_disk_usage(path):
        if Path(path) == temp_root:
            if scratch_free is None:
                raise OSError("unavailable")
            return SimpleNamespace(free=scratch_free)
        return SimpleNamespace(free=8 * 1024**3)

    monkeypatch.setattr(benchmark.shutil, "disk_usage", fake_disk_usage)
    output = tmp_path / f"profile-output-{scratch_free}"
    result = run_transaction_profile_benchmark(
        output, pairs=1, cycles=1, warmup_cycles=0,
    )
    gate = result["resource_gates"]["preflight"]
    assert result["status"] == "incomplete"
    assert gate["output_filesystem_free_bytes"] == 8 * 1024**3
    assert gate["scratch_filesystem_free_bytes"] == scratch_free
    assert gate["status"] == "fail_closed"


def test_three_arm_gate_requires_matching_responses_and_all_arms() -> None:
    run = {
        "status": "completed",
        "input": {"sha256": "input"},
        "observations": {
            "http_status_sequence": [200], "response_body_sha256": "body",
            "response_body_bytes": 12, "response_trace_sha256": "trace",
            "warmup": {"response_trace_sha256": "warmup-trace"},
        },
    }
    arms = {name: deepcopy(run) for name in ("off", "synchronous", "batched")}
    assert _compare_arm_group(arms) == ("valid", "responses matched across all arms")
    arms["batched"]["observations"]["response_body_sha256"] = "different"
    assert _compare_arm_group(arms)[0] == "invalid"
    assert _compare_arm_group({"off": run})[0] == "incomplete"


def test_trading_workload_fingerprint_is_repeatable_and_scope_sensitive() -> None:
    fingerprint = _trading_input_sha256(4, 2)

    assert len(fingerprint) == 64
    assert fingerprint == _trading_input_sha256(4, 2)
    assert fingerprint != _trading_input_sha256(5, 2)
    assert fingerprint != _trading_input_sha256(4, 3)


def test_response_trace_hash_frames_each_response_and_status() -> None:
    left = benchmark.hashlib.sha256()
    right = benchmark.hashlib.sha256()
    _update_response_trace(left, ordinal=0, request_type="x", status=200, body=b"ab")
    _update_response_trace(left, ordinal=1, request_type="x", status=200, body=b"c")
    _update_response_trace(right, ordinal=0, request_type="x", status=200, body=b"a")
    _update_response_trace(right, ordinal=1, request_type="x", status=200, body=b"bc")
    assert left.digest() != right.digest()
    changed_status = benchmark.hashlib.sha256()
    _update_response_trace(
        changed_status, ordinal=0, request_type="x", status=201, body=b"ab",
    )
    _update_response_trace(
        changed_status, ordinal=1, request_type="x", status=200, body=b"c",
    )
    assert left.digest() != changed_status.digest()


def test_trading_cycle_uses_authenticated_observation_submit_cancel_sequence() -> None:
    class FakeResponse:
        def __init__(self, body: bytes) -> None:
            self.status = 200
            self._body = body

        def read(self) -> bytes:
            return self._body

    class FakeConnection:
        def __init__(self) -> None:
            self.requests: list[tuple[str, str, bytes | None, dict[str, str]]] = []
            self._responses = iter((
                b"{\"observation\":true}",
                b"{\"accepted\":true,\"trades\":[]}",
                b"{\"accepted\":true,\"cancelled_order_id\":\"mw-measure-000007\"}",
            ))

        def request(self, method, path, body=None, headers=None) -> None:
            self.requests.append((method, path, body, headers or {}))

        def getresponse(self) -> FakeResponse:
            return FakeResponse(next(self._responses))

    connection = FakeConnection()
    cycle = _trading_cycle(connection, {"buyer": "synthetic-token"}, "measure", 7)

    assert [row[0] for row in cycle] == [
        "observation", "submit_order", "cancel_order",
    ]
    assert [row[0] for row in connection.requests] == ["GET", "POST", "POST"]
    assert connection.requests[0][1].endswith("/observation")
    assert connection.requests[1][1].endswith("/orders")
    assert connection.requests[2][1].endswith("/orders/mw-measure-000007/cancel")
    assert all(
        request[3]["Authorization"] == "Bearer synthetic-token"
        for request in connection.requests
    )
    request_body = connection.requests[1][2]
    assert request_body is not None
    assert b"price_ticks" in request_body


def test_transaction_pair_gate_requires_exact_recovered_state() -> None:
    arm = {
        "status": "completed",
        "input": {"sha256": "trace", "initial_database_sha256": "fixture",
                  "durability": {"journal_mode": "delete", "synchronous": 2}},
        "observations": {
            "http_status_sequence": [200], "response_body_sha256": "response",
            "response_body_bytes": 12, "response_trace_sha256": "trace",
            "warmup": {"response_trace_sha256": "warmup-trace"},
        },
        "validation": {
            "independent_recovery": True, "hash_chain_verified": True,
            "state_fingerprint": "state-a", "ledger_fingerprint": "ledger-a",
            "evidence_head_sha256": "head-a",
        },
    }
    other = deepcopy(arm)

    assert _compare_pair(arm, other) == ("valid", "responses matched")
    other["validation"]["ledger_fingerprint"] = "ledger-b"
    assert _compare_pair(arm, other)[0] == "invalid"


def test_flush_gate_requires_exact_accept_write_and_zero_unknown() -> None:
    exact = {
        "barrier_expected": 3, "barrier_complete": 1,
        "accepted": 3, "written": 3, "dropped": 0,
        "shutdown_inflight_unknown": 0,
    }
    assert _flush_counts_complete(exact, 3)
    assert not _flush_counts_complete({**exact, "accepted": 2}, 3)
    assert not _flush_counts_complete({**exact, "written": 2}, 3)
    assert not _flush_counts_complete({**exact, "dropped": 1}, 3)
    assert not _flush_counts_complete({**exact, "shutdown_inflight_unknown": 1}, 3)
    assert _writer_shutdown_counts_complete(exact, 3)
    assert not _writer_shutdown_counts_complete(None, 3)


def test_shutdown_summary_parses_only_fixed_counter_payload() -> None:
    assert _writer_shutdown_summary(
        'unrelated private text\nRequest observation writer summary: '
        '{"accepted": 3, "written": 3, "dropped": 0}\n'
    ) == {"accepted": 3, "written": 3, "dropped": 0}
    assert _writer_shutdown_summary(
        'Request observation writer summary: {"unexpected": "private"}\n'
    ) is None


def test_benchmark_rejects_load_over_safety_cap(tmp_path) -> None:
    with pytest.raises(ValueError, match="safety cap"):
        run_benchmark(tmp_path / "new", requests=10_000, pairs=6)

    assert not (tmp_path / "new").exists()


def test_benchmark_preserves_nonempty_output_directory(tmp_path) -> None:
    output = tmp_path / "existing"
    output.mkdir()
    original = output / "keep.json"
    original.write_text("user data", encoding="utf-8")

    with pytest.raises(ValueError, match="new or empty"):
        run_benchmark(output, requests=1, pairs=1)

    assert original.read_text(encoding="utf-8") == "user data"


@pytest.mark.parametrize("workload", ("protocol", "trading"))
@pytest.mark.parametrize(("status", "expected_code"), (("completed", 0), ("incomplete", 1)))
def test_cli_exit_codes_for_protocol_and_trading(
    tmp_path, monkeypatch, workload: str, status: str, expected_code: int,
) -> None:
    monkeypatch.setattr(benchmark, "run_benchmark", lambda *_args, **_kwargs: {
        "status": status, "runs": [],
    })
    args = ["run", "--output-dir", str(tmp_path / f"{workload}-{status}")]
    if workload == "trading":
        args.extend(("--workload", "trading", "--arms", "off", "synchronous", "batched"))

    assert benchmark.main(args) == expected_code


def test_worker_bind_failure_does_not_start_process_or_leave_log(tmp_path, monkeypatch) -> None:
    def fail_bind() -> int:
        raise OSError("loopback bind denied")

    monkeypatch.setattr(benchmark, "_free_loopback_port", fail_bind)

    with pytest.raises(OSError, match="loopback bind denied"):
        _start_worker(False, tmp_path)

    assert not (tmp_path / "server.log").exists()


def test_three_arm_report_is_incomplete_if_any_arm_is_incomplete(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(benchmark, "_require_formal_identity", lambda: {
        "commit_sha": "abc", "branch": "task", "worktree_clean": True,
    })

    def fake_execute_arm(*, arm: str, run_id: str, block_id: str, **kwargs):
        del kwargs
        return {
            "run_id": run_id,
            "pair_block_id": block_id,
            "arm": arm,
            "status": "incomplete" if arm == "batched" else "completed",
            "input": {"sha256": "same"},
            "observations": {
                "http_status_sequence": [200],
                "response_body_sha256": "same",
                "response_body_bytes": 10,
            },
        }

    monkeypatch.setattr(benchmark, "_execute_arm", fake_execute_arm)
    result = run_benchmark(
        tmp_path / "incomplete-three-arm", requests=1, pairs=1, warmup=0,
        arms=("off", "synchronous", "batched"),
    )

    assert result["status"] == "incomplete"
    assert result["pair_validation"] == [{
        "pair_block_id": "pair-01",
        "status": "incomplete",
        "reason": "one or more arms did not complete",
    }]


def test_total_request_limit_constant_is_conservative() -> None:
    assert MAX_TOTAL_REQUESTS == 100_000


def test_pair_gate_requires_equal_status_sequence_and_body_hash() -> None:
    baseline = {
        "status": "completed",
        "input": {"sha256": "input"},
        "observations": {
            "http_status_sequence": [200, 200],
            "response_body_sha256": "body",
            "response_body_bytes": 12,
            "response_trace_sha256": "trace",
            "warmup": {"response_trace_sha256": "warmup-trace"},
        },
    }
    candidate = {
        "status": "completed",
        "input": {"sha256": "input"},
        "observations": {
            "http_status_sequence": [200, 200],
            "response_body_sha256": "body",
            "response_body_bytes": 12,
            "response_trace_sha256": "trace",
            "warmup": {"response_trace_sha256": "warmup-trace"},
        },
    }

    assert _compare_pair(baseline, candidate) == ("valid", "responses matched")
    candidate["observations"]["response_body_sha256"] = "different"
    assert _compare_pair(baseline, candidate)[0] == "invalid"
    candidate["status"] = "incomplete"
    assert _compare_pair(baseline, candidate)[0] == "incomplete"


def test_drop_reason_uses_measured_file_state_only(tmp_path) -> None:
    assert _drop_reason(10, 10, 0) is None
    assert _drop_reason(10, 9, 100) == "unclassified_append_or_capacity_failure"
    assert _drop_reason(10, 9, OBSERVATION_FILE_LIMIT_BYTES - 1024) == (
        "probable_file_size_limit"
    )
    assert _arm_drop_reason(False, 10, 0, 0) is None
    assert not _wait_for_observation_lines(
        tmp_path / "missing.jsonl", 1, 0.01
    )


def test_partial_jsonl_tail_is_not_counted_as_a_written_record(tmp_path) -> None:
    output = tmp_path / "requests.jsonl"
    partial = b'{"incomplete":'
    output.write_bytes(b'{"complete":true}\n' + partial)

    complete, partial_bytes = _count_jsonl_records(output)

    assert complete == 1
    assert partial_bytes == len(partial)
    assert 2 - complete == 1  # one expected sample remains dropped


def test_cpu_percent_uses_its_recorded_window_not_flush_tail() -> None:
    cpu_ns = 250_000_000
    cpu_window_wall_ns = 1_250_000_000
    response_elapsed_ns = 1_000_000_000
    flush_tail_ns = 5_000_000_000

    cpu_percent = _cpu_percent_for_window(cpu_ns, cpu_window_wall_ns)

    assert cpu_percent == 20.0
    assert cpu_percent != 100 * cpu_ns / response_elapsed_ns
    assert cpu_percent != 100 * cpu_ns / (response_elapsed_ns + flush_tail_ns)


def test_dirty_worktree_cannot_start_formal_measurement(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(benchmark, "_git_identity", lambda: {
        "commit_sha": "abc", "branch": "task", "worktree_clean": False,
    })

    with pytest.raises(ValueError, match="clean Git worktree"):
        run_benchmark(tmp_path / "new", requests=1, pairs=1, warmup=0)

    assert not (tmp_path / "new").exists()


def test_stop_worker_kills_after_terminate_timeout() -> None:
    class StuckWorker:
        alive = True
        terminate_calls = 0
        kill_calls = 0
        wait_calls = 0

        def poll(self):
            return None if self.alive else 0

        def terminate(self):
            self.terminate_calls += 1

        def wait(self, timeout):
            del timeout
            self.wait_calls += 1
            if self.wait_calls == 1:
                raise benchmark.subprocess.TimeoutExpired("server", 5)
            return 0

        def kill(self):
            self.kill_calls += 1
            self.alive = False

    process = StuckWorker()

    _stop_worker(process)  # type: ignore[arg-type]

    assert process.terminate_calls == 1
    assert process.kill_calls == 1
    assert process.wait_calls == 2


def test_start_worker_preserves_startup_exception_during_cleanup(tmp_path, monkeypatch) -> None:
    class StuckWorker:
        alive = True
        waits = 0

        @property
        def pid(self):
            return 123

        def poll(self):
            return None if self.alive else 0

        def terminate(self):
            return None

        def wait(self, timeout):
            del timeout
            self.waits += 1
            if self.waits == 1:
                raise benchmark.subprocess.TimeoutExpired("server", 5)
            return 0

        def kill(self):
            self.alive = False

    process = StuckWorker()
    startup_error = RuntimeError("startup evidence")
    monkeypatch.setattr(benchmark, "_free_loopback_port", lambda: 12345)
    monkeypatch.setattr(benchmark.subprocess, "Popen", lambda *_args, **_kwargs: process)
    monkeypatch.setattr(benchmark, "_wait_for_server", lambda *_args: (_ for _ in ()).throw(
        startup_error
    ))

    with pytest.raises(RuntimeError) as raised:
        _start_worker(False, tmp_path)

    assert raised.value is startup_error
    assert process.alive is False


def test_cleanup_failure_adds_safe_note_without_replacing_original() -> None:
    class UnstoppableWorker:
        def poll(self):
            return None

        def terminate(self):
            return None

        def wait(self, timeout):
            raise benchmark.subprocess.TimeoutExpired("server", timeout)

        def kill(self):
            raise PermissionError("OS-specific detail must not be exposed")

    original = RuntimeError("primary startup failure")
    benchmark._stop_worker_preserving_error(
        UnstoppableWorker(), original,  # type: ignore[arg-type]
    )

    assert str(original) == "primary startup failure"
    assert original.__notes__ == [
        "Uvicorn worker cleanup failed after terminate/kill escalation; "
        "inspect the preserved server log and process state."
    ]


@pytest.mark.integration
def test_real_loopback_observation_worker_smoke(tmp_path) -> None:
    import http.client
    import json

    run_dir = tmp_path / "one-request"
    run_dir.mkdir()
    process, port, observation_file, _ = _start_worker(True, run_dir)
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", "/api/v1/protocol")
        response = connection.getresponse()
        body = response.read()
        assert _wait_for_observation_lines(observation_file, 1)
    finally:
        connection.close()
        _stop_worker(process)

    assert response.status == 200
    assert json.loads(body)["protocol_version"] == "1.1"
    assert observation_file is not None
    rows = [json.loads(line) for line in observation_file.read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["route"] == "/api/v1/protocol"


@pytest.mark.integration
def test_real_v10_three_arm_short_trace_recovers_and_passes_gates(tmp_path) -> None:
    _total_memory, available_memory = benchmark._memory_bytes()
    try:
        output_free_disk = benchmark.shutil.disk_usage(tmp_path).free
    except OSError:
        output_free_disk = None
    try:
        scratch_free_disk = benchmark.shutil.disk_usage(
            Path(tempfile.gettempdir())
        ).free
    except OSError:
        scratch_free_disk = None
    blocked = _integration_resource_block_reason(
        available_memory, output_free_disk, scratch_free_disk,
    )
    if blocked is not None:
        pytest.skip(f"real V10 integration requires 4 GiB available RAM and 5 GiB disk: {blocked}")

    output = tmp_path / "v10-three-arm"
    result = run_benchmark(
        output, workload="trading", trading_cycles=1, trading_warmup_cycles=1,
        pairs=1, seed=20261206, sample_interval_ms=50,
        arms=("off", "synchronous", "batched"),
    )

    assert result["status"] == "completed"
    assert result["experiment"]["workload"] == "trading"
    assert result["pair_validation"] == [{
        "pair_block_id": "pair-01", "status": "valid",
        "reason": "responses matched across all arms",
    }]
    assert all(gate["status"] == "pass" for gate in result["resource_gates"].values())
    runs = result["runs"]
    assert len(runs) == 3
    for run in runs:
        assert run["schema_version"] == benchmark.SCHEMA_TRADING_THREE_ARM
        assert run["status"] == "completed"
        assert run["validation"]["independent_recovery"] is True
        assert run["validation"]["hash_chain_verified"] is True
        assert run["validation"]["durability"] == {
            "journal_mode": "delete", "synchronous": 2,
        }
        assert run["validation"]["trade_count"] == 0
        assert run["validation"]["active_benchmark_orders"] == 0
        assert run["observations"]["warmup"]["n_observations"] == 3
        assert len(run["observations"]["warmup"]["response_trace_sha256"]) == 64
        assert len(run["observations"]["response_trace_sha256"]) == 64
        for request_type in ("observation", "submit_order", "cancel_order"):
            samples = run["observations"]["latency_ns_by_type"][request_type]
            assert samples["n_observations"] == 1
            assert samples["tail_status"] == "insufficient_tail_samples"
    report_text = (output / "report.json").read_text(encoding="utf-8")
    assert "Bearer " not in report_text
    assert "mw-measure-000000" not in report_text
    assert "Idempotency-Key" not in report_text
    assert "price_ticks" not in report_text
    assert not list(output.rglob("*.sqlite3"))

    profile_output = tmp_path / "v10-transaction-profile"
    profile_result = run_transaction_profile_benchmark(
        profile_output, cycles=1, warmup_cycles=1, pairs=1,
        seed=20261206, sample_interval_ms=50,
    )
    assert profile_result["status"] == "completed"
    assert profile_result["pair_validation"] == [{
        "pair_block_id": "pair-01", "status": "valid",
        "reason": "responses matched",
    }]
    assert all(
        gate["status"] == "pass"
        for gate in profile_result["resource_gates"].values()
    )
    profile_runs = {run["arm"]: run for run in profile_result["runs"]}
    assert set(profile_runs) == {"profile-off", "profile-on"}
    assert all(run["instrumentation"]["observations_enabled"] is False
               for run in profile_result["runs"])
    off_profile = profile_runs["profile-off"]["instrumentation"][
        "sqlite_transaction_stage_profile"
    ]
    on_profile = profile_runs["profile-on"]["instrumentation"][
        "sqlite_transaction_stage_profile"
    ]
    assert off_profile["enabled"] is False and off_profile["stages"] is None
    assert on_profile["enabled"] is True
    assert on_profile["metrics_reset_after_warmup"] is True
    assert on_profile["stage_rss_workspace_reported"] is False
    assert set(on_profile["stages"]) == {
        "sqlite_store_lock_wait", "sqlite_begin_immediate",
        "sqlite_transaction_body", "sqlite_commit_sync",
    }
    assert all(stage["calls"] > 0 for stage in on_profile["stages"].values())
    profile_text = (
        profile_output / "transaction-profile-report.json"
    ).read_text(encoding="utf-8")
    assert "python_executable" not in profile_text
    assert "Bearer " not in profile_text
    assert "Idempotency-Key" not in profile_text
    assert not list(profile_output.rglob("*.sqlite3"))

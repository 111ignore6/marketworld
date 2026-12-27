"""Failure evidence stays bounded and never republishes raw worker logs."""
from __future__ import annotations

import json
from pathlib import Path
from time import monotonic

from control_batch_diagnostics import _watchdog_stacks, batch_diagnostics

from marketworld.control.registry import RunRegistry


def test_safe_diagnostic_snapshot(tmp_path: Path) -> None:
    secret = "example-private-token-and-seed"
    with RunRegistry(tmp_path / "registry") as registry:
        record = registry.create(request_id="diagnostic-test", config={"secret": secret})
        workspace = Path(record.workspace)
        trial = workspace / "batch" / "trial-0001"
        world = trial / "world"
        world.mkdir(parents=True)
        (world / "manifest.json").write_text(secret)
        (world / "market.sqlite3").write_bytes(b"123")
        (trial / "result.json").write_text(json.dumps({
            "status": "scored", "wall_seconds": 7.4, "secret": secret,
        }))
        (workspace / "worker.stdout.log").write_text(secret)
        stderr = workspace / "worker.stderr.log"
        stderr.write_text(
            f"private traceback text: {secret}\n"
            "Timeout (0:00:10)!\n"
            "Thread 0x000001 (most recent call first):\n"
            '  File "C:\\app\\marketworld\\scenarios\\windows.py", line 278 in run_windows\n'
            f'    raise RuntimeError("{secret}")\n'
            f'  File "/private/{secret}.py", line 1, in hidden\n'
            '  File "C:\\Python\\Lib\\queue.py", line 191 in get\n',
            encoding="utf-8",
        )
        result = batch_diagnostics(registry, record.run_id, monotonic())
        assert secret not in result
        view = json.loads(result)
        assert view["control_state"] == "queued"
        assert view["trials"] == [{
            "trial": "trial-0001", "result": True, "world_manifest": True,
            "world_report": False, "database_bytes": 3, "wal_bytes": None,
            "status": "scored", "wall_seconds": 7.4,
        }]
        assert view["worker_watchdog_stacks"] == [
            "watchdog timeout", "thread", "windows.py:278 run_windows", "queue.py:191 get",
        ]
        assert _watchdog_stacks(workspace / "missing") == []

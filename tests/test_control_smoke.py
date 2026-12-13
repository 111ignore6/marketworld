"""End-to-end control-plane smoke: register, run, isolate, collect, verify."""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from marketworld.control.artifacts import ArtifactManager
from marketworld.control.registry import RunRecord, RunRegistry, RunState
from marketworld.control.worker import Supervisor, WorkerSpec

SUCCESS_SCRIPT = """
import json, pathlib
pathlib.Path('report.json').write_text(json.dumps({'fills': 5}), encoding='utf-8')
pathlib.Path('metrics.csv').write_text('metric,value\\nfills,5\\n', encoding='utf-8')
print('done')
"""

FAILURE_SCRIPT = """
import pathlib, sys
pathlib.Path('partial.log').write_text('half written\\n', encoding='utf-8')
sys.stderr.write('boom\\n')
raise SystemExit(2)
"""


def _spec_for(record: RunRecord) -> WorkerSpec:
    script = record.config["script"]
    assert isinstance(script, str)
    return WorkerSpec(command=(sys.executable, "-c", script))


@pytest.fixture()
def registry(tmp_path: Path) -> Iterator[RunRegistry]:
    instance = RunRegistry(tmp_path)
    try:
        yield instance
    finally:
        instance.close()


def test_two_experiments_run_and_stay_isolated(registry: RunRegistry, tmp_path: Path) -> None:
    good = registry.create(request_id="exp-good", config={"script": SUCCESS_SCRIPT})
    bad = registry.create(request_id="exp-bad", config={"script": FAILURE_SCRIPT})
    supervisor = Supervisor(registry, spec_for=_spec_for, max_parallel=2)
    try:
        assert supervisor.run_until_idle(max_seconds=60)
    finally:
        supervisor.shutdown()

    assert registry.get(good.run_id).state is RunState.COMPLETED
    failed = registry.get(bad.run_id)
    assert failed.state is RunState.FAILED
    assert failed.failure_code == "worker_exit_2"
    assert Path(good.workspace) != Path(failed.workspace)

    manager = ArtifactManager(registry)
    manifest = manager.collect(good.run_id)
    names = {entry["path"] for entry in manifest["artifacts"]}
    assert {"report.json", "metrics.csv", "worker.stdout.log"} <= names
    assert not any(name.startswith("partial") for name in names)
    assert manager.verify(good.run_id) == []

    report = json.loads((Path(good.workspace) / "report.json").read_text(encoding="utf-8"))
    assert report == {"fills": 5}
    assert (Path(failed.workspace) / "partial.log").is_file()

    failed_manifest = manager.collect(failed.run_id)
    assert "partial.log" in {entry["path"] for entry in failed_manifest["artifacts"]}
    assert "report.json" not in {entry["path"] for entry in failed_manifest["artifacts"]}


def test_registry_recovers_after_a_supervisor_disappears(
    registry: RunRegistry, tmp_path: Path
) -> None:
    script = "import time; time.sleep(30)"
    record = registry.create(request_id="exp-crash", config={"script": script})
    supervisor = Supervisor(registry, spec_for=_spec_for)
    supervisor.tick()
    assert registry.get(record.run_id).state is RunState.RUNNING
    supervisor.shutdown()
    registry.close()

    reopened = RunRegistry(tmp_path)
    try:
        # A clean shutdown already moved the run to interrupted, so recovery has
        # nothing stale to fix; the crash path is covered by
        # tests/test_control_recovery_kill.py, which kills a live supervisor.
        assert reopened.get(record.run_id).state is RunState.INTERRUPTED
        assert reopened.recover(stale_after_seconds=0.001) == []
    finally:
        reopened.close()

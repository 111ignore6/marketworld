"""Hash-chained audit log: verification, tamper detection and exposure."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from marketworld.control.api import build_control_router
from marketworld.control.cli import main
from marketworld.control.registry import (
    GENESIS_HASH,
    AuditChainBroken,
    RunRegistry,
)


@pytest.fixture()
def root(tmp_path: Path) -> Path:
    return tmp_path / "control"


@pytest.fixture()
def registry(root: Path) -> Iterator[RunRegistry]:
    instance = RunRegistry(root)
    try:
        yield instance
    finally:
        instance.close()


def _seed(registry: RunRegistry) -> str:
    record = registry.create(request_id="req-1", config={"seed": 5})
    registry.transition(record.run_id, "start")
    registry.transition(record.run_id, "complete")
    return record.run_id


def test_chain_is_valid_and_linked(registry: RunRegistry) -> None:
    run_id = _seed(registry)

    summary = registry.audit_summary()
    events = registry.events(run_id)

    assert summary["intact"] is True
    assert len(str(summary["head"])) == 64
    assert summary["events"] == 3
    assert events[0].prev_hash == GENESIS_HASH
    for previous, current in zip(events, events[1:], strict=False):
        assert current.prev_hash == previous.entry_hash


def test_tampering_with_an_event_breaks_the_chain(root: Path) -> None:
    with RunRegistry(root) as registry:
        _seed(registry)
        assert registry.audit_summary()["intact"] is True

        connection = sqlite3.connect(root / "control.sqlite3")
        try:
            connection.execute(
                "UPDATE run_events SET detail_json = ? WHERE sequence = 2",
                ('{"from":"queued","to":"cancelled"}',),
            )
            connection.commit()
        finally:
            connection.close()

        with pytest.raises(AuditChainBroken):
            registry.verify_audit_chain()


def test_chain_survives_reopen(root: Path) -> None:
    with RunRegistry(root) as registry:
        _seed(registry)
        head = registry.audit_head()

    with RunRegistry(root) as reopened:
        assert reopened.verify_audit_chain() == head


def test_api_reports_intact_and_broken_chains(root: Path) -> None:
    registry = RunRegistry(root)
    try:
        app = FastAPI()
        app.include_router(build_control_router(registry))
        _seed(registry)
        with TestClient(app) as client:
            healthy = client.get("/control/runs/audit")
            assert healthy.status_code == 200
            assert healthy.json()["intact"] is True
            assert healthy.json()["events"] == 3

            connection = sqlite3.connect(root / "control.sqlite3")
            try:
                connection.execute(
                    "UPDATE run_events SET kind = 'forged' WHERE sequence = 1"
                )
                connection.commit()
            finally:
                connection.close()

            broken = client.get("/control/runs/audit")
            assert broken.status_code == 409
            assert "sequence" in broken.json()["detail"]
    finally:
        registry.close()


def test_cli_audit_reports_the_chain(
    root: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["--root", str(root), "create", "--request-id", "req-1"]) == 0
    capsys.readouterr()

    assert main(["--root", str(root), "audit"]) == 0
    payload = json.loads(capsys.readouterr().out)

    assert payload["intact"] is True
    assert payload["events"] == 1
    assert len(payload["head"]) == 64

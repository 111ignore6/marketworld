"""Actual V10 coalescing tests with concurrent participant HTTP requests."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from test_group_commit import candidate
from test_v10_api import BASE, CONTROL, OPERATOR, auth, order

from marketworld.api.app import create_app
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import _HybridWriteStore
from marketworld.storage.sqlite import StorageError


def test_concurrent_retries_conflicts_and_isolation(tmp_path: Path) -> None:
    path, buyer, seller = candidate(tmp_path)
    with TestClient(create_app(
        v10_path=path, operator_token=OPERATOR, action_group_size=4, action_wait_seconds=0.05,
    )) as client:
        assert order(client, seller, "ask", "sell").json()["accepted"]
        barrier = Barrier(5)

        def request(i):
            barrier.wait(timeout=10)
            if i == 4:
                return order(client, "invalid-token", "unauthorized", "buy")
            return order(client, buyer, "bid" if i < 3 else "other", "buy",
                         qty=2 if i == 2 else 1)

        with ThreadPoolExecutor(max_workers=5) as pool:
            replies = list(pool.map(request, range(5)))
        assert replies[3].status_code == 200
        assert replies[4].status_code == 401
        assert {reply.status_code for reply in replies[:3]} == {200, 409}
        # Either payload may win; all successful duplicates must be identical.
        accepted = [reply.json() for reply in replies[:3] if reply.status_code == 200]
        assert all(receipt == accepted[0] for receipt in accepted)
        assert client.get(BASE + "/receipts/bid", headers=auth(seller)).status_code == 404
        stats = client.get(CONTROL + "/run", headers=auth(OPERATOR)).json()["admission"]
        assert stats["largest_group"] >= 2
        assert stats["actions"] == 6
        assert stats["groups"] < stats["actions"]
        assert client.get("/health").status_code == 200
    before = recover_hybrid(path)
    with TestClient(create_app(v10_path=path)) as client:
        assert client.get(BASE + "/receipts/bid", headers=auth(buyer)).json() == accepted[0]
    assert recover_hybrid(path) == before


def test_group_commit_failure_rolls_back_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, buyer, _ = candidate(tmp_path)
    before = recover_hybrid(path)
    original = _HybridWriteStore.action_group

    @contextmanager
    def fail_at_commit(self):
        with original(self):
            yield
            raise StorageError("injected precommit failure")

    with TestClient(create_app(
        v10_path=path, action_group_size=2, action_wait_seconds=0.05,
    )) as client:
        barrier = Barrier(2)

        def request(i):
            barrier.wait(timeout=10)
            return order(client, buyer, f"bid-{i}", "buy")

        with monkeypatch.context() as patch:
            patch.setattr(_HybridWriteStore, "action_group", fail_at_commit)
            with ThreadPoolExecutor(max_workers=2) as pool:
                replies = list(pool.map(request, range(2)))
            assert all(reply.status_code == 503 for reply in replies)
            assert all("accepted" not in reply.json() for reply in replies)
            assert client.get("/health").status_code == 503
    assert recover_hybrid(path) == before
    with TestClient(create_app(v10_path=path)) as client:
        for i in range(2):
            assert client.get(BASE + f"/receipts/bid-{i}", headers=auth(buyer)).status_code == 404
            assert order(client, buyer, f"bid-{i}", "buy").json()["accepted"]

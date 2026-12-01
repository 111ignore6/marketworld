"""Durable private execution feed: exact paging, passive fills and restart."""

from pathlib import Path

from fastapi.testclient import TestClient

from marketworld.api.app import create_app
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.sqlite import SQLiteStore

RUN = "fill-feed"


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_private_feed_multifill_cursor_restart_and_privacy(tmp_path: Path) -> None:
    path = tmp_path / "market.sqlite3"
    store = SQLiteStore(path)
    try:
        manager = RunManager(store)
        manager.create_run(ExperimentConfig(
            RUN, 42, (InstrumentSpec("ACME", "Acme", initial_price_ticks=100),), 10,
        ))
        buyer = manager.register_participant(RUN, "buyer", cash_minor=10000)
        seller = manager.register_participant(RUN, "seller", positions={"ACME": 10})
        outsider = manager.register_participant(RUN, "outsider")
        no_read = manager.register_participant(RUN, "no-read", scopes=("market:trade",))
        manager.start_run(RUN)
        sp = manager.authenticate(RUN, seller)
        bp = manager.authenticate(RUN, buyer)
        for i in range(2):
            assert manager.submit_order(
                sp, f"ask-{i}", f"private-ask-{i}", "ACME", Side.SELL, 100, 1,
            ).accepted
        assert manager.submit_order(
            bp, "take", "private-bid", "ACME", Side.BUY, 100, 2,
        ).accepted
        client = TestClient(create_app(manager))
        url = f"/api/v1/runs/{RUN}/fills"
        first = client.get(url, params={"limit": 1}, headers=auth(seller)).json()
        assert first["has_more"] is True
        assert len(first["fills"]) == 1
        assert first["fills"][0]["side"] == "sell"
        assert first["fills"][0]["order_id"] == "private-ask-0"
        assert "buyer" not in str(first)
        assert "private-bid" not in str(first)
        buyer_page = client.get(url, headers=auth(buyer)).json()
        assert len(buyer_page["fills"]) == 2
        assert all(row["order_id"] == "private-bid" for row in buyer_page["fills"])
        assert client.get(url, headers=auth(outsider)).json()["fills"] == []
        assert client.get(url, headers=auth(no_read)).status_code == 403
        assert client.get(url).status_code == 401
        assert client.get(url, params={"limit": 257}, headers=auth(seller)).status_code == 422
        cursor = {"sequence": first["next_sequence"], "trade_index": first["next_trade_index"]}
        second = client.get(url, params=cursor, headers=auth(seller)).json()
        assert second["fills"][0]["order_id"] == "private-ask-1"
        assert second["fills"][0]["sequence"] == first["fills"][0]["sequence"]
        assert second["fills"][0]["trade_index"] == first["fills"][0]["trade_index"] + 1
        assert second["has_more"] is False
        assert client.get(url, params={
            "sequence": second["next_sequence"],
            "trade_index": second["next_trade_index"],
        }, headers=auth(seller)).json()["fills"] == []
        assert store.verify_hash_chain(RUN)
    finally:
        store.close()
    reopened = SQLiteStore(path)
    try:
        client = TestClient(create_app(RunManager(reopened)))
        assert client.get(url, params=cursor, headers=auth(seller)).json() == second
    finally:
        reopened.close()


def test_feed_requires_persistent_store() -> None:
    manager = RunManager()
    manager.create_run(ExperimentConfig(
        RUN, 42, (InstrumentSpec("ACME", "Acme", initial_price_ticks=100),), 10,
    ))
    token = manager.register_participant(RUN, "buyer")
    manager.start_run(RUN)
    client = TestClient(create_app(manager))
    assert client.get(f"/api/v1/runs/{RUN}/fills", headers=auth(token)).status_code == 503

def test_sparse_feed_advances_empty_pages_and_finds_later_fill(tmp_path: Path) -> None:
    store = SQLiteStore(tmp_path / "sparse.sqlite3")
    try:
        manager = RunManager(store, checkpoint_interval_events=None)
        manager.create_run(ExperimentConfig(
            RUN, 42, (InstrumentSpec("ACME", "Acme", initial_price_ticks=100),), 10,
        ))
        buyer = manager.authenticate(RUN, manager.register_participant(
            RUN, "buyer", cash_minor=10000,
        ))
        seller = manager.authenticate(RUN, manager.register_participant(
            RUN, "seller", positions={"ACME": 1},
        ))
        manager.start_run(RUN)
        for index in range(2050):
            receipt = manager.cancel_order(buyer, f"reject-{index}", "missing")
            assert not receipt.accepted
        assert manager.submit_order(seller, "ask", "ask", "ACME", Side.SELL, 100, 1).accepted
        assert manager.submit_order(buyer, "bid", "bid", "ACME", Side.BUY, 100, 1).accepted
        first = manager.fills(seller)
        assert first.fills == ()
        assert first.has_more
        assert first.next_sequence == 2049
        second = manager.fills(seller, first.next_sequence, first.next_trade_index)
        assert len(second.fills) == 1
        assert second.fills[0].order_id == "ask"
        assert not second.has_more
        assert manager.fills(seller, second.next_sequence).fills == ()
        assert manager.fills(seller) == first
    finally:
        store.close()

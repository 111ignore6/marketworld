"""Actual durable tape + synthetic pending ASGI transport, not full native run."""
import ast
import time
from dataclasses import asdict
from pathlib import Path

from fastapi.testclient import TestClient
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.scenarios.economic_trial import RUN_ID
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.sqlite import SQLiteStore
from marketworld.scenarios import paced_http_full_runtime
from marketworld.scenarios.paced_http_product import ProductPacedSessionBridge
from marketworld.scenarios.product_research import canonical, require

def test_overflow_same_pending_window(tmp_path: Path) -> None:
    store = SQLiteStore(":memory:")
    manager = RunManager(store)
    manager.create_run(ExperimentConfig(
        RUN_ID, 1, (InstrumentSpec("F01", "F01", initial_price_ticks=100),),
        130, fee_bps=5,
    ))
    entrant = manager.authenticate(RUN_ID, manager.register_participant(
        RUN_ID, ENTRANT, 100000, {},
    ))
    maker = manager.authenticate(RUN_ID, manager.register_participant(
        RUN_ID, "background-seller", 100000, {"F01": 5000},
    ))
    manager.start_run(RUN_ID)
    manager.advance_run(RUN_ID, 121)
    start = store.timeline_head_sequence(RUN_ID) + 1
    for i in range(2100):
        receipt = manager.submit_order(maker, f"rest{i}", f"rest{i}", "F01", Side.SELL, 101, 1)
        assert receipt.accepted and not receipt.trades
    for i in range(300):
        receipt = manager.submit_order(maker, f"ask{i}", f"ask{i}", "F01", Side.SELL, 100, 1)
        assert receipt.accepted and not receipt.trades
    receipt = manager.submit_order(entrant, "buy300", "entrant:buy300", "F01", Side.BUY, 100, 300)
    assert receipt.accepted and len(receipt.trades) == 300
    obs = manager.observation(entrant)
    page = manager.fills(entrant, start, 0, limit=256)
    assert not page.fills and page.has_more
    request = {"execution_updates": {"fills": [], "has_more": page.has_more,
        "next_sequence": page.next_sequence, "next_trade_index": page.next_trade_index}}
    bridge = ProductPacedSessionBridge(tmp_path, "economic-world-v1", "a" * 64,
                                     private_fill_paging_v1=True)
    source = Path(paced_http_full_runtime.__file__).read_text(encoding="utf-8")
    block = next(node for node in ast.walk(ast.parse(source)) if isinstance(node, ast.If)
                 and isinstance(node.test, ast.Name) and node.test.id == "private_fill_paging_v1")
    scope = dict(private_fill_paging_v1=True, page=page, request=request,
                 obs=obs, require=require, manager=manager, entrant=entrant,
                 fill_seq=page.next_sequence, fill_index=page.next_trade_index,
                 bridge=bridge, n=1, asdict=asdict)
    exec(compile(ast.Module(body=[block], type_ignores=[]), "runtime-fill-paging", "exec"), scope)
    snap = request["execution_updates"]["snapshot"]
    assert snap["page_count"] == 3
    assert scope["fill_seq"] == snap["committed_head"] + 1
    before = asdict(manager.observation(entrant))
    with bridge._lock:
        bridge._round = 1
        bridge._revision = obs.market_revision
        bridge._protocol = "marketworld-economic-window-v1"
        bridge._pending = canonical(request)
        bridge._deadline = time.monotonic() + 30
        bridge.clock_anchor_ns = time.perf_counter_ns()
    with TestClient(bridge._app()) as client:
        auth = {"Authorization": "Bearer " + bridge.token}
        decision = {"protocol": bridge._protocol, "round": 1,
                    "observed_revision": obs.market_revision, "actions": []}
        assert client.post("/decision", headers=auth, json=decision).status_code == 409
        first = client.get("/window", headers=auth).json()["execution_updates"]
        params = dict(snapshot_id=snap["snapshot_id"], round=1,
                      observed_revision=obs.market_revision,
                      sequence=first["next_sequence"], trade_index=first["next_trade_index"])
        def get(**updates):
            return client.get("/private-fills", headers=auth, params={**params, **updates})
        assert client.get("/private-fills", params=params).status_code == 401
        assert get(snapshot_id="foreign").status_code == 409
        assert get(round=2).status_code == 409
        assert get(round=0).status_code == 409
        assert get(observed_revision=obs.market_revision+1).status_code == 409
        assert get(sequence=-1).status_code == 409
        assert get(sequence=snap["committed_head"]+1).status_code == 409
        prior_to_second = bridge._fill_pages[1]
        assert get(sequence=prior_to_second["next_sequence"],
                   trade_index=prior_to_second["next_trade_index"]).status_code == 409
        second = get()
        assert second.status_code == 200 and len(second.json()["fills"]) == 256
        assert get().json() == second.json()
        assert client.post("/decision", headers=auth, json=decision).status_code == 409
        third = get(sequence=second.json()["next_sequence"],
                    trade_index=second.json()["next_trade_index"])
        assert third.status_code == 200 and len(third.json()["fills"]) == 44
        assert not third.json()["has_more"]
        fills = second.json()["fills"] + third.json()["fills"]
        assert len({f["trade_id"] for f in fills}) == 300
        assert client.post("/decision", headers=auth, json=decision).status_code == 202
        assert get().status_code == 409
        assert client.post("/decision", headers=auth, json=decision).status_code == 202
        assert bridge.fill_coverage_trace[0]["continuation_pages_served"] == 2
    assert asdict(manager.observation(entrant)) == before
    assert store.verify_hash_chain(RUN_ID)
    store.close()

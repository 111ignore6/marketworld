"""Bounded actual durable fill-count regression for paced evidence semantics."""
import ast
from pathlib import Path
from typing import Any, cast

from marketworld.evaluation.intraday_research_scoring import _match_action
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.scenarios.economic_trial import RUN_ID
from marketworld.scenarios import paced_http_full_runtime
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.sqlite import SQLiteStore


def test_actual_party_and_initiated_fill_counts() -> None:
    # Extract the actual production evidence loop rather than a reimplementation.
    source = Path(paced_http_full_runtime.__file__).read_text(encoding="utf-8")
    loop = next(
        node for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.For) and isinstance(node.target, ast.Name)
        and node.target.id == "raw_row"
    )
    store = SQLiteStore(":memory:")
    manager = RunManager(store)
    manager.create_run(ExperimentConfig(
        RUN_ID, 1, (InstrumentSpec("F01", "F01", initial_price_ticks=100),),
        130, fee_bps=5,
    ))
    entrant = manager.authenticate(RUN_ID, manager.register_participant(
        RUN_ID, ENTRANT, 10_000, {},
    ))
    seller = manager.authenticate(RUN_ID, manager.register_participant(
        RUN_ID, "background-seller", 10_000, {"F01": 10},
    ))
    manager.start_run(RUN_ID)
    manager.advance_run(RUN_ID, 121)
    first = manager.submit_order(
        entrant, "paced-http-full:1:0", "entrant:buy-passive", "F01", Side.BUY, 100, 2,
    )
    manager.advance_run(RUN_ID, 122)
    passive = manager.submit_order(
        seller, "bg-sell-passive", "bg:sell", "F01", Side.SELL, 100, 2,
    )
    manager.advance_run(RUN_ID, 123)
    manager.submit_order(seller, "bg-ask", "bg:ask", "F01", Side.SELL, 101, 3)
    manager.advance_run(RUN_ID, 125)
    immediate = manager.submit_order(
        entrant, "paced-http-full:2:0", "entrant:buy-immediate", "F01", Side.BUY, 101, 1,
    )
    assert first.accepted and not first.trades and len(passive.trades) == 1
    assert len(immediate.trades) == 1

    def expected(oid: str, quantity: int, price: int, tick: int) -> list[dict[str, Any]]:
        return [
            {"kind": "submit", "order_id": oid, "instrument_id": "F01",
             "side": "buy", "price_ticks": price, "quantity": quantity},
            {"tick": tick},
        ]

    scope: dict[str, Any] = dict(
        store=store, RUN_ID=RUN_ID, ENTRANT=ENTRANT, OFFSET=120, cast=cast, Any=Any,
        _match_action=_match_action,
        expected_actions={
            "paced-http-full:1:0": expected("buy-passive", 2, 100, 121),
            "paced-http-full:2:0": expected("buy-immediate", 1, 101, 125),
        }, actor=[], trades=0, participant_party_fills=0, background=0,
    )
    exec(compile(ast.Module(body=[loop], type_ignores=[]), "runtime-loop", "exec"), scope)
    assert scope["trades"] == 1
    assert scope["participant_party_fills"] == len(manager.fills(entrant).fills) == 2
    assert not scope["expected_actions"] and store.verify_hash_chain(RUN_ID)
    store.close()

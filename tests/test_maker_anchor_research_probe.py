"""Public-policy invariants; these do not replace the real-world research matrix."""

import runpy
import unittest
from pathlib import Path

PROBE = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tools/maker_anchor_research.py"))[
    "Probe"
]


def request(
    round=1,
    *,
    ask=990,
    bid=988,
    last_trade=None,
    qty=0,
    reserved=0,
    max_actions=16,
    receipts=(),
    halted=False,
):
    quote = {
        "instrument_id": "F01",
        "best_bid": [bid, 100],
        "best_ask": [ask, 100],
        "last_trade_tick": last_trade,
        "trading_halted": halted,
    }
    return {
        "round": round,
        "max_actions": max_actions,
        "world": {"reference_ticks": [["F01", 1000]]},
        "observation": {
            "instruments": [quote],
            "account": {
                "available_cash_minor": 100_000_000,
                "positions": [
                    {
                        "instrument_id": "F01",
                        "quantity": qty,
                        "reserved_quantity": reserved,
                        "available_quantity": qty - reserved,
                    }
                ],
            },
        },
        "trading_rules": {"fee_bps": 5, "lot_sizes": {"F01": 1}},
        "previous_receipts": list(receipts),
    }


def test_no_entry_when_not_eligible():
    for ask, last, halted in [(991, None, False), (990, 10, False), (990, None, True)]:
        assert PROBE().decide(request(ask=ask, last_trade=last, halted=halted)) == []


def test_actual_position_required_for_one_share_exit():
    p = PROBE()
    buy = p.decide(request())
    assert buy == [
        {
            "kind": "submit",
            "order_id": "probe-buy-F01-1",
            "instrument_id": "F01",
            "side": "buy",
            "price_ticks": 990,
            "quantity": 1,
        }
    ]
    sell = p.decide(request(2, ask=1001, bid=999, last_trade=121, qty=1))
    assert sell == [
        {
            "kind": "submit",
            "order_id": "probe-sell-F01-2",
            "instrument_id": "F01",
            "side": "sell",
            "price_ticks": 999,
            "quantity": 1,
        }
    ]
    assert p.decide(request(3, qty=0)) == []
    assert p.decide(request(4)) == []


def test_no_assumed_fill_cancels_order():
    p = PROBE()
    p.decide(request())
    assert p.decide(request(2)) == [{"kind": "cancel", "order_id": "probe-buy-F01-1"}]


def test_no_new_entries_in_last_two_rounds():
    assert PROBE().decide(request(179)) == []


def test_failed_buy_receipt_does_not_sell_or_cancel():
    p = PROBE()
    p.decide(request())
    assert (
        p.decide(
            request(
                2,
                receipts=[
                    {
                        "action_id": "world-decision:1:0",
                        "accepted": False,
                        "cancelled_order_id": None,
                    }
                ],
            )
        )
        == []
    )


def test_halted_exit_deferred_until_eligible():
    p = PROBE()
    p.decide(request())
    assert p.decide(request(2, qty=1, halted=True)) == []
    assert p.decide(request(3, qty=1, bid=1000)) == [
        {
            "kind": "submit",
            "order_id": "probe-sell-F01-3",
            "instrument_id": "F01",
            "side": "sell",
            "price_ticks": 1000,
            "quantity": 1,
        }
    ]


if __name__ == "__main__":
    suite = unittest.TestSuite(
        unittest.FunctionTestCase(f)
        for key, f in list(globals().items())
        if key.startswith("test_")
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    raise SystemExit(not result.wasSuccessful())

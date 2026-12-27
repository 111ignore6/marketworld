from dataclasses import asdict

import pytest

from marketworld.market.compact_book import CompactOrderBook
from marketworld.market.models import Order, Side, TopPriceDepth
from marketworld.market.order_book import OrderBook


@pytest.mark.parametrize("book_type", [OrderBook, CompactOrderBook])
@pytest.mark.parametrize("side", [Side.BUY, Side.SELL])
def test_level_aggregate_without_changing_fifo(book_type, side):
    b = book_type("X")
    opposite = Side.BUY if side is Side.SELL else Side.SELL

    def order(n, qty, s=side, price=2000):
        return Order(str(n), str(n), "X", s, price, qty, n)

    worse = 2001 if side is Side.SELL else 1999
    assert b.top_price_depth(side) is None
    b.submit(order(1, 1))
    b.submit(order(2, 999))
    b.submit(order(3, 8, price=worse))
    b.submit(order(4, 11))
    assert b.top_price_depth(side) == TopPriceDepth(2000, 1, 1011)
    assert (b.best_ask if side is Side.SELL else b.best_bid) == (2000, 1)
    b.cancel("4")  # interior stale slot
    assert b.top_price_depth(side) == TopPriceDepth(2000, 1, 1000)
    assert sum(x.quantity for x in b.submit(order(5, 500, opposite))) == 500
    assert b.top_price_depth(side) == TopPriceDepth(2000, 500, 500)
    b.cancel("2")
    assert b.top_price_depth(side) == TopPriceDepth(worse, 8, 8)
    b.cancel("3")
    assert b.top_price_depth(side) is None


@pytest.mark.parametrize("book_type", [OrderBook, CompactOrderBook])
def test_top_level_ignores_canceled_historical_orders(book_type):
    b = book_type("X")
    for i in range(2000):
        oid = str(i)
        b.submit(Order(oid, oid, "X", Side.SELL, 2000 + i, 1, i))
        b.cancel(oid)
    b.submit(Order("x", "x", "X", Side.SELL, 2000, 3, 2001))
    b.submit(Order("y", "y", "X", Side.SELL, 2000, 7, 2002))
    assert b.top_price_depth(Side.SELL) == TopPriceDepth(2000, 3, 10)


@pytest.mark.parametrize("book_type", [OrderBook, CompactOrderBook])
def test_random_books_against_resting_order_oracle(book_type):
    import random

    rng = random.Random(271828)
    b = book_type("X")
    for i in range(500):
        live = list(b.state_view().iter_resting())
        if live and rng.randrange(4) == 0:
            o, _, _ = rng.choice(live)
            b.cancel(o.order_id)
        else:
            b.submit(
                Order(
                    str(i),
                    str(i),
                    "X",
                    rng.choice(list(Side)),
                    rng.randrange(1995, 2006),
                    rng.randrange(1, 21),
                    i,
                )
            )
        rows = list(b.state_view().iter_resting())
        for side in Side:
            candidates = [row for row in rows if row[0].side == side]
            if not candidates:
                expected = None
            else:
                price = (max if side == Side.BUY else min)(row[0].price_ticks for row in candidates)
                level = [row for row in candidates if row[0].price_ticks == price]
                expected = TopPriceDepth(
                    price,
                    min(level, key=lambda row: row[2])[1],
                    sum(row[1] for row in level),
                )
            assert b.top_price_depth(side) == expected


def test_actual_hybrid_depth_read_preserves_wire_and_fingerprint(tmp_path):
    from marketworld.runs.state_stream import stream_state_fingerprint
    from marketworld.storage.hybrid_recovery import recover_hybrid
    from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
    from marketworld.storage.v10_init import InitManifest, initialize_v10

    path = tmp_path / "world.sqlite3"
    manifest = InitManifest.model_validate(
        {
            "run_id": "world",
            "seed": 7,
            "duration_ticks": 3,
            "fee_bps": 5,
            "equity_sample_interval_ticks": 1,
            "instruments": [{"instrument_id": "X", "name": "X", "initial_price_ticks": 2000}],
            "participants": [
                {"participant_id": "small", "cash_minor": 100_000, "positions": {"X": 10}},
                {"participant_id": "deep", "cash_minor": 100_000, "positions": {"X": 1000}},
                {"participant_id": "entrant", "cash_minor": 10_000_000},
            ],
        }
    )
    tokens = initialize_v10(path, manifest, engine="v14-lab")["participant_tokens"]
    with open_hybrid_manager(path) as manager:
        actors = {key: manager.authenticate("world", value) for key, value in tokens.items()}
        manager.advance_run("world", 1)
        for name, qty in (("small", 1), ("deep", 999)):
            receipt = manager.submit_order(actors[name], name, name, "X", Side.SELL, 2000, qty)
            assert receipt.accepted
        run = manager.get_run("world")
        before_snapshot = asdict(run.snapshot("X"))
        before_fingerprint = stream_state_fingerprint(run, include_journal=True)
        assert before_snapshot["best_ask"] == (2000, 1)
        assert "aggregate_quantity" not in before_snapshot
        assert "first_fifo_quantity" not in before_snapshot
        view = run._market.top_price_depth("X", Side.SELL)
        assert asdict(view) == {
            "price_ticks": 2000,
            "first_fifo_quantity": 1,
            "aggregate_quantity": 1000,
        }
        assert stream_state_fingerprint(run, include_journal=True) == before_fingerprint
        assert asdict(run.snapshot("X")) == before_snapshot
        receipt = manager.submit_order(actors["entrant"], "buy", "buy", "X", Side.BUY, 2000, 500)
        assert receipt.accepted and [t.quantity for t in receipt.trades] == [1, 499]
        assert run._market.top_price_depth("X", Side.SELL) == TopPriceDepth(2000, 500, 500)
        assert manager.cancel_order(actors["deep"], "cancel", "deep").accepted
        assert run._market.top_price_depth("X", Side.SELL) is None
        head = manager.checkpoint_run("world")
    before = recover_hybrid(path)
    sealed = seal_hybrid_hot(
        path,
        "world",
        through_sequence=head,
        codec="zstd-19",
        omit_chain_hashes=True,
        compact_hex_identifiers=True,
        reference_trade_order_ids=True,
    )
    assert sealed["verified"] and before == recover_hybrid(path)

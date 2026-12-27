"""Actual causal finite network allocation and independent settlement audit."""
from collections import Counter

import pytest

from marketworld.scenarios.economic_network import (
    MAX_DAYS,
    EconomicNetwork,
    FirmStock,
    InputRequest,
    NetworkFirm,
)
from marketworld.scenarios.economic_world import WorldConfig, generate_world


def _chain():
    firms = (
        NetworkFirm("MATERIAL", None, 4, 1, 2, 4),
        NetworkFirm("INDUSTRIAL", "MATERIAL", 4, 1, 3, 4),
        NetworkFirm("TECH", "INDUSTRIAL", 4, 1, 4, 4),
    )
    stocks = (
        FirmStock("MATERIAL", 0, 40, 0),
        FirmStock("INDUSTRIAL", 100, 0, 0),
        FirmStock("TECH", 100, 0, 0),
    )
    return firms, stocks


def _requests(firms, day, quantity=4):
    return tuple(InputRequest(f.symbol, f.input_supplier, day - 1, quantity)
                 for f in firms if f.input_supplier is not None)


def _audit(firms, opening, records):
    """Independently reconstruct money and physical units from actual records."""
    stocks = {s.symbol: s for s in opening}
    specs = {f.symbol: f for f in firms}
    pending = ()
    initial_cash = sum(s.cash_minor for s in opening)

    def aggregate(current, transit):
        commodities = Counter({s.symbol: s.output_units for s in current.values()})
        for symbol, stock in current.items():
            supplier = specs[symbol].input_supplier
            if supplier is not None:
                commodities[supplier] += stock.input_units
        for shipment in transit:
            commodities[shipment.supplier] += shipment.quantity
        return commodities

    for record in records:
        assert record.arrivals == pending
        before = aggregate(stocks, pending)
        delivered = Counter()
        for item in pending:
            assert item.arrival_day == record.day
            delivered[item.buyer] += item.quantity
        bought, sold, outgoing = Counter(), Counter(), Counter()
        offers = {o.supplier: o for o in record.opening_offers}
        for allocation in record.allocations:
            assert allocation.allocated_units <= allocation.affordable_units <= (
                allocation.requested_units
            )
            assert allocation.paid_minor == allocation.allocated_units * (
                offers[allocation.supplier].price_minor_per_unit
            )
            assert allocation.paid_minor <= stocks[allocation.buyer].cash_minor
        for item in record.shipments:
            assert item.arrival_day == record.day + 1
            assert item.paid_minor == item.quantity * offers[item.supplier].price_minor_per_unit
            bought[item.buyer] += item.paid_minor
            sold[item.supplier] += item.paid_minor
            outgoing[item.supplier] += item.quantity
        expected = before.copy()
        for flow in record.flows:
            old = stocks[flow.symbol]
            assert flow.opening == old
            assert flow.closing.cash_minor == (
                old.cash_minor - bought[flow.symbol] + sold[flow.symbol]
            )
            assert flow.delivered_units == delivered[flow.symbol]
            assert flow.closing.input_units == (
                old.input_units + delivered[flow.symbol] - flow.consumed_input_units
            )
            assert flow.closing.output_units == (
                old.output_units - outgoing[flow.symbol] + flow.produced_output_units
            )
            assert outgoing[flow.symbol] <= offers[flow.symbol].quantity <= old.output_units
            assert flow.consumed_input_units == (
                flow.produced_output_units * specs[flow.symbol].input_units_per_output
            )
            assert min(flow.closing.cash_minor, flow.closing.input_units,
                       flow.closing.output_units) >= 0
            supplier = specs[flow.symbol].input_supplier
            expected[flow.symbol] += flow.produced_output_units
            if supplier is not None:
                expected[supplier] -= flow.consumed_input_units
            else:
                assert flow.closing.input_units == old.input_units - flow.consumed_input_units
            stocks[flow.symbol] = flow.closing
        assert aggregate(stocks, record.shipments) == expected
        assert sum(s.cash_minor for s in stocks.values()) == initial_cash
        assert sum(bought.values()) == sum(sold.values()) == record.transferred_cash_minor
        assert record.opening_cash_minor == record.closing_cash_minor == initial_cash
        pending = record.shipments


def test_supply_outage_propagates_only_after_real_lagged_deliveries():
    firms, opening = _chain()
    healthy = EconomicNetwork(firms, opening)
    outage = EconomicNetwork(tuple(reversed(firms)), tuple(reversed(opening)))
    same = EconomicNetwork(firms, opening)
    healthy_rows, outage_rows = [], []
    for day in range(8):
        requests = _requests(firms, day)
        healthy_rows.append(healthy.advance(day, requests))
        outage_rows.append(outage.advance(
            day, tuple(reversed(requests)), capacity_limits={"MATERIAL": 0} if day == 0 else None,
        ))
        assert same.advance(day, requests) == healthy_rows[-1]
    _audit(firms, opening, healthy_rows)
    _audit(firms, opening, outage_rows)
    differences = {}
    for symbol in ("MATERIAL", "INDUSTRIAL", "TECH"):
        for h, o in zip(healthy_rows, outage_rows, strict=True):
            h_output = next(f.produced_output_units for f in h.flows if f.symbol == symbol)
            o_output = next(f.produced_output_units for f in o.flows if f.symbol == symbol)
            if h_output != o_output:
                differences[symbol] = h.day
                break
    assert differences == {"MATERIAL": 0, "INDUSTRIAL": 2, "TECH": 4}
    assert not healthy_rows[0].shipments
    assert healthy_rows[1].shipments[0].arrival_day == 2
    assert all(f.produced_output_units == 0 for f in healthy_rows[1].flows
               if f.symbol == "INDUSTRIAL")


def test_finite_stock_proportional_rationing_opening_cash_and_exact_payment():
    firms = (
        NetworkFirm("M", None, 2, 1, 3, 3),
        NetworkFirm("A", "M", 4, 2, 5, 4),
        NetworkFirm("B", "M", 4, 1, 5, 4),
    )
    stocks = (
        FirmStock("M", 0, 10, 3),
        FirmStock("A", 12, 0, 0),
        FirmStock("B", 6, 0, 0),
    )
    network = EconomicNetwork(firms, stocks)
    first = network.advance(0, (
        InputRequest("B", "M", -1, 9),
        InputRequest("A", "M", -1, 9),
    ))
    assert [(a.buyer, a.affordable_units, a.allocated_units, a.paid_minor)
            for a in first.allocations] == [("A", 4, 2, 6), ("B", 2, 1, 3)]
    assert network.stock_for("A").input_units == network.stock_for("B").input_units == 0
    assert network.stock_for("M").cash_minor == 9
    assert network.stock_for("M").output_units == 2
    second = network.advance(1, ())
    by_symbol = {f.symbol: f for f in second.flows}
    assert by_symbol["A"].delivered_units == 2
    assert by_symbol["A"].produced_output_units == 1  # two units of input per output
    assert by_symbol["B"].produced_output_units == 1
    _audit(firms, stocks, (first, second))


def test_same_day_receipts_do_not_fund_purchases_or_replenish_finite_primary_stock():
    firms = (
        NetworkFirm("M", None, 2, 1, 2, 2),
        NetworkFirm("A", "M", 2, 1, 3, 2),
        NetworkFirm("B", "A", 2, 1, 4, 2),
    )
    opening = (FirmStock("M", 0, 1, 2), FirmStock("A", 0, 0, 2), FirmStock("B", 10, 0, 0))
    network = EconomicNetwork(firms, opening)
    first = network.advance(0, _requests(firms, 0, 2))
    assert next(a for a in first.allocations if a.buyer == "A").allocated_units == 0
    assert network.stock_for("A").cash_minor == 6
    assert network.stock_for("M").input_units == 0
    second = network.advance(1, _requests(firms, 1, 2))
    assert next(a for a in second.allocations if a.buyer == "A").allocated_units == 2
    assert next(f for f in second.flows if f.symbol == "M").produced_output_units == 0
    _audit(firms, opening, (first, second))


def test_invalid_future_or_duplicate_requests_leave_network_unchanged():
    firms, opening = _chain()
    network = EconomicNetwork(firms, opening)
    offers = network.offers
    for day, requests, limits in (
        (1, (), None),
        (0, (InputRequest("INDUSTRIAL", "MATERIAL", 0, 1),), None),
        (0, (InputRequest("INDUSTRIAL", "MATERIAL", -1, 1),) * 2, None),
        (0, (InputRequest("TECH", "MATERIAL", -1, 1),), None),
        (0, (), {"MATERIAL": 5}),
        (0, (), {"UNKNOWN": 0}),
    ):
        with pytest.raises(ValueError):
            network.advance(day, requests, capacity_limits=limits)
        assert network.next_day == 0
        assert network.offers == offers
        assert network.in_transit == ()
        assert tuple(network.stock_for(s.symbol) for s in opening) == opening
    assert network.advance(0, ()).day == 0


def test_bounded_large_network_can_run_full_horizon_without_affecting_default_world():
    before = generate_world(WorldConfig(42, "supply_crisis", firms=5, background_traders=5))
    firms = tuple(NetworkFirm(
        f"F{i:03}", f"F{i-1:03}" if i % 5 else None, 3, 1, 1, 8,
    ) for i in range(100))
    opening = tuple(FirmStock(f.symbol, 100, 100, 1) for f in firms)
    network = EconomicNetwork(firms, opening)
    records = [network.advance(day, _requests(firms, day, 3)) for day in range(MAX_DAYS)]
    _audit(firms, opening, records)
    with pytest.raises(ValueError, match="current day"):
        network.advance(MAX_DAYS, ())
    after = generate_world(before.config)
    assert before == after

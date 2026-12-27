"""Standalone finite intercompany input market, economic-network-v1.

This is an opt-in operator model, not a modification of economic-world-v1.
Each firm has one output commodity and one input source (another firm, or a
finite primary raw reserve). Purchases settle cash at lagged integer offers;
physical deliveries are explicit one-day shipments. No credit or cash minting.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

NETWORK_VERSION = "economic-network-v1"
MAX_FIRMS = 100
MAX_DAYS = 180
MAX_UNITS = 1_000_000_000
MAX_CASH_MINOR = 2**63 - 1
MAX_PRICE_MINOR = 2**31 - 1


def _bounded_int(value: int, minimum: int, maximum: int) -> bool:
    return type(value) is int and minimum <= value <= maximum


@dataclass(frozen=True, slots=True)
class NetworkFirm:
    symbol: str
    input_supplier: str | None
    capacity_units: int
    input_units_per_output: int
    ask_minor_per_unit: int
    offer_limit_units: int


@dataclass(frozen=True, slots=True)
class FirmStock:
    """Primary input units are raw reserves; other inputs are supplier commodity."""

    symbol: str
    cash_minor: int
    input_units: int
    output_units: int


@dataclass(frozen=True, slots=True)
class SupplierOffer:
    supplier: str
    published_day: int
    quantity: int
    price_minor_per_unit: int


@dataclass(frozen=True, slots=True)
class InputRequest:
    buyer: str
    supplier: str
    offer_day: int
    quantity: int


@dataclass(frozen=True, slots=True)
class InputAllocation:
    buyer: str
    supplier: str
    requested_units: int
    affordable_units: int
    allocated_units: int
    price_minor_per_unit: int
    paid_minor: int


@dataclass(frozen=True, slots=True)
class Shipment:
    supplier: str
    buyer: str
    traded_day: int
    arrival_day: int
    quantity: int
    paid_minor: int


@dataclass(frozen=True, slots=True)
class FirmFlow:
    symbol: str
    opening: FirmStock
    delivered_units: int
    consumed_input_units: int
    produced_output_units: int
    shipped_units: int
    input_payment_minor: int
    supply_receipts_minor: int
    closing: FirmStock


@dataclass(frozen=True, slots=True)
class CommodityBalance:
    supplier: str
    opening_units: int
    produced_units: int
    consumed_units: int
    closing_units: int


@dataclass(frozen=True, slots=True)
class PrimaryReserveBalance:
    firm: str
    opening_raw_units: int
    consumed_raw_units: int
    closing_raw_units: int


@dataclass(frozen=True, slots=True)
class NetworkDay:
    day: int
    opening_offers: tuple[SupplierOffer, ...]
    allocations: tuple[InputAllocation, ...]
    arrivals: tuple[Shipment, ...]
    shipments: tuple[Shipment, ...]
    flows: tuple[FirmFlow, ...]
    commodity_balances: tuple[CommodityBalance, ...]
    primary_reserves: tuple[PrimaryReserveBalance, ...]
    opening_cash_minor: int
    transferred_cash_minor: int
    closing_cash_minor: int
    closing_offers: tuple[SupplierOffer, ...]


class EconomicNetwork:
    """Forward-only atomic operator ledger; no preloaded future schedules.

    Model time begins at day 0 using a day -1 genesis offer snapshot. On each
    advance, prior-day deliveries arrive; purchases allocate against prior
    offers and opening cash (not anticipated receipts); production uses input
    physically present after delivery. Purchased goods arrive next day.
    """

    def __init__(self, firms: Sequence[NetworkFirm], opening: Sequence[FirmStock]) -> None:
        if not 1 <= len(firms) <= MAX_FIRMS or len(opening) != len(firms):
            raise ValueError("invalid network size")
        if any(type(f) is not NetworkFirm for f in firms) or any(
            type(s) is not FirmStock for s in opening
        ):
            raise ValueError("invalid network firm or stock")
        if any(
            type(f.symbol) is not str or not f.symbol or len(f.symbol) > 128
            or (f.input_supplier is not None and type(f.input_supplier) is not str)
            for f in firms
        ) or any(type(s.symbol) is not str for s in opening):
            raise ValueError("invalid firm or supplier identifier")
        by_id = {f.symbol: f for f in firms}
        stocks = {s.symbol: s for s in opening}
        if len(by_id) != len(firms) or set(stocks) != set(by_id) or len(stocks) != len(opening):
            raise ValueError("network opening stock must cover unique firms")
        for f in firms:
            if (
                (f.input_supplier is not None
                    and (f.input_supplier == f.symbol or f.input_supplier not in by_id))
                or not _bounded_int(f.capacity_units, 1, MAX_UNITS)
                or not _bounded_int(f.input_units_per_output, 1, MAX_UNITS)
                or not _bounded_int(f.ask_minor_per_unit, 1, MAX_PRICE_MINOR)
                or not _bounded_int(f.offer_limit_units, 0, MAX_UNITS)
            ):
                raise ValueError("invalid firm production or supply contract")
        for stock in opening:
            self._validate_stock(stock)
        if sum(s.cash_minor for s in opening) > MAX_CASH_MINOR:
            raise ValueError("network opening cash exceeds integer bound")
        self._firms = dict(sorted(by_id.items()))
        self._stocks = {symbol: stocks[symbol] for symbol in self._firms}
        self._in_transit: tuple[Shipment, ...] = ()
        self._next_day = 0
        self._offers = self._make_offers(-1, self._stocks)

    @staticmethod
    def _validate_stock(stock: FirmStock) -> None:
        if (
            not _bounded_int(stock.cash_minor, 0, MAX_CASH_MINOR)
            or not _bounded_int(stock.input_units, 0, MAX_UNITS)
            or not _bounded_int(stock.output_units, 0, MAX_UNITS)
        ):
            raise ValueError("firm stock exceeds finite integer bounds")

    def _make_offers(
        self, day: int, stocks: Mapping[str, FirmStock],
    ) -> tuple[SupplierOffer, ...]:
        return tuple(
            SupplierOffer(symbol, day, min(f.offer_limit_units, stocks[symbol].output_units),
                          f.ask_minor_per_unit)
            for symbol, f in self._firms.items()
        )

    @property
    def next_day(self) -> int:
        return self._next_day

    @property
    def offers(self) -> tuple[SupplierOffer, ...]:
        """Published prior-day supplier offers, with fixed modeled ask."""
        return self._offers

    def stock_for(self, symbol: str) -> FirmStock:
        """Operator's current stock; an integration must enforce private access."""
        if symbol not in self._stocks:
            raise ValueError("unknown network firm")
        return self._stocks[symbol]

    @property
    def in_transit(self) -> tuple[Shipment, ...]:
        """Operator ledger; currently paid and allocated, not delivered yet."""
        return self._in_transit

    @staticmethod
    def _allocate(eligible: Mapping[str, int], available: int) -> dict[str, int]:
        """Largest-remainder proportional rationing, ties by stable buyer ID."""
        total = sum(eligible.values())
        if total <= available:
            return dict(eligible)
        allocated = {buyer: units * available // total for buyer, units in eligible.items()}
        remainder = available - sum(allocated.values())
        priority = sorted(
            eligible, key=lambda buyer: (-(eligible[buyer] * available % total), buyer),
        )
        for buyer in priority[:remainder]:
            allocated[buyer] += 1
        return allocated

    def _commodity_totals(
        self, stocks: Mapping[str, FirmStock], transit: Sequence[Shipment],
    ) -> dict[str, int]:
        totals = {symbol: s.output_units for symbol, s in stocks.items()}
        for symbol, firm in self._firms.items():
            if firm.input_supplier is not None:
                totals[firm.input_supplier] += stocks[symbol].input_units
        for shipment in transit:
            totals[shipment.supplier] += shipment.quantity
        return totals

    def advance(
        self, day: int, requests: Sequence[InputRequest],
        *, capacity_limits: Mapping[str, int] | None = None,
    ) -> NetworkDay:
        """Commit one daily settlement/production ledger or leave state untouched."""
        if not _bounded_int(day, 0, MAX_DAYS - 1) or day != self._next_day:
            raise ValueError("network must advance exactly one current day")
        if len(requests) > len(self._firms):
            raise ValueError("too many input requests")
        limits = dict(capacity_limits or {})
        if any(
            symbol not in self._firms
            or not _bounded_int(limit, 0, self._firms[symbol].capacity_units)
            for symbol, limit in limits.items()
        ):
            raise ValueError("invalid current production limit")
        offers = {offer.supplier: offer for offer in self._offers}
        opening = self._stocks
        requested: dict[str, InputRequest] = {}
        eligible: dict[str, dict[str, int]] = defaultdict(dict)
        for request in requests:
            if (
                type(request) is not InputRequest or type(request.buyer) is not str
                or type(request.supplier) is not str or request.buyer not in self._firms
                or request.buyer in requested
                or self._firms[request.buyer].input_supplier != request.supplier
                or request.supplier not in offers
                or type(request.offer_day) is not int or request.offer_day != day - 1
                or not _bounded_int(request.quantity, 0, MAX_UNITS)
            ):
                raise ValueError("invalid, duplicate or stale input request")
            requested[request.buyer] = request
            # Opening cash only. Today's receipts cannot fund today's purchases.
            eligible[request.supplier][request.buyer] = min(
                request.quantity,
                opening[request.buyer].cash_minor // offers[request.supplier].price_minor_per_unit,
            )
        delivered: dict[str, int] = defaultdict(int)
        for shipment in self._in_transit:
            if shipment.arrival_day != day:
                raise RuntimeError("invalid network transit clock")
            delivered[shipment.buyer] += shipment.quantity

        paid: dict[str, int] = defaultdict(int)
        received: dict[str, int] = defaultdict(int)
        shipped: dict[str, int] = defaultdict(int)
        allocations = []
        shipments = []
        for supplier, by_buyer in sorted(eligible.items()):
            offer = offers[supplier]
            if offer.quantity > opening[supplier].output_units:
                raise RuntimeError("published offer exceeds actual opening commodity stock")
            shares = self._allocate(by_buyer, offer.quantity)
            for buyer, quantity in sorted(shares.items()):
                if not 0 <= quantity <= by_buyer[buyer]:
                    raise RuntimeError("input allocation exceeds eligible demand")
                payment = quantity * offer.price_minor_per_unit
                allocations.append(InputAllocation(
                    buyer, supplier, requested[buyer].quantity, by_buyer[buyer],
                    quantity, offer.price_minor_per_unit, payment,
                ))
                if quantity:
                    paid[buyer] += payment
                    received[supplier] += payment
                    shipped[supplier] += quantity
                    shipments.append(Shipment(supplier, buyer, day, day + 1, quantity, payment))

        closing: dict[str, FirmStock] = {}
        flows = []
        produced: dict[str, int] = {}
        consumed: dict[str, int] = defaultdict(int)
        primary = []
        for symbol, firm in self._firms.items():
            start = opening[symbol]
            available = start.input_units + delivered[symbol]
            output = min(limits.get(symbol, firm.capacity_units),
                         available // firm.input_units_per_output)
            input_used = output * firm.input_units_per_output
            end = FirmStock(
                symbol, start.cash_minor - paid[symbol] + received[symbol],
                available - input_used, start.output_units - shipped[symbol] + output,
            )
            self._validate_stock(end)
            if paid[symbol] > start.cash_minor or shipped[symbol] > offers[symbol].quantity:
                raise RuntimeError("network settlement exceeded opening funds or stock")
            produced[symbol] = output
            if firm.input_supplier is None:
                if delivered[symbol] or end.input_units != start.input_units - input_used:
                    raise RuntimeError("primary raw reserve does not reconcile")
                primary.append(PrimaryReserveBalance(
                    symbol, start.input_units, input_used, end.input_units,
                ))
            else:
                consumed[firm.input_supplier] += input_used
            closing[symbol] = end
            flows.append(FirmFlow(
                symbol, start, delivered[symbol], input_used, output, shipped[symbol],
                paid[symbol], received[symbol], end,
            ))
        opening_cash = sum(s.cash_minor for s in opening.values())
        closing_cash = sum(s.cash_minor for s in closing.values())
        transferred = sum(s.paid_minor for s in shipments)
        if (
            opening_cash != closing_cash or sum(paid.values()) != transferred
            or sum(received.values()) != transferred
        ):
            raise RuntimeError("network cash settlement does not conserve funds")
        before = self._commodity_totals(opening, self._in_transit)
        after = self._commodity_totals(closing, shipments)
        balances = []
        for symbol in self._firms:
            if before[symbol] + produced[symbol] - consumed[symbol] != after[symbol]:
                raise RuntimeError("network commodity settlement does not reconcile")
            balances.append(CommodityBalance(
                symbol, before[symbol], produced[symbol], consumed[symbol], after[symbol],
            ))

        # Stage complete immutable evidence before committing any live state.
        new_offers = self._make_offers(day, closing)
        record = NetworkDay(
            day, self._offers, tuple(allocations), self._in_transit, tuple(shipments),
            tuple(flows), tuple(balances), tuple(primary), opening_cash,
            transferred, closing_cash, new_offers,
        )
        self._stocks = closing
        self._in_transit = record.shipments
        self._offers = new_offers
        self._next_day += 1
        return record

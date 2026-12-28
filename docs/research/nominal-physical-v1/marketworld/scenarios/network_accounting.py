"""Finite paid supply network with integer inventory accounting, opt-in v2.

Cash settlement and title transfer occur at shipment. Purchased intermediate
goods are buyer inventory in transit until next-day physical arrival. Final
demand leaves the commodity system immediately. No credit or money minting.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Final

from marketworld.scenarios.economic_network import (
    MAX_CASH_MINOR,
    MAX_DAYS,
    MAX_FIRMS,
    MAX_PRICE_MINOR,
    MAX_UNITS,
    EconomicNetwork,
    InputRequest,
    NetworkFirm,
    SupplierOffer,
)

ACCOUNTING_VERSION: Final = "economic-network-accounting-v2"
EXTERNAL: Final = "@external-final-demand"
MIN_SERVICE_BPS: Final = 5000
MAX_SERVICE_BPS: Final = 20000


def _validate_service_bps(value: int) -> None:
    if type(value) is not int or not MIN_SERVICE_BPS <= value <= MAX_SERVICE_BPS:
        raise ValueError("service cost multiplier outside research bounds")


def _bounded(value: int, upper: int = MAX_CASH_MINOR) -> None:
    if type(value) is not int or not 0 <= value <= upper:
        raise ValueError("network integer outside finite bounds")


@dataclass(frozen=True, slots=True)
class Inventory:
    units: int = 0
    cost_minor: int = 0

    def __post_init__(self) -> None:
        _bounded(self.units, MAX_UNITS)
        _bounded(self.cost_minor)
        if self.units == 0 and self.cost_minor:
            raise ValueError("empty inventory cannot own cost")

    def add(self, units: int, cost_minor: int) -> Inventory:
        _bounded(units, MAX_UNITS)
        _bounded(cost_minor)
        if units == 0 and cost_minor:
            raise ValueError("cannot capitalize cost without physical inventory")
        return Inventory(self.units + units, self.cost_minor + cost_minor)

    def take(self, units: int) -> tuple[Inventory, int]:
        _bounded(units, self.units)
        cost = self.cost_minor * units // self.units if self.units else 0
        return Inventory(self.units - units, self.cost_minor - cost), cost


@dataclass(frozen=True, slots=True)
class AccountedFirm:
    physical: NetworkFirm
    conversion_cost_minor: int
    operating_cost_minor: int
    fixed_assets_minor: int

    @property
    def symbol(self) -> str:
        return self.physical.symbol


@dataclass(frozen=True, slots=True)
class CompanyAccount:
    symbol: str
    cash_minor: int
    raw: Inventory
    input: Inventory
    in_transit: Inventory
    output: Inventory
    fixed_assets_minor: int

    @property
    def inventory_minor(self) -> int:
        return sum(x.cost_minor for x in (self.raw, self.input, self.in_transit, self.output))

    @property
    def equity_minor(self) -> int:
        # No debt, advances, or receivables are introduced by this version.
        return self.cash_minor + self.inventory_minor + self.fixed_assets_minor


@dataclass(frozen=True, slots=True)
class PaidShipment:
    supplier: str
    buyer: str
    traded_day: int
    arrival_day: int
    units: int
    payment_minor: int


@dataclass(frozen=True, slots=True)
class Settlement:
    supplier: str
    buyer: str
    requested_units: int
    affordable_units: int
    units: int
    price_minor: int
    payment_minor: int


@dataclass(frozen=True, slots=True)
class AccountingFlow:
    symbol: str
    opening: CompanyAccount
    closing: CompanyAccount
    arrived_units: int
    arrived_cost_minor: int
    purchased_units: int
    purchase_payments_minor: int
    input_consumed_units: int
    input_consumed_cost_minor: int
    output_produced_units: int
    conversion_payments_minor: int
    operating_payments_minor: int
    internal_sold_units: int
    internal_receipts_minor: int
    final_sold_units: int
    final_receipts_minor: int
    cogs_minor: int

    @property
    def revenue_minor(self) -> int:
        return self.internal_receipts_minor + self.final_receipts_minor

    @property
    def net_income_minor(self) -> int:
        return self.revenue_minor - self.cogs_minor - self.operating_payments_minor

    @property
    def net_cash_change_minor(self) -> int:
        return (
            self.revenue_minor
            - self.purchase_payments_minor
            - self.conversion_payments_minor
            - self.operating_payments_minor
        )

    def validate(self, *, primary: bool) -> None:
        for value in (
            self.arrived_units,
            self.arrived_cost_minor,
            self.purchased_units,
            self.purchase_payments_minor,
            self.input_consumed_units,
            self.input_consumed_cost_minor,
            self.output_produced_units,
            self.conversion_payments_minor,
            self.operating_payments_minor,
            self.internal_sold_units,
            self.internal_receipts_minor,
            self.final_sold_units,
            self.final_receipts_minor,
            self.cogs_minor,
        ):
            _bounded(value)
        a, b = self.opening, self.closing
        for account in (a, b):
            if account.symbol != self.symbol:
                raise ValueError("account ownership differs")
            _bounded(account.cash_minor)
            _bounded(account.fixed_assets_minor)
            _bounded(account.inventory_minor)
            _bounded(account.equity_minor)
        if (
            a.fixed_assets_minor != b.fixed_assets_minor
            or b.cash_minor - a.cash_minor != self.net_cash_change_minor
            or b.equity_minor - a.equity_minor != self.net_income_minor
            or b.inventory_minor
            != a.inventory_minor
            + self.purchase_payments_minor
            + self.conversion_payments_minor
            - self.cogs_minor
            or self.net_cash_change_minor
            != self.net_income_minor - (b.inventory_minor - a.inventory_minor)
            or a.in_transit != Inventory(self.arrived_units, self.arrived_cost_minor)
            or b.in_transit != Inventory(self.purchased_units, self.purchase_payments_minor)
        ):
            raise ValueError("cash, equity, transit or working capital does not reconcile")
        consumed_from = (
            a.raw
            if primary
            else a.input.add(
                self.arrived_units,
                self.arrived_cost_minor,
            )
        )
        remaining, used_cost = consumed_from.take(self.input_consumed_units)
        if used_cost != self.input_consumed_cost_minor:
            raise ValueError("consumed inventory cost differs")
        if primary:
            if (
                a.input != Inventory()
                or b.input != Inventory()
                or b.raw != remaining
                or any((self.arrived_units, self.purchased_units))
            ):
                raise ValueError("primary reserve does not reconcile")
        elif a.raw != Inventory() or b.raw != Inventory() or b.input != remaining:
            raise ValueError("received input inventory does not reconcile")
        remaining_output, sold_cost = a.output.take(
            self.internal_sold_units + self.final_sold_units,
        )
        if sold_cost != self.cogs_minor or b.output != remaining_output.add(
            self.output_produced_units,
            used_cost + self.conversion_payments_minor,
        ):
            raise ValueError("output inventory or COGS differs")


@dataclass(frozen=True, slots=True)
class CommodityLedger:
    supplier: str
    opening_units: int
    produced_units: int
    consumed_intermediate_units: int
    final_consumed_units: int
    closing_units: int


@dataclass(frozen=True, slots=True)
class AccountedDay:
    day: int
    opening_offers: tuple[SupplierOffer, ...]
    settlements: tuple[Settlement, ...]
    arrivals: tuple[PaidShipment, ...]
    shipments: tuple[PaidShipment, ...]
    flows: tuple[AccountingFlow, ...]
    commodities: tuple[CommodityLedger, ...]
    opening_external_cash_minor: int
    closing_external_cash_minor: int
    total_intercompany_payment_minor: int
    total_final_payment_minor: int
    total_external_service_receipts_minor: int
    closing_offers: tuple[SupplierOffer, ...]
    capacity_limits: tuple[tuple[str, int], ...]


class AccountedNetwork:
    """Atomic versioned operator ledger, forward-only days 0..179."""

    def __init__(
        self,
        firms: Sequence[AccountedFirm],
        opening: Sequence[CompanyAccount],
        external_cash_minor: int,
        *, competitive_ask_start_day: int | None = None,
    ) -> None:
        if competitive_ask_start_day is not None and (
            type(competitive_ask_start_day) is not int
            or not 0 <= competitive_ask_start_day < MAX_DAYS
        ):
            raise ValueError("invalid competitive ask research start")
        if not 1 <= len(firms) <= MAX_FIRMS or len(firms) != len(opening):
            raise ValueError("invalid accounted network roster")
        _bounded(external_cash_minor)
        by_id = {f.symbol: f for f in firms}
        accounts = {a.symbol: a for a in opening}
        if set(by_id) != set(accounts) or len(by_id) != len(firms):
            raise ValueError("invalid accounted firm ownership")
        # Reuse v1 physical contract validation, not its proxy/cost-free ledger.
        from marketworld.scenarios.economic_network import FirmStock

        EconomicNetwork(
            [f.physical for f in firms],
            [
                FirmStock(
                    a.symbol,
                    a.cash_minor,
                    (a.raw if by_id[a.symbol].physical.input_supplier is None else a.input).units,
                    a.output.units,
                )
                for a in opening
            ],
        )
        if EXTERNAL in by_id:
            raise ValueError("reserved external buyer identifier")
        for spec in firms:
            _bounded(spec.conversion_cost_minor, MAX_PRICE_MINOR)
            _bounded(spec.operating_cost_minor)
            _bounded(spec.fixed_assets_minor)
            if spec.conversion_cost_minor == 0:
                raise ValueError("nonzero physical production conversion cost required")
            a = accounts[spec.symbol]
            _bounded(a.cash_minor)
            _bounded(a.equity_minor)
            if (
                a.fixed_assets_minor != spec.fixed_assets_minor
                or a.in_transit != Inventory()
                or (spec.physical.input_supplier is None and a.input != Inventory())
                or (spec.physical.input_supplier is not None and a.raw != Inventory())
            ):
                raise ValueError("invalid genesis cost basis")
        _bounded(sum(a.cash_minor for a in opening) + external_cash_minor)
        self._firms = dict(sorted(by_id.items()))
        self._accounts = {s: accounts[s] for s in self._firms}
        self._external_cash = external_cash_minor
        self._transit: tuple[PaidShipment, ...] = ()
        self._day = 0
        self._competitive_ask_start_day = competitive_ask_start_day
        self._offers = self._make_offers(-1, self._accounts)

    @property
    def next_day(self) -> int:
        return self._day

    @property
    def offers(self) -> tuple[SupplierOffer, ...]:
        return self._offers

    @property
    def external_cash_minor(self) -> int:
        return self._external_cash

    def account(self, symbol: str) -> CompanyAccount:
        return self._accounts[symbol]

    def _make_offers(
        self,
        day: int,
        accounts: Mapping[str, CompanyAccount],
        prices: Mapping[str, int] | None = None,
    ) -> tuple[SupplierOffer, ...]:
        return tuple(
            SupplierOffer(
                s,
                day,
                min(spec.physical.offer_limit_units, accounts[s].output.units),
                spec.physical.ask_minor_per_unit if prices is None else prices[s],
            )
            for s, spec in self._firms.items()
        )

    def _totals(self, accounts: Mapping[str, CompanyAccount]) -> dict[str, int]:
        totals = {s: a.output.units for s, a in accounts.items()}
        for s, a in accounts.items():
            source = self._firms[s].physical.input_supplier
            if source is not None:
                totals[source] += a.input.units + a.in_transit.units
        return totals

    def advance(
        self,
        day: int,
        requests: Sequence[InputRequest],
        final_demand: Mapping[str, int],
        *,
        capacity_limits: Mapping[str, int] | None = None,
        service_bps: int = 10000,
        firm_service_bps: Mapping[str, int] | None = None,
    ) -> AccountedDay:
        if type(day) is not int or day != self._day or not 0 <= day < MAX_DAYS:
            raise ValueError("network accounting clock must advance one day")
        _validate_service_bps(service_bps)
        firm_rates = dict(firm_service_bps or {})
        if any(s not in self._firms for s in firm_rates):
            raise ValueError("unknown service rate firm")
        if firm_rates and service_bps != 10000:
            raise ValueError("global and firm service rates cannot compose")
        for rate in firm_rates.values():
            _validate_service_bps(rate)
        limits = dict(capacity_limits or {})
        if any(s not in self._firms for s in (*limits, *final_demand)):
            raise ValueError("unknown capacity or final demand")
        for s, value in limits.items():
            _bounded(value, self._firms[s].physical.capacity_units)
        for value in final_demand.values():
            _bounded(value, MAX_UNITS)
        opening = self._accounts
        offers = {o.supplier: o for o in self._offers}
        demand: dict[str, dict[str, int]] = defaultdict(dict)
        eligible: dict[str, dict[str, int]] = defaultdict(dict)
        seen = set()
        if len(requests) > len(opening):
            raise ValueError("too many input requests")
        for req in requests:
            if (
                type(req) is not InputRequest
                or type(req.buyer) is not str
                or type(req.supplier) is not str
                or req.supplier not in offers
                or req.buyer not in opening
                or req.buyer in seen
                or self._firms[req.buyer].physical.input_supplier != req.supplier
                or type(req.offer_day) is not int
                or req.offer_day != day - 1
            ):
                raise ValueError("invalid or stale input purchase request")
            _bounded(req.quantity, MAX_UNITS)
            seen.add(req.buyer)
            demand[req.supplier][req.buyer] = req.quantity
            eligible[req.supplier][req.buyer] = min(
                req.quantity,
                opening[req.buyer].cash_minor // offers[req.supplier].price_minor_per_unit,
            )
        # A single finite external opening wallet is apportioned across disjoint
        # final-demand orders before supplier allocation; no day's receipts fund it.
        budgets = EconomicNetwork._allocate(
            {s: units * offers[s].price_minor_per_unit for s, units in final_demand.items()},
            self._external_cash,
        )
        for s, units in final_demand.items():
            demand[s][EXTERNAL] = units
            eligible[s][EXTERNAL] = min(units, budgets[s] // offers[s].price_minor_per_unit)
        arrived_units: Counter[str] = Counter()
        arrived_cost: Counter[str] = Counter()
        for shipment in self._transit:
            if shipment.arrival_day != day:
                raise ValueError("invalid transit arrival clock")
            arrived_units[shipment.buyer] += shipment.units
            arrived_cost[shipment.buyer] += shipment.payment_minor
        purchased: Counter[str] = Counter()
        paid: Counter[str] = Counter()
        internal_sold: Counter[str] = Counter()
        internal_receipts: Counter[str] = Counter()
        final_sold: Counter[str] = Counter()
        final_receipts: Counter[str] = Counter()
        settlements = []
        shipments = []
        for supplier, buyers in sorted(eligible.items()):
            offer = offers[supplier]
            for buyer, units in sorted(EconomicNetwork._allocate(buyers, offer.quantity).items()):
                if not 0 <= units <= buyers[buyer]:
                    raise ValueError("allocation exceeds opening demand")
                payment = units * offer.price_minor_per_unit
                settlements.append(
                    Settlement(
                        supplier,
                        buyer,
                        demand[supplier][buyer],
                        buyers[buyer],
                        units,
                        offer.price_minor_per_unit,
                        payment,
                    )
                )
                if not units:
                    continue
                if buyer == EXTERNAL:
                    final_sold[supplier] += units
                    final_receipts[supplier] += payment
                else:
                    purchased[buyer] += units
                    paid[buyer] += payment
                    internal_sold[supplier] += units
                    internal_receipts[supplier] += payment
                    shipments.append(PaidShipment(supplier, buyer, day, day + 1, units, payment))
        closing = {}
        rows = []
        consumed: Counter[str] = Counter()
        produced: Counter[str] = Counter()
        for s, spec in self._firms.items():
            a = opening[s]
            physical = spec.physical
            rate = firm_rates.get(s, service_bps)
            conversion_cost = max(1, spec.conversion_cost_minor * rate // 10000)
            operating_cost = spec.operating_cost_minor * rate // 10000
            primary = physical.input_supplier is None
            if a.in_transit != Inventory(arrived_units[s], arrived_cost[s]):
                raise ValueError("opening transit does not reconcile")
            material = a.raw if primary else a.input.add(arrived_units[s], arrived_cost[s])
            if paid[s] > a.cash_minor:
                raise ValueError("purchase exceeds opening firm cash")
            production_cash = a.cash_minor - paid[s]
            max_production = min(
                limits.get(s, physical.capacity_units),
                material.units // physical.input_units_per_output,
                max(0, production_cash - operating_cost) // conversion_cost,
            )
            # An operating service is purchased only when production actually
            # occurs; unpurchased service is not an accrued payable.
            production = max_production
            operating = operating_cost if production else 0
            conversion = production * conversion_cost
            used = production * physical.input_units_per_output
            material_after, used_cost = material.take(used)
            sold_units = internal_sold[s] + final_sold[s]
            if sold_units > offers[s].quantity:
                raise ValueError("sales exceed published opening offer")
            output_after, cogs = a.output.take(sold_units)
            cash = (
                a.cash_minor
                - paid[s]
                - conversion
                - operating
                + internal_receipts[s]
                + final_receipts[s]
            )
            b = CompanyAccount(
                s,
                cash,
                material_after if primary else Inventory(),
                Inventory() if primary else material_after,
                Inventory(purchased[s], paid[s]),
                output_after.add(production, used_cost + conversion),
                a.fixed_assets_minor,
            )
            row = AccountingFlow(
                s,
                a,
                b,
                arrived_units[s],
                arrived_cost[s],
                purchased[s],
                paid[s],
                used,
                used_cost,
                production,
                conversion,
                operating,
                internal_sold[s],
                internal_receipts[s],
                final_sold[s],
                final_receipts[s],
                cogs,
            )
            row.validate(primary=primary)
            if physical.input_supplier is not None:
                consumed[physical.input_supplier] += used
            produced[s] += production
            closing[s] = b
            rows.append(row)
        transfer = sum(paid.values())
        final_payment = sum(final_receipts.values())
        services = sum(r.conversion_payments_minor + r.operating_payments_minor for r in rows)
        external_end = self._external_cash - final_payment + services
        if (
            transfer != sum(internal_receipts.values())
            or transfer != sum(s.payment_minor for s in shipments)
            or final_payment > self._external_cash
            or sum(a.cash_minor for a in opening.values()) + self._external_cash
            != sum(a.cash_minor for a in closing.values()) + external_end
        ):
            raise ValueError("actual settled cash does not conserve funds")
        _bounded(external_end)
        before = self._totals(opening)
        after = self._totals(closing)
        ledgers = []
        for s in self._firms:
            if before[s] + produced[s] - consumed[s] - final_sold[s] != after[s]:
                raise ValueError("physical commodity does not reconcile")
            ledgers.append(
                CommodityLedger(
                    s,
                    before[s],
                    produced[s],
                    consumed[s],
                    final_sold[s],
                    after[s],
                )
            )
        prices = None
        if self._competitive_ask_start_day is not None and day >= self._competitive_ask_start_day:
            # All inputs are completed paid settlement, not unfilled demand.
            prices = {}
            for s, spec in self._firms.items():
                prior = offers[s]
                sold = internal_sold[s] + final_sold[s]
                if not 0 <= sold <= prior.quantity:
                    raise ValueError("competitive ask sold units exceed the opening offer")
                value = prior.price_minor_per_unit
                if prior.quantity > 0:
                    if sold * 2 < prior.quantity:
                        value = value * 99 // 100
                    elif sold * 5 > prior.quantity * 4:
                        value = value * 101 // 100
                genesis = spec.physical.ask_minor_per_unit
                prices[s] = max(max(1, genesis // 2), min(genesis * 3 // 2, value))
        offers_after = self._make_offers(day, closing, prices)
        record = AccountedDay(
            day,
            self._offers,
            tuple(settlements),
            self._transit,
            tuple(shipments),
            tuple(rows),
            tuple(ledgers),
            self._external_cash,
            external_end,
            transfer,
            final_payment,
            services,
            offers_after,
            tuple(
                (s, limits.get(s, spec.physical.capacity_units)) for s, spec in self._firms.items()
            ),
        )
        self._accounts, self._external_cash, self._transit, self._offers = (
            closing,
            external_end,
            record.shipments,
            offers_after,
        )
        self._day += 1
        return record


def audit_accounted_days(
    firms: Sequence[AccountedFirm],
    opening: Sequence[CompanyAccount],
    external_opening_cash: int,
    records: Sequence[AccountedDay],
    *,
    service_schedule: Mapping[int, int] | None = None,
    firm_service_schedule: Mapping[int, Mapping[str, int]] | None = None,
    competitive_ask_start_day: int | None = None,
    nominal_final_budget_schedule: Mapping[int, Mapping[str, int]] | None = None,
) -> dict[str, int]:
    """Independent chronological evidence audit, not a call to the live allocator."""
    schedule = dict(service_schedule or {})
    for schedule_day, multiplier in schedule.items():
        if type(schedule_day) is not int or not 0 <= schedule_day < len(records):
            raise ValueError("service schedule outside audited days")
        _validate_service_bps(multiplier)
    specs = {f.symbol: f for f in firms}
    firm_schedule = {d: dict(rates) for d, rates in (firm_service_schedule or {}).items()}
    if schedule and firm_schedule:
        raise ValueError("global and firm service schedules cannot compose")
    for schedule_day, rates in firm_schedule.items():
        if type(schedule_day) is not int or not 0 <= schedule_day < len(records):
            raise ValueError("firm service schedule outside audited days")
        if any(s not in specs for s in rates):
            raise ValueError("unknown audited service rate firm")
        for rate in rates.values():
            _validate_service_bps(rate)
    if competitive_ask_start_day is not None and (
        type(competitive_ask_start_day) is not int
        or not 0 <= competitive_ask_start_day < len(records)
    ):
        raise ValueError("audit competitive ask start outside retained days")
    nominal_budgets = {d: dict(b) for d, b in (nominal_final_budget_schedule or {}).items()}
    for d, budgets in nominal_budgets.items():
        if type(d) is not int or not 0 <= d < len(records) or set(budgets) != set(specs):
            raise ValueError("audit nominal budget day or roster differs")
        for budget in budgets.values():
            _bounded(budget, MAX_UNITS * MAX_PRICE_MINOR)
    accounts = {a.symbol: a for a in opening}
    audited_prices = {s: spec.physical.ask_minor_per_unit for s, spec in specs.items()}
    pending: tuple[PaidShipment, ...] = ()
    wallet = external_opening_cash
    initial_money = wallet + sum(a.cash_minor for a in accounts.values())
    totals: Counter[str] = Counter()
    if len(specs) != len(firms) or set(specs) != set(accounts):
        raise ValueError("audit opening roster differs")

    def expected_offers(day: int) -> tuple[SupplierOffer, ...]:
        return tuple(
            SupplierOffer(
                s,
                day,
                min(specs[s].physical.offer_limit_units, accounts[s].output.units),
                audited_prices[s],
            )
            for s in sorted(specs)
        )

    def physical_totals() -> Counter[str]:
        result = Counter({s: a.output.units for s, a in accounts.items()})
        for s, a in accounts.items():
            supplier = specs[s].physical.input_supplier
            if supplier is not None:
                result[supplier] += a.input.units + a.in_transit.units
        return result

    def ration(quantities: Mapping[str, int], stock: int) -> dict[str, int]:
        total = sum(quantities.values())
        if total <= stock:
            return dict(quantities)
        # Independent explicit quotient/remainder implementation.
        rows = [(s, *divmod(q * stock, total)) for s, q in quantities.items()]
        result = {s: quotient for s, quotient, _ in rows}
        remaining = stock - sum(result.values())
        for s, _, _ in sorted(rows, key=lambda row: (-row[2], row[0]))[:remaining]:
            result[s] += 1
        return result

    for index, day in enumerate(records):
        if (
            type(day.day) is not int
            or day.day != index
            or day.opening_offers != expected_offers(index - 1)
            or day.arrivals != pending
            or day.opening_external_cash_minor != wallet
            or [r.symbol for r in day.flows] != sorted(specs)
            or [s for s, _ in day.capacity_limits] != sorted(specs)
        ):
            raise ValueError("audit chronology, offers or roster differs")
        limits = dict(day.capacity_limits)
        offers = {o.supplier: o for o in day.opening_offers}
        external_requested = {
            s.supplier: s.requested_units * s.price_minor
            for s in day.settlements
            if s.buyer == EXTERNAL
        }
        if index in nominal_budgets:
            actual = {s.supplier: s.requested_units for s in day.settlements if s.buyer == EXTERNAL}
            expected = {
                symbol: min(MAX_UNITS, divmod(budget, offers[symbol].price_minor_per_unit)[0])
                for symbol, budget in nominal_budgets[index].items()
            }
            if actual != expected:
                raise ValueError("audit nominal final demand differs from pre-price budget")
        external_budgets = ration(external_requested, wallet)
        eligible: dict[str, dict[str, int]] = defaultdict(dict)
        allocated: dict[str, dict[str, int]] = defaultdict(dict)
        seen_buyers = set()
        intermediate_paid: Counter[str] = Counter()
        intermediate_bought: Counter[str] = Counter()
        internal_receipts: Counter[str] = Counter()
        internal_sold: Counter[str] = Counter()
        final_receipts: Counter[str] = Counter()
        final_sold: Counter[str] = Counter()
        arrivals_u: Counter[str] = Counter()
        arrivals_c: Counter[str] = Counter()
        shipment_rows = []
        for s in pending:
            if s.arrival_day != index:
                raise ValueError("audit arrival timing differs")
            arrivals_u[s.buyer] += s.units
            arrivals_c[s.buyer] += s.payment_minor
        for sale in day.settlements:
            for value in (sale.requested_units, sale.affordable_units, sale.units):
                _bounded(value, MAX_UNITS)
            _bounded(sale.price_minor, MAX_PRICE_MINOR)
            _bounded(sale.payment_minor)
            if (
                sale.price_minor == 0
                or sale.supplier not in specs
                or sale.buyer in allocated[sale.supplier]
                or sale.price_minor != offers[sale.supplier].price_minor_per_unit
                or not 0 <= sale.units <= sale.affordable_units <= sale.requested_units
                or sale.payment_minor != sale.units * sale.price_minor
            ):
                raise ValueError("audit settlement differs")
            if sale.buyer == EXTERNAL:
                funds = external_budgets[sale.supplier]
                final_receipts[sale.supplier] += sale.payment_minor
                final_sold[sale.supplier] += sale.units
            else:
                if (
                    sale.buyer not in specs
                    or sale.buyer in seen_buyers
                    or specs[sale.buyer].physical.input_supplier != sale.supplier
                ):
                    raise ValueError("audit buyer scope differs")
                seen_buyers.add(sale.buyer)
                funds = accounts[sale.buyer].cash_minor
                intermediate_paid[sale.buyer] += sale.payment_minor
                intermediate_bought[sale.buyer] += sale.units
                internal_receipts[sale.supplier] += sale.payment_minor
                internal_sold[sale.supplier] += sale.units
                if sale.units:
                    shipment_rows.append(
                        PaidShipment(
                            sale.supplier,
                            sale.buyer,
                            index,
                            index + 1,
                            sale.units,
                            sale.payment_minor,
                        )
                    )
            if sale.affordable_units != min(sale.requested_units, funds // sale.price_minor):
                raise ValueError("audit opening funds differ")
            eligible[sale.supplier][sale.buyer] = sale.affordable_units
            allocated[sale.supplier][sale.buyer] = sale.units
        if (
            any(allocated[s] != ration(q, offers[s].quantity) for s, q in eligible.items())
            or tuple(shipment_rows) != day.shipments
        ):
            raise ValueError("audit allocations or physical shipment differ")
        before = physical_totals()
        consumed: Counter[str] = Counter()
        produced: Counter[str] = Counter()
        services = 0
        for row in day.flows:
            symbol = row.symbol
            spec = specs[symbol]
            a = accounts[symbol]
            primary = spec.physical.input_supplier is None
            if (
                row.opening != a
                or (row.arrived_units, row.arrived_cost_minor)
                != (arrivals_u[symbol], arrivals_c[symbol])
                or (row.purchased_units, row.purchase_payments_minor)
                != (intermediate_bought[symbol], intermediate_paid[symbol])
                or (row.internal_sold_units, row.internal_receipts_minor)
                != (internal_sold[symbol], internal_receipts[symbol])
                or (row.final_sold_units, row.final_receipts_minor)
                != (final_sold[symbol], final_receipts[symbol])
            ):
                raise ValueError("audit receipts, purchases or arrivals differ")
            _bounded(limits[symbol], spec.physical.capacity_units)
            available = a.raw.units if primary else a.input.units + arrivals_u[symbol]
            multiplier = firm_schedule.get(day.day, {}).get(symbol, schedule.get(day.day, 10000))
            conversion_cost = max(1, spec.conversion_cost_minor * multiplier // 10000)
            operating_cost = spec.operating_cost_minor * multiplier // 10000
            expected_output = min(
                limits[symbol],
                available // spec.physical.input_units_per_output,
                max(0, a.cash_minor - intermediate_paid[symbol] - operating_cost)
                // conversion_cost,
            )
            if (
                row.output_produced_units != expected_output
                or row.input_consumed_units
                != expected_output * spec.physical.input_units_per_output
                or row.conversion_payments_minor != expected_output * conversion_cost
                or row.operating_payments_minor
                != (operating_cost if expected_output else 0)
            ):
                raise ValueError("audit physical production or service payment differs")
            row.validate(primary=primary)
            accounts[symbol] = row.closing
            services += row.conversion_payments_minor + row.operating_payments_minor
            produced[symbol] += expected_output
            if spec.physical.input_supplier is not None:
                consumed[spec.physical.input_supplier] += row.input_consumed_units
        after = physical_totals()
        expected = tuple(
            CommodityLedger(
                s,
                before[s],
                produced[s],
                consumed[s],
                final_sold[s],
                after[s],
            )
            for s in sorted(specs)
        )
        if day.commodities != expected or any(
            b.opening_units
            + b.produced_units
            - b.consumed_intermediate_units
            - b.final_consumed_units
            != b.closing_units
            for b in expected
        ):
            raise ValueError("audit commodity conservation differs")
        transfer = sum(intermediate_paid.values())
        final = sum(final_receipts.values())
        wallet += services - final
        if competitive_ask_start_day is not None and index >= competitive_ask_start_day:
            # Reconstruct independently using settled rows and integer thresholds.
            for s, prior in offers.items():
                count = sum(sale.units for sale in day.settlements if sale.supplier == s)
                if not 0 <= count <= prior.quantity:
                    raise ValueError("audit competitive ask offer oversold")
                change = 0
                if prior.quantity != 0:
                    if 100 * count < 50 * prior.quantity:
                        change = -1
                    elif 100 * count > 80 * prior.quantity:
                        change = 1
                proposed, _ = divmod(audited_prices[s] * (100 + change), 100)
                lo = max(1, specs[s].physical.ask_minor_per_unit * 50 // 100)
                hi = specs[s].physical.ask_minor_per_unit * 150 // 100
                audited_prices[s] = min(hi, max(lo, proposed))
        if (
            transfer != sum(internal_receipts.values())
            or (
                day.total_intercompany_payment_minor,
                day.total_final_payment_minor,
                day.total_external_service_receipts_minor,
                day.closing_external_cash_minor,
            )
            != (transfer, final, services, wallet)
            or wallet < 0
            or wallet + sum(a.cash_minor for a in accounts.values()) != initial_money
            or day.closing_offers != expected_offers(index)
        ):
            raise ValueError("audit monetary conservation differs")
        pending = day.shipments
        totals["intercompany_paid_minor"] += transfer
        totals["final_paid_minor"] += final
        totals["service_paid_minor"] += services
        totals["internal_shipped_units"] += sum(s.units for s in pending)
        totals["final_consumed_units"] += sum(final_sold.values())
        totals["produced_units"] += sum(produced.values())
    return {
        **{
            key: totals[key]
            for key in (
                "intercompany_paid_minor",
                "final_paid_minor",
                "service_paid_minor",
                "internal_shipped_units",
                "final_consumed_units",
                "produced_units",
            )
        },
        "days": len(records),
        "firms": len(firms),
        "initial_money_minor": initial_money,
        "final_money_minor": wallet + sum(a.cash_minor for a in accounts.values()),
        "opening_external_cash_minor": external_opening_cash,
        "closing_external_cash_minor": wallet,
    }

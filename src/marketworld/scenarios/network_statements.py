"""Distinct T+2 public financial statement schema for actual-settlement network."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Final, Literal

from marketworld.scenarios.economic_world import Disclosure, PublicWindow
from marketworld.scenarios.network_accounting import AccountingFlow, CompanyAccount, Inventory
from marketworld.scenarios.network_world import NetworkWorld

NETWORK_STATEMENT_VERSION: Final = "marketworld-network-financial-statement-v2"


@dataclass(frozen=True, slots=True)
class NetworkBalanceSheet:
    cash_minor: int
    raw_inventory: Inventory
    input_inventory: Inventory
    in_transit_inventory: Inventory
    output_inventory: Inventory
    inventory_minor: int
    fixed_assets_minor: int
    total_assets_minor: int
    debt_minor: int
    book_equity_minor: int

    @classmethod
    def from_account(cls, account: CompanyAccount) -> NetworkBalanceSheet:
        return cls(
            account.cash_minor,
            account.raw,
            account.input,
            account.in_transit,
            account.output,
            account.inventory_minor,
            account.fixed_assets_minor,
            account.equity_minor,
            0,
            account.equity_minor,
        )

    def account(self, symbol: str) -> CompanyAccount:
        buckets = (
            self.raw_inventory,
            self.input_inventory,
            self.in_transit_inventory,
            self.output_inventory,
        )
        if any(type(bucket) is not Inventory for bucket in buckets):
            raise ValueError("invalid network inventory buckets")
        account = CompanyAccount(symbol, self.cash_minor, *buckets, self.fixed_assets_minor)
        if (
            self.inventory_minor != account.inventory_minor
            or self.total_assets_minor != account.equity_minor
            or self.debt_minor != 0
            or self.book_equity_minor != account.equity_minor
        ):
            raise ValueError("network balance sheet does not reconcile")
        return account


@dataclass(frozen=True, slots=True)
class NetworkIncomeStatement:
    intercompany_revenue_minor: int
    final_demand_revenue_minor: int
    revenue_minor: int
    cogs_minor: int
    gross_profit_minor: int
    operating_expense_minor: int
    net_income_minor: int


@dataclass(frozen=True, slots=True)
class NetworkCashFlow:
    intercompany_receipts_minor: int
    final_demand_receipts_minor: int
    input_purchase_payments_minor: int
    conversion_payments_minor: int
    operating_payments_minor: int
    net_operating_cash_minor: int
    net_cash_change_minor: int


@dataclass(frozen=True, slots=True)
class NetworkProduction:
    primary_raw_reserve: bool
    received_input_units: int
    received_input_cost_minor: int
    purchased_input_units: int
    consumed_input_units: int
    consumed_input_cost_minor: int
    produced_output_units: int
    sold_intercompany_units: int
    sold_final_demand_units: int


@dataclass(frozen=True, slots=True)
class PublicNetworkStatement:
    version: Literal["marketworld-network-financial-statement-v2"]
    symbol: str
    effective_day: int
    published_day: int
    opening_balance_sheet: NetworkBalanceSheet
    closing_balance_sheet: NetworkBalanceSheet
    income_statement: NetworkIncomeStatement
    cash_flow: NetworkCashFlow
    production: NetworkProduction

    @classmethod
    def from_flow(
        cls,
        row: AccountingFlow,
        *,
        primary: bool,
        effective_day: int,
    ) -> PublicNetworkStatement:
        return cls(
            NETWORK_STATEMENT_VERSION,
            row.symbol,
            effective_day,
            effective_day + 2,
            NetworkBalanceSheet.from_account(row.opening),
            NetworkBalanceSheet.from_account(
                row.closing,
            ),
            NetworkIncomeStatement(
                row.internal_receipts_minor,
                row.final_receipts_minor,
                row.revenue_minor,
                row.cogs_minor,
                row.revenue_minor - row.cogs_minor,
                row.operating_payments_minor,
                row.net_income_minor,
            ),
            NetworkCashFlow(
                row.internal_receipts_minor,
                row.final_receipts_minor,
                row.purchase_payments_minor,
                row.conversion_payments_minor,
                row.operating_payments_minor,
                row.net_cash_change_minor,
                row.net_cash_change_minor,
            ),
            NetworkProduction(
                primary,
                row.arrived_units,
                row.arrived_cost_minor,
                row.purchased_units,
                row.input_consumed_units,
                row.input_consumed_cost_minor,
                row.output_produced_units,
                row.internal_sold_units,
                row.final_sold_units,
            ),
        )

    def validate_for(self, disclosure: Disclosure) -> None:
        if (
            self.version != NETWORK_STATEMENT_VERSION
            or self.symbol != disclosure.symbol
            or type(self.effective_day) is not int
            or type(self.published_day) is not int
            or self.effective_day != disclosure.effective_day
            or self.published_day != disclosure.published_day
            or self.published_day != self.effective_day + 2
        ):
            raise ValueError("network statement release/identity differs")
        p, inc, cf = self.production, self.income_statement, self.cash_flow
        sections = (
            (self.opening_balance_sheet, NetworkBalanceSheet),
            (self.closing_balance_sheet, NetworkBalanceSheet),
            (inc, NetworkIncomeStatement),
            (cf, NetworkCashFlow),
            (p, NetworkProduction),
        )
        if any(type(section) is not cls for section, cls in sections):
            raise ValueError("unexpected network statement sections")

        def validate_type(value: Any, field: str) -> None:
            if isinstance(value, dict):
                for k, v in value.items():
                    validate_type(v, k)
                return
            if field == "primary_raw_reserve":
                if type(value) is not bool:
                    raise ValueError("invalid production class")
                return
            if type(value) is not int or not -(2**63) <= value < 2**63:
                raise ValueError("invalid network statement amount")
            if (
                field
                not in {
                    "gross_profit_minor",
                    "net_income_minor",
                    "net_operating_cash_minor",
                    "net_cash_change_minor",
                }
                and value < 0
            ):
                raise ValueError("negative nonnegative network amount")

        for section, _ in sections:
            validate_type(asdict(section), "")
        row = AccountingFlow(
            self.symbol,
            self.opening_balance_sheet.account(self.symbol),
            self.closing_balance_sheet.account(self.symbol),
            p.received_input_units,
            p.received_input_cost_minor,
            p.purchased_input_units,
            cf.input_purchase_payments_minor,
            p.consumed_input_units,
            p.consumed_input_cost_minor,
            p.produced_output_units,
            cf.conversion_payments_minor,
            cf.operating_payments_minor,
            p.sold_intercompany_units,
            cf.intercompany_receipts_minor,
            p.sold_final_demand_units,
            cf.final_demand_receipts_minor,
            inc.cogs_minor,
        )
        row.validate(primary=p.primary_raw_reserve)
        if (
            inc.intercompany_revenue_minor != cf.intercompany_receipts_minor
            or inc.final_demand_revenue_minor != cf.final_demand_receipts_minor
            or inc.revenue_minor != row.revenue_minor
            or inc.gross_profit_minor != inc.revenue_minor - inc.cogs_minor
            or inc.operating_expense_minor != cf.operating_payments_minor
            or inc.net_income_minor != row.net_income_minor
            or cf.net_operating_cash_minor != row.net_cash_change_minor
            or cf.net_cash_change_minor != row.net_cash_change_minor
            or (
                self.closing_balance_sheet.book_equity_minor,
                inc.net_income_minor,
                inc.revenue_minor,
            )
            != (disclosure.book_equity_minor, disclosure.income_minor, disclosure.revenue_minor)
        ):
            raise ValueError("network statement income, cash or disclosure differs")

    def public_data(self) -> dict[str, Any]:
        return asdict(self)


class NetworkStatementProjector:
    """Only the next committed public window exposes its exact T+2 cohort."""

    def __init__(self, world: NetworkWorld) -> None:
        self._world = world
        self._windows = (*world.history, *world.trading)
        self._primary = {f.symbol: f.physical.input_supplier is None for f in world.network_firms}
        self._next = 0

    def release(self, public: PublicWindow) -> tuple[PublicNetworkStatement, ...]:
        if self._next >= len(self._windows) or public != self._windows[self._next]:
            raise ValueError("network statements require next released public window")
        if public.disclosures and public.window != 0:
            raise ValueError("network statement outside disclosure window")
        rows = (
            {
                row.symbol: row
                for row in self._world.truth[public.day - 2 + self._world.config.history_days].flows
            }
            if public.disclosures
            else {}
        )
        statements = []
        for disclosure in public.disclosures:
            if disclosure.effective_day != public.day - 2:
                raise ValueError("invalid network disclosure effective day")
            statement = PublicNetworkStatement.from_flow(
                rows[disclosure.symbol],
                primary=self._primary[disclosure.symbol],
                effective_day=disclosure.effective_day,
            )
            statement.validate_for(disclosure)
            statements.append(statement)
        self._next += 1
        return tuple(statements)

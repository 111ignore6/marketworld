"""Opt-in, versioned public financial statements from the existing model.

The operator owns the projector and private world. Only the statement returned
for the next released public window may cross the participation boundary.
No new financial dynamics, private signals, or fabricated accounts are added.
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any, Final, Literal, Protocol

from marketworld.scenarios.economic_world import (
    Balance,
    Disclosure,
    EconomicWorld,
    Firm,
    FirmDay,
    PublicWindow,
)

STATEMENT_VERSION: Final = "marketworld-financial-statement-v1"


@dataclass(frozen=True, slots=True)
class PublicBalanceSheet:
    cash_minor: int
    inventory_minor: int
    fixed_assets_minor: int
    total_assets_minor: int
    debt_minor: int
    book_equity_minor: int


@dataclass(frozen=True, slots=True)
class PublicIncomeStatement:
    revenue_minor: int
    cogs_minor: int
    gross_profit_minor: int
    operating_expense_minor: int
    operating_income_minor: int
    interest_minor: int
    net_income_minor: int


@dataclass(frozen=True, slots=True)
class PublicCashFlow:
    sales_receipts_minor: int
    production_payments_minor: int
    operating_payments_minor: int
    interest_payments_minor: int
    net_operating_cash_minor: int
    debt_draw_minor: int
    debt_repayment_minor: int
    net_financing_cash_minor: int
    net_cash_change_minor: int


@dataclass(frozen=True, slots=True)
class PublicProduction:
    opening_inventory_units: int
    produced_units: int
    sold_units: int
    closing_inventory_units: int
    selling_price_minor: int


@dataclass(frozen=True, slots=True)
class PublicFinancialStatement:
    version: Literal["marketworld-financial-statement-v1"]
    symbol: str
    effective_day: int
    published_day: int
    opening_balance_sheet: PublicBalanceSheet
    closing_balance_sheet: PublicBalanceSheet
    income_statement: PublicIncomeStatement
    cash_flow: PublicCashFlow
    production: PublicProduction

    def validate_for(self, disclosure: Disclosure) -> None:
        """Fail closed on wrong release/identity or any broken model equation."""
        if (
            self.version != STATEMENT_VERSION or self.symbol != disclosure.symbol
            or type(self.effective_day) is not int or type(self.published_day) is not int
            or self.effective_day != disclosure.effective_day
            or self.published_day != disclosure.published_day
            or self.published_day != self.effective_day + 2
        ):
            raise ValueError("financial statement does not match released disclosure")
        opening, closing = self.opening_balance_sheet, self.closing_balance_sheet
        income, flow, production = self.income_statement, self.cash_flow, self.production
        sections = (
            (opening, PublicBalanceSheet), (closing, PublicBalanceSheet),
            (income, PublicIncomeStatement), (flow, PublicCashFlow), (production, PublicProduction),
        )
        if any(type(section) is not cls for section, cls in sections):
            raise ValueError("invalid financial statement section")
        signed = {
            "book_equity_minor", "gross_profit_minor", "operating_income_minor", "net_income_minor",
            "net_operating_cash_minor", "net_financing_cash_minor", "net_cash_change_minor",
        }
        for section, _ in sections:
            for field, amount in asdict(section).items():
                if (
                    type(amount) is not int or not -2**63 <= amount < 2**63
                    or (field not in signed and amount < 0)
                ):
                    raise ValueError("financial statement contains invalid integer field")
        for balance in (opening, closing):
            if (
                balance.total_assets_minor != (
                    balance.cash_minor + balance.inventory_minor + balance.fixed_assets_minor
                )
                or balance.book_equity_minor != balance.total_assets_minor - balance.debt_minor
            ):
                raise ValueError("public balance sheet does not reconcile")
        if (
            opening.fixed_assets_minor != closing.fixed_assets_minor
            or income.gross_profit_minor != income.revenue_minor - income.cogs_minor
            or income.operating_income_minor != (
                income.gross_profit_minor - income.operating_expense_minor
            )
            or income.net_income_minor != income.operating_income_minor - income.interest_minor
            or closing.book_equity_minor - opening.book_equity_minor != income.net_income_minor
            or (closing.book_equity_minor, income.net_income_minor, income.revenue_minor) != (
                disclosure.book_equity_minor, disclosure.income_minor, disclosure.revenue_minor,
            )
        ):
            raise ValueError("public income statement does not reconcile")
        if (
            flow.sales_receipts_minor != income.revenue_minor
            or flow.operating_payments_minor != income.operating_expense_minor
            or flow.interest_payments_minor != income.interest_minor
            or flow.net_operating_cash_minor != (
                flow.sales_receipts_minor - flow.production_payments_minor
                - flow.operating_payments_minor - flow.interest_payments_minor
            )
            or flow.net_operating_cash_minor != (
                income.net_income_minor - closing.inventory_minor + opening.inventory_minor
            )
            or flow.net_financing_cash_minor != flow.debt_draw_minor - flow.debt_repayment_minor
            or flow.net_financing_cash_minor != closing.debt_minor - opening.debt_minor
            or flow.net_cash_change_minor != (
                flow.net_operating_cash_minor + flow.net_financing_cash_minor
            )
            or flow.net_cash_change_minor != closing.cash_minor - opening.cash_minor
        ):
            raise ValueError("public cash flow does not reconcile")
        if (
            production.selling_price_minor <= 0
            or production.closing_inventory_units != (
                production.opening_inventory_units + production.produced_units
                - production.sold_units
            )
            or income.revenue_minor != production.sold_units * production.selling_price_minor
            or closing.inventory_minor != (
                opening.inventory_minor + flow.production_payments_minor - income.cogs_minor
            )
        ):
            raise ValueError("public production and inventory do not reconcile")

    def public_data(self) -> dict[str, Any]:
        """All data are modeled statement fields, not a private FirmDay dump."""
        return asdict(self)


def _balance(firm: Firm, balance: Balance) -> PublicBalanceSheet:
    assets = balance.cash_minor + balance.inventory_cost_minor + firm.fixed_assets_minor
    return PublicBalanceSheet(
        balance.cash_minor, balance.inventory_cost_minor, firm.fixed_assets_minor,
        assets, balance.debt_minor, assets - balance.debt_minor,
    )


class ReleasedStatement(Protocol):
    """Version-specific statement validated before it enters public catalog."""

    @property
    def symbol(self) -> str: ...
    @property
    def effective_day(self) -> int: ...
    @property
    def published_day(self) -> int: ...
    @property
    def version(self) -> str: ...

    def validate_for(self, disclosure: Disclosure) -> None: ...
    def public_data(self) -> dict[str, Any]: ...


def statement_release_bytes(
    public: PublicWindow, statements: Sequence[ReleasedStatement],
) -> bytes:
    """Canonical public statement cohort, bound to its actual release window."""
    return json.dumps({
        "day": public.day, "window": public.window,
        "statements": [s.public_data() for s in sorted(
            statements, key=lambda item: (item.symbol, item.effective_day),
        )],
    }, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def _project(firm: Firm, row: FirmDay, disclosure: Disclosure) -> PublicFinancialStatement:
    if row.symbol != firm.symbol or row.book_equity_minor != disclosure.book_equity_minor:
        raise ValueError("private accounting row does not match released disclosure")
    gross = row.revenue_minor - row.cogs_minor
    operating = gross - row.operating_expense_minor
    cash_operating = (
        row.revenue_minor - row.production_cost_minor
        - row.operating_expense_minor - row.interest_minor
    )
    cash_financing = row.debt_draw_minor - row.debt_repayment_minor
    statement = PublicFinancialStatement(
        STATEMENT_VERSION, row.symbol, disclosure.effective_day, disclosure.published_day,
        _balance(firm, row.start), _balance(firm, row.end),
        PublicIncomeStatement(
            row.revenue_minor, row.cogs_minor, gross, row.operating_expense_minor,
            operating, row.interest_minor, row.net_income_minor,
        ),
        PublicCashFlow(
            row.revenue_minor, row.production_cost_minor, row.operating_expense_minor,
            row.interest_minor, cash_operating, row.debt_draw_minor,
            row.debt_repayment_minor, cash_financing, cash_operating + cash_financing,
        ),
        PublicProduction(
            row.start.inventory_units, row.production, row.sold,
            row.end.inventory_units, row.selling_price_minor,
        ),
    )
    statement.validate_for(disclosure)
    return statement


class FinancialStatementProjector:
    """Operator-only, forward-only projection of statements as disclosures arrive.

    Construction stores references to the existing private accounting rows, not
    prebuilt public documents. Never expose this object to participant code.
    """

    def __init__(self, world: EconomicWorld) -> None:
        self._firms = {firm.symbol: firm for firm in world.firms}
        self._rows = {
            (day.day, row.symbol): row for day in world.truth for row in day.firms
        }
        self._windows = (*world.history, *world.trading)
        self._next = 0

    def release(self, public: PublicWindow) -> tuple[PublicFinancialStatement, ...]:
        """Consume the exact next public window; never fetch by arbitrary date."""
        if self._next >= len(self._windows) or public != self._windows[self._next]:
            raise ValueError("financial statements require next released public window")
        if public.disclosures and public.window != 0:
            raise ValueError("financial statements require disclosure release window")
        statements = tuple(
            _project(self._firms[d.symbol], self._rows[(d.effective_day, d.symbol)], d)
            for d in public.disclosures
        )
        self._next += 1
        return statements

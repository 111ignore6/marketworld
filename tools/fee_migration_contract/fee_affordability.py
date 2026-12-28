"""Isolated, versioned buy affordability boundary; not wired into actors.

Legacy maker and bounded-taker quantities deliberately remain different. Carry
fee uses the existing unit-lot worst-case reserve, never a guessed remainder.
"""
from __future__ import annotations

from typing import Literal

from marketworld.market.fee_policy import (
    ACCOUNT_CARRY_FEE_POLICY,
    FEE_DENOMINATOR,
    LEGACY_FEE_POLICY,
    unit_lot_buy_reserve,
    validate_fee_policy,
)

LegacyIntentSizing = Literal["inventory-maker-v1", "bounded-taker-v1"]


def max_buy_quantity(
    *, cash_minor: int, price_ticks: int, lot_size: int, fee_bps: int,
    fee_policy: str, legacy_intent_sizing: LegacyIntentSizing,
) -> int:
    """Maximal quantity at the committed reserve boundary (shares).

    The old bounded-taker conservative estimate is intentionally preserved
    instead of widening legacy intentions under the guise of fee migration.
    Carry is unit-lot only; a zero affordable quantity is a skipped intent.
    """
    validate_fee_policy(fee_policy)
    if (
        type(cash_minor) is not int or cash_minor < 0
        or type(price_ticks) is not int or price_ticks <= 0
        or type(lot_size) is not int or lot_size <= 0
        or type(fee_bps) is not int or not 0 <= fee_bps <= FEE_DENOMINATOR
        or legacy_intent_sizing not in ("inventory-maker-v1", "bounded-taker-v1")
    ):
        raise ValueError("invalid affordability boundary")
    if fee_policy == ACCOUNT_CARRY_FEE_POLICY:
        if lot_size != 1:
            raise ValueError("carry fee supports unit-lot instruments only")
        return cash_minor // unit_lot_buy_reserve(price_ticks, 1, fee_bps)
    assert fee_policy == LEGACY_FEE_POLICY
    unit_notional = price_ticks * lot_size
    lots = cash_minor * FEE_DENOMINATOR // (
        unit_notional * (FEE_DENOMINATOR + fee_bps)
    )
    if legacy_intent_sizing == "inventory-maker-v1":
        n = (lots + 1) * unit_notional
        if n + n * fee_bps // FEE_DENOMINATOR <= cash_minor:
            lots += 1
    return lots * lot_size

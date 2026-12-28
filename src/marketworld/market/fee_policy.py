"""Isolated unit-lot account carry fee research policy.

Legacy per-fill floor remains the default. No floating point settlement.
"""
from __future__ import annotations

LEGACY_FEE_POLICY = "per-fill-floor-v1"
ACCOUNT_CARRY_FEE_POLICY = "account-carry-fee-v1"
FEE_DENOMINATOR = 10_000


def validate_fee_policy(policy: str) -> None:
    if type(policy) is not str or policy not in (LEGACY_FEE_POLICY, ACCOUNT_CARRY_FEE_POLICY):
        raise ValueError("unsupported fee policy")


def account_carry_charge(notional: int, rate: int, remainder: int) -> tuple[int, int]:
    if (type(notional) is not int or notional < 0 or type(rate) is not int
            or not 0 <= rate <= FEE_DENOMINATOR or type(remainder) is not int
            or not 0 <= remainder < FEE_DENOMINATOR):
        raise ValueError("invalid account carry charge")
    return divmod(remainder + notional * rate, FEE_DENOMINATOR)


def unit_lot_buy_reserve(price: int, quantity: int, rate: int) -> int:
    if (type(price) is not int or price <= 0 or type(quantity) is not int or quantity <= 0
            or type(rate) is not int or not 0 <= rate <= FEE_DENOMINATOR):
        raise ValueError("invalid unit-lot buy reserve")
    return quantity * (price + (price * rate + FEE_DENOMINATOR - 1) // FEE_DENOMINATOR)

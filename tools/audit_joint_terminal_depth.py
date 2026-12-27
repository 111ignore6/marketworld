"""Read-only terminal exposure/depth decomposition for verified joint research artifacts."""

from __future__ import annotations

import argparse
import json
from contextlib import closing
from pathlib import Path
from typing import Any

from marketworld.evaluation.research_durable import artifact_commitment
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.economic_trial import RUN_ID
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.hybrid_recovery import _HybridReadStore


def inspect(root: Path, proof: dict[str, Any]) -> dict[str, Any]:
    commitment = proof["artifact_commitment"]
    if artifact_commitment(root) != commitment:
        raise ValueError("depth input commitment differs")
    execution = proof["research_report"]["terminal_execution"]
    positions = {p["instrument_id"]: p for p in execution["positions"]}
    total_buy = total_sell = buy_fees = sell_fees = 0
    depth = {}
    with closing(_HybridReadStore(root / "market.sqlite3")) as store:
        if not store.verify_hash_chain(RUN_ID):
            raise ValueError("terminal depth hash chain invalid")
        run = RunManager(store).get_run(RUN_ID)
        if (
            stream_state_fingerprint(run)
            != proof["research_report"]["provenance"]["state_fingerprint"]
        ):
            raise ValueError("terminal depth state differs")
        market = run._market
        exchange = market._exchange
        # Durable book view, no lazy cleanup or counterfactual mutation. Remove
        # entrant orders exactly as liquidation diagnostic does; count only
        # available third-party bids, including sizes beyond current inventory.
        with run._lock, market._lock, exchange._lock:
            for spec in run.config.instruments:
                symbol = spec.instrument_id
                bids = [
                    (o.price_ticks, quantity)
                    for o, quantity, _ in exchange._books[symbol].state_view().iter_resting()
                    if o.side is Side.BUY
                    and o.participant_id != ENTRANT
                    and not market._states[symbol].trading_halted
                ]
                best = max((p for p, _ in bids), default=None)
                qty = sum(q for _, q in bids)
                p = positions.get(symbol)
                if p and p["executable_quantity"] != min(
                    p["held_quantity"] // spec.lot_size * spec.lot_size, qty
                ):
                    raise ValueError("third-party bid quantity differs from liquidation")
                depth[symbol] = {
                    "third_party_bid_quantity": qty,
                    "third_party_bid_notional_minor": sum(p * q for p, q in bids),
                    "best_bid_price_ticks": best,
                    "best_price_third_party_quantity": sum(q for p, q in bids if p == best),
                    "held_quantity": p["held_quantity"] if p else 0,
                    "executable_quantity": p["executable_quantity"] if p else 0,
                }
        for event in store.iter_timeline(RUN_ID, include_trades=True):
            for t in event["trades"]:
                notional = t["price_ticks"] * t["quantity"]
                fee = notional * run.config.fee_bps // 10000
                if t["buyer_id"] == ENTRANT:
                    total_buy += notional
                    buy_fees += fee
                if t["seller_id"] == ENTRANT:
                    total_sell += notional
                    sell_fees += fee
        if (
            stream_state_fingerprint(run)
            != proof["research_report"]["provenance"]["state_fingerprint"]
        ):
            raise ValueError("depth diagnostic mutated state")
    if artifact_commitment(root) != commitment:
        raise ValueError("depth diagnostic mutated artifacts")
    before = proof["legacy_v1_metrics"]["initial_equity_minor"]
    if (
        before + total_sell - total_buy - buy_fees - sell_fees
        != execution["settled_cash_minor_actual"]
    ):
        raise ValueError("actual settled cash and durable buy/sell/fee ledger differ")
    held = sum(p["held_quantity"] for p in positions.values())
    executable = sum(p["executable_quantity"] for p in positions.values())
    mark = sum(p["marked_value_minor"] for p in positions.values())
    executable_mark = sum(
        p["mark_price_ticks"] * p["executable_quantity"] for p in positions.values()
    )
    if executable_mark / mark != execution["marked_inventory_executable_fraction"]:
        raise ValueError("executable marked ratio numerator/denominator differs")
    return {
        "exposure": {
            "held_symbols": len(positions),
            "held_shares_sum_cross_symbol_not_economic_unit": held,
            "executable_shares_sum_cross_symbol_not_economic_unit": executable,
            "residual_shares_sum": held - executable,
            "share_quantity_fraction_descriptive": executable / held,
            "held_marked_value_minor": mark,
            "executable_quantity_at_mark_minor_not_cash": executable_mark,
            "marked_inventory_executable_fraction": executable_mark / mark,
        },
        "actual_cash_ledger": {
            "initial_cash_minor": before,
            "actual_buy_gross_minor": total_buy,
            "actual_sell_gross_minor": total_sell,
            "buy_fees_minor": buy_fees,
            "sell_fees_minor": sell_fees,
            "settled_cash_minor": execution["settled_cash_minor_actual"],
        },
        "terminal_counterfactual": {
            "marked_equity_minor_not_executable": execution["settled_cash_minor_actual"] + mark,
            "gross_current_bid_proceeds_minor": sum(
                p["gross_proceeds_minor"] for p in positions.values()
            ),
            "counterfactual_fees_minor": sum(p["fees_minor"] for p in positions.values()),
            "net_current_bid_proceeds_minor": execution["net_counterfactual_sales_minor"],
            "partial_cash_after_sales_minor": execution["counterfactual_partial_sales_cash_minor"],
            "residual_marked_value_minor_not_cash": execution[
                "residual_marked_value_minor_not_cash"
            ],
            "cash_plus_residual_mark_sensitivity_minor_not_bound": execution[
                "partial_cash_plus_residual_mark_sensitivity_minor_not_bound"
            ],
            "full_liquidation_equity_minor": execution["full_liquidation_equity_minor"],
            "full_liquidation_return": execution["full_liquidation_return"],
        },
        "all_symbol_third_party_depth": depth,
        "all_symbol_third_party_bid_quantity_sum": sum(
            x["third_party_bid_quantity"] for x in depth.values()
        ),
        "all_symbol_best_price_third_party_quantity_sum": sum(
            x["best_price_third_party_quantity"] for x in depth.values()
        ),
    }


def compare(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    aa, bb = a["all_symbol_third_party_depth"], b["all_symbol_third_party_depth"]
    if set(aa) != set(bb):
        raise ValueError("terminal universe differs")
    common = [s for s in aa if aa[s]["held_quantity"] > 0 and bb[s]["held_quantity"] > 0]
    fixed = {s: min(aa[s]["held_quantity"], bb[s]["held_quantity"]) for s in common}
    return {
        "common_held_symbols": len(common),
        "common_minimum_share_exposure_sum": sum(fixed.values()),
        "unbounded_fillable_common_minimum_share_exposure_sum": sum(
            min(q, aa[s]["third_party_bid_quantity"]) for s, q in fixed.items()
        ),
        "bounded_fillable_common_minimum_share_exposure_sum": sum(
            min(q, bb[s]["third_party_bid_quantity"]) for s, q in fixed.items()
        ),
        "same_symbols_wider_depth_count": sum(
            bb[s]["third_party_bid_quantity"] > aa[s]["third_party_bid_quantity"] for s in aa
        ),
        "same_symbols_narrower_depth_count": sum(
            bb[s]["third_party_bid_quantity"] < aa[s]["third_party_bid_quantity"] for s in aa
        ),
        "same_symbols_equal_depth_count": sum(
            bb[s]["third_party_bid_quantity"] == aa[s]["third_party_bid_quantity"] for s in aa
        ),
        "interpretation": "Cross-symbol share sums are descriptive, not value-weighted. "
        "Common minimum exposure fixes quantities for observed terminal depth, "
        "not a causal counterfactual market path.",
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--unbounded", type=Path, required=True)
    p.add_argument("--bounded", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    result = {}
    for arm, directory in (("unbounded", args.unbounded), ("bounded", args.bounded)):
        proof = json.loads((directory / "research.json").read_text(encoding="utf8"))
        result[arm] = inspect(directory / "world", proof)
    result["common_exposure_comparison"] = compare(result["unbounded"], result["bounded"])
    with args.output.open("x", encoding="utf8") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)


if __name__ == "__main__":
    main()

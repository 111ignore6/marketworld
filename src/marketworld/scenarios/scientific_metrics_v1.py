"""Pure exact scientific reducer, dormant eight-block research prereg only.

The external independent verifier MUST authenticate raw source lock, prelaunch
metric plan and nominal projections, all five sealed arm receipts/databases,
inventory manifests and same-seed H/H0 prefix receipt and derive observations.
This reducer does arithmetic and exact schema/commitment consistency, never
authenticates a database or declares a rank. No caller-supplied metric result.
All inputs/outputs are private until authorized cohort reveal.
"""
from __future__ import annotations

import hashlib
import json
import math
from fractions import Fraction
from typing import Any

VERSION = "bound-scientific-metrics-v1"
PLAN_VERSION = "bound-scientific-metric-plan-v1"
OBS_VERSION = "bound-scientific-metric-observations-v1"
RESULT_VERSION = "bound-scientific-metric-evidence-v1"
PREREG_COMMIT = "37a9d411e530e69f6f23ce9d065fda4ee56d29dc"
PRE = (3, 4, 5)
POST = (10, 11, 12)
DESCRIPTIVE = (8, 9)
DAYS = tuple(sorted((*PRE, *POST, *DESCRIPTIVE)))
PAIR = ("H", "H0")
ROLES = ("H", "H0", "A", "B", "R")
INITIAL = 100_000_000
THRESHOLD_BP = 10
MAX_BYTES = 4 * 1024 * 1024
MAX_INT = (1 << 127) - 1


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False).encode("ascii")


def sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def digest(value: object) -> str:
    return sha256(canonical(value))


def protocol_bytes() -> bytes:
    return canonical({
        "version": VERSION, "preregistration_commit": PREREG_COMMIT,
        "roles": list(ROLES), "price_pair": list(PAIR), "pre_days": list(PRE),
        "post_days": list(POST), "descriptive_only_days": list(DESCRIPTIVE),
        "unit": "integer-minor-money-per-unit", "vwap": "sum-paid-notional-minor/sum-executed-units",
        "daily_average": "arithmetic-mean-of-equal-weight-daily-vwap-per-symbol",
        "normalization": "per-symbol-common-pre-mean-then-paired-percent-change-times-10000",
        "basket": "fixed-positive-reduced-rational-weights-sum-one",
        "direction": "prelaunch-paired-public-reference-did-sign-or-zero",
        "nominal_reference_materiality_bp": THRESHOLD_BP,
        "nominal_rows": "actual-accounted-target-supplier-settled-quantities-payments-output; first-public-window-per-day-reference",
        "nominal_binding": "abs-reference-did>=10bp-and-any-post-effect-supplier-paid-quantity-divergence-and-any-post-effect-supplier-payment-divergence",
        "trade_missing": "explicit-zero-traded-target-day-is-unresolved-never-impute; missing-row-is-invalid-extraction",
        "market_gate": "signed-did>=10bp-if-binding-and-complete-common-trade-support",
        "decision_gate": "fully-flat-actual-terminal-paid-cash-A-minus-R/100000000*10000>=10bp",
        "nonflat": "valid-non-success; no-forced-liquidation; no-carry-mark-substitution",
        "fee": "already-paid-net-cash; never-subtract-twice",
        "terminal_integrity": "cash-only-opening-no-shares/no-transfers; zero-fills-no-cash-holdings-fee-carry-change; zero-actions-no-fills-orders-reserves; flat-positive-fills-at-least-two; controls-H/H0-exact-zero; verified-active-zero-paid-is-valid-activity-diagnostic-not-change-to-cash-contrast",
        "terminal_turnover": "direct-sealed-own-gross-notional-minor; paid_fee*10000+fee_remainder=5*turnover; abs(settled_cash-initial+paid_fee)<=turnover; zero-fills-zero-turnover; fills-positive-turnover; no-imputation",
        "arm_artifact_identity": "distinct-per-arm-entry-verifier-receipt-sealed-db-inventory",
        "observed_missing_support": "verified-missing-paid-target-day-is-zero-primary-success-but-unresolved-support-not-infrastructure; retain-in-eight-block-denominator",
        "eight_block_gate": "both-primaries-separately-at-least-seven-of-eight-complete-valid-blocks; no-tick-pooling",
    })


METRIC_PROTOCOL_SHA256 = sha256(protocol_bytes())


class MetricInputError(ValueError):
    """Malformed/contradictory extraction or commitment, not scientific loss."""


def require(ok: bool, detail: str) -> None:
    if not ok:
        raise MetricInputError(detail)


def _hex64(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(x in "0123456789abcdef" for x in value)


def _keys(value: Any, expected: set[str], detail: str) -> None:
    require(type(value) is dict and set(value) == expected, detail)


def _int(value: object, minimum: int = 0) -> bool:
    return type(value) is int and minimum <= value <= MAX_INT


def _symbol(value: object) -> bool:
    return type(value) is str and 1 <= len(value) <= 80 and value.isascii() and all(
        c.isalnum() or c in "-_." for c in value
    )


def _unique_pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, val in items:
        require(key not in result, "duplicate JSON key")
        result[key] = val
    return result


def _parse(raw: bytes, expected_sha256: str, detail: str) -> dict[str, Any]:
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES
            and _hex64(expected_sha256) and sha256(raw) == expected_sha256, detail)
    try:
        value = json.loads(raw, object_pairs_hook=_unique_pairs)
        require(type(value) is dict and canonical(value) == raw, "noncanonical exact JSON bytes")
    except (ValueError, TypeError, UnicodeError, RecursionError, OverflowError) as exc:
        raise MetricInputError("invalid canonical input JSON") from exc
    return value


def _fraction(value: Fraction | None) -> dict[str, int] | None:
    if value is None:
        return None
    return {"numerator": value.numerator, "denominator": value.denominator}


def _weights(rows: Any) -> dict[str, Fraction]:
    require(type(rows) is list and 1 <= len(rows) <= 20, "invalid target basket size")
    result: dict[str, Fraction] = {}
    for row in rows:
        _keys(row, {"symbol", "numerator", "denominator"}, "invalid weight schema")
        symbol, n, d = row["symbol"], row["numerator"], row["denominator"]
        require(_symbol(symbol) and symbol not in result and _int(n, 1) and _int(d, 1)
                and math.gcd(n, d) == 1 and n <= d, "duplicate/noncanonical/invalid target weight")
        result[symbol] = Fraction(n, d)
    require(list(result) == sorted(result) and sum(result.values(), Fraction()) == 1,
            "weights must be sorted and sum exactly one")
    return result


def _plan(raw: bytes, expected_sha: str, expected_source_lock_sha: str) -> tuple[dict[str, Any], dict[str, Fraction]]:
    plan = _parse(raw, expected_sha, "exact prelaunch metric plan commitment differs")
    _keys(plan, {"version", "metric_protocol_sha256", "block_plan_sha256", "block_commitment",
                 "source_lock_sha256", "weights", "intended_direction",
                 "expected_prelaunch_nominal_sha256"}, "metric plan schema differs")
    require(plan["version"] == PLAN_VERSION and plan["metric_protocol_sha256"] == METRIC_PROTOCOL_SHA256,
            "unsupported metric protocol")
    require(_hex64(expected_source_lock_sha) and plan["source_lock_sha256"] == expected_source_lock_sha
            and all(_hex64(plan[k]) for k in ("block_plan_sha256", "block_commitment",
                                            "expected_prelaunch_nominal_sha256")),
            "unbound plan/source/nominal commitment")
    require(type(plan["intended_direction"]) is int and plan["intended_direction"] in (-1, 0, 1),
            "invalid intended reference direction")
    return plan, _weights(plan["weights"])


def validate_metric_plan(raw: bytes, expected_metric_plan_sha256: str,
                         expected_source_lock_sha256: str) -> None:
    """Prelaunch canonical schema validation only; trusted wrapper authenticates commitments."""
    _plan(raw, expected_metric_plan_sha256, expected_source_lock_sha256)


def _terminal(row: Any, role: str) -> Fraction | None:
    _keys(row, {"initial_cash_minor", "settled_cash_minor", "positions",
                "open_order_count", "reserved_cash_minor", "forced_liquidation_performed",
                "own_action_count", "own_fill_count", "own_turnover_minor", "paid_fee_minor", "fee_remainder"},
          "terminal observation schema differs")
    require(all(_int(row[k]) for k in ("initial_cash_minor", "settled_cash_minor", "open_order_count",
        "reserved_cash_minor", "own_action_count", "own_fill_count", "own_turnover_minor", "paid_fee_minor", "fee_remainder"))
        and row["initial_cash_minor"] == INITIAL and row["reserved_cash_minor"] <= row["settled_cash_minor"]
        and row["fee_remainder"] < 10000 and row["forced_liquidation_performed"] is False,
        "invalid exact cash/fee/forced-liquidation evidence")
    pos = row["positions"]
    require(type(pos) is list and len(pos) <= 20, "invalid actual position roster")
    symbols = []
    held = 0
    reserved = row["reserved_cash_minor"]
    for p in pos:
        _keys(p, {"symbol", "quantity", "reserved_quantity"}, "actual position schema differs")
        require(_symbol(p["symbol"]) and _int(p["quantity"]) and _int(p["reserved_quantity"])
                and p["reserved_quantity"] <= p["quantity"], "invalid actual position")
        symbols.append(p["symbol"])
        held += p["quantity"]
        reserved += p["reserved_quantity"]
    require(symbols == sorted(set(symbols)), "duplicate/unsorted actual position")
    require(bool(reserved) == bool(row["open_order_count"]), "actual order/reserve contradiction")
    flat = held == reserved == row["open_order_count"] == 0
    actions, fills = row["own_action_count"], row["own_fill_count"]
    fees, remainder = row["paid_fee_minor"], row["fee_remainder"]
    turnover = row["own_turnover_minor"]
    # Independently extracted own gross paid notional is a required observation.
    # Do not infer it from fee/remainder or default it when absent.
    require(fees * 10000 + remainder == 5 * turnover
            and abs(row["settled_cash_minor"] - INITIAL + fees) <= turnover
            and ((fills == 0) == (turnover == 0)),
            "actual 5bp fee-carry/turnover/cash-flow contradiction")
    # Exact profile opens the entrant with cash only, no positions or orders.
    # Actual trading is the only participant cash/holding transfer mechanism.
    # Passive fills may outnumber actions: do NOT require fills <= actions.
    if fills == 0:
        require(held == fees == remainder == turnover == 0 and row["settled_cash_minor"] == INITIAL,
                "no-fill terminal cash/holdings/paid-fee/carry contradiction")
    if actions == 0:
        require(fills == reserved == row["open_order_count"] == 0,
                "zero-action terminal fill/order/reserve contradiction")
    if flat and fills:
        require(fills >= 2, "one-fill fully-flat cash-only opening contradiction")
    if role in PAIR:
        require(flat and row["settled_cash_minor"] == INITIAL
                and row["own_action_count"] == row["own_fill_count"] == row["paid_fee_minor"] == row["fee_remainder"] == 0,
                "hold/control actual state contradicts explicit hold")
    return Fraction((row["settled_cash_minor"] - INITIAL) * 10000, INITIAL) if flat else None


def _arms(rows: Any) -> dict[str, Fraction | None]:
    require(type(rows) is list and len(rows) == len(ROLES), "missing/excess arm observations")
    result = {}
    unique = {k: set() for k in ("arm_entry_sha256", "verified_arm_receipt_sha256", "sealed_db_sha256", "inventory_sha256")}
    for role, row in zip(ROLES, rows, strict=True):
        _keys(row, {"role", "arm_entry_sha256", "verified_arm_receipt_sha256",
                    "sealed_db_sha256", "inventory_sha256", "terminal"}, "invalid arm observation schema")
        require(row["role"] == role and all(_hex64(row[k]) for k in (
            "arm_entry_sha256", "verified_arm_receipt_sha256", "sealed_db_sha256", "inventory_sha256",
        )), "arm role or verified artifact digest differs")
        for k, seen in unique.items():
            require(row[k] not in seen, "reused distinct arm/receipt/database/inventory identity")
            seen.add(row[k])
        result[role] = _terminal(row["terminal"], role)
    return result


TRADE_FIELDS = {"role", "symbol", "day", "quantity", "notional_minor"}
NOMINAL_FIELDS = {"role", "symbol", "day", "produced_units", "paid_final_units",
                  "paid_intercompany_units", "paid_final_minor", "paid_intercompany_minor",
                  "reference_ticks"}


def _rows(rows: Any, weights: dict[str, Fraction], *, nominal: bool) -> dict[tuple[str, str, int], dict[str, Any]]:
    expected = [(role, symbol, day) for role in PAIR for symbol in weights for day in DAYS]
    require(type(rows) is list and len(rows) == len(expected), "missing/extra required day-symbol-role extraction row")
    result = {}
    for key, row in zip(expected, rows, strict=True):
        fields = NOMINAL_FIELDS if nominal else TRADE_FIELDS
        _keys(row, fields, "daily observation schema differs")
        r, s, d = key
        require(row["role"] == r and row["symbol"] == s and type(row["day"]) is int and row["day"] == d,
                "duplicate/missing/reordered/incorrect arm-symbol-day extraction")
        require(all(_int(row[k]) for k in fields - {"role", "symbol", "day"}), "daily quantity/money must be nonnegative integer")
        if nominal:
            require(row["reference_ticks"] > 0, "invalid independently published reference")
            for q, n in (("paid_final_units", "paid_final_minor"), ("paid_intercompany_units", "paid_intercompany_minor")):
                require((row[q] == 0) == (row[n] == 0) and row[n] >= row[q], "nominal paid quantity/money contradiction")
        else:
            require((row["quantity"] == 0) == (row["notional_minor"] == 0)
                    and row["notional_minor"] >= row["quantity"], "actual paid trade quantity/notional contradiction")
        result[key] = row
    # Prefix evidence is authenticated outside this pure module. Independently
    # enforce exactly equal relevant pre-effect summaries as an additional check.
    for symbol in weights:
        for day in PRE:
            h = result["H", symbol, day]
            h0 = result["H0", symbol, day]
            require({k: v for k, v in h.items() if k != "role"} ==
                    {k: v for k, v in h0.items() if k != "role"}, "pre-effect paired extraction differs")
    return result


def _value(row: dict[str, Any], nominal: bool) -> Fraction | None:
    if nominal:
        return Fraction(row["reference_ticks"])
    if row["quantity"] == 0:
        return None
    return Fraction(row["notional_minor"], row["quantity"])


def _did(rows: dict[tuple[str, str, int], dict[str, Any]], weights: dict[str, Fraction],
         post: tuple[int, ...], *, nominal: bool) -> tuple[Fraction | None, list[dict[str, Any]], list[dict[str, Any]]]:
    total = Fraction()
    per_symbol = []
    missing = []
    for symbol, weight in weights.items():
        means = {}
        for role in PAIR:
            for label, days in (("pre", PRE), ("post", post)):
                vals = []
                for day in days:
                    v = _value(rows[role, symbol, day], nominal)
                    if v is None:
                        missing.append({"role": role, "symbol": symbol, "day": day})
                    vals.append(v)
                means[role, label] = None if any(v is None for v in vals) else sum(
                    (v for v in vals if v is not None), Fraction()) / len(days)
        pre_h, pre_h0, post_h, post_h0 = (
            means["H", "pre"], means["H0", "pre"], means["H", "post"], means["H0", "post"],
        )
        result = None
        if pre_h is not None and pre_h0 is not None and post_h is not None and post_h0 is not None:
            require(pre_h > 0 and pre_h == pre_h0, "invalid common pre normalization denominator")
            result = ((post_h - pre_h) / pre_h - (post_h0 - pre_h0) / pre_h0) * 10000
            total += weight * result
        per_symbol.append({
            "symbol": symbol, "weight": _fraction(weight), "pre_H": _fraction(pre_h),
            "pre_H0": _fraction(pre_h0), "post_H": _fraction(post_h),
            "post_H0": _fraction(post_h0), "did_bp": _fraction(result),
        })
    return (None if missing else total), per_symbol, missing


def _nominal_changes(rows: dict[tuple[str, str, int], dict[str, Any]], weights: dict[str, Fraction]) -> dict[str, Any]:
    fields = sorted(NOMINAL_FIELDS - {"role", "symbol", "day", "reference_ticks"})
    counts = {k: 0 for k in fields}
    totals = {role: {k: 0 for k in fields} for role in PAIR}
    quantity_rows = payment_rows = 0
    for s in weights:
        for d in (*DESCRIPTIVE, *POST):
            h, h0 = rows["H", s, d], rows["H0", s, d]
            for k in fields:
                counts[k] += h[k] != h0[k]
                totals["H"][k] += h[k]
                totals["H0"][k] += h0[k]
            quantity_rows += any(h[k] != h0[k] for k in ("paid_final_units", "paid_intercompany_units"))
            payment_rows += any(h[k] != h0[k] for k in ("paid_final_minor", "paid_intercompany_minor"))
    return {"post_effect_changed_rows_by_field": counts, "post_effect_totals": totals,
            "paid_quantity_changed_rows": quantity_rows, "paid_payment_changed_rows": payment_rows}


def derive_prelaunch_nominal(weights_rows: Any, nominal_rows: Any) -> bytes:
    """Compute committed stimulus sign/materiality from independent generator only.

    Does not use market trades, select seed, or authorize launch. The external
    operator must bind this canonical output and exact nominal rows in metric
    plan before any market opens, including a nonbinding outcome without reroll.
    """
    weights = _weights(weights_rows)
    nominal = _rows(nominal_rows, weights, nominal=True)
    ref, per_symbol, missing = _did(nominal, weights, POST, nominal=True)
    require(ref is not None and not missing, "missing prelaunch nominal reference support")
    changes = _nominal_changes(nominal, weights)
    direction = (ref > 0) - (ref < 0)
    binding = (abs(ref) >= THRESHOLD_BP and changes["paid_quantity_changed_rows"] > 0
               and changes["paid_payment_changed_rows"] > 0)
    return canonical({
        "version": "bound-prelaunch-nominal-materiality-v1",
        "metric_protocol_sha256": METRIC_PROTOCOL_SHA256,
        "weights": weights_rows, "expected_prelaunch_nominal_sha256": digest(nominal_rows),
        "intended_direction": direction, "reference_did_bp": _fraction(ref),
        "binding": binding, "per_symbol": per_symbol, "actual_paid_changes": changes,
    })


def reduce_block_metrics(
    raw: bytes, *, expected_observations_sha256: str, metric_plan_bytes: bytes,
    expected_metric_plan_sha256: str, expected_source_lock_sha256: str,
) -> bytes:
    """Return private canonical exact evidence; failures raise MetricInputError.

    An independently verified raw extraction and externally frozen prelaunch
    metric plan are mandatory. Never accept caller-provided derived metric.
    """
    plan, weights = _plan(metric_plan_bytes, expected_metric_plan_sha256, expected_source_lock_sha256)
    obs = _parse(raw, expected_observations_sha256, "exact verified observations commitment differs")
    _keys(obs, {"version", "metric_protocol_sha256", "metric_plan_sha256", "block_plan_sha256",
                "block_commitment", "source_lock_sha256", "prefix_receipt_sha256",
                "arms", "trade_rows", "nominal_rows"}, "actual observations schema differs")
    require(obs["version"] == OBS_VERSION and obs["metric_protocol_sha256"] == METRIC_PROTOCOL_SHA256
            and obs["metric_plan_sha256"] == expected_metric_plan_sha256
            and all(obs[k] == plan[k] for k in ("block_plan_sha256", "block_commitment", "source_lock_sha256"))
            and _hex64(obs["prefix_receipt_sha256"]), "raw observation/plan/source/prefix binding differs")
    cash = _arms(obs["arms"])
    trades = _rows(obs["trade_rows"], weights, nominal=False)
    nominal = _rows(obs["nominal_rows"], weights, nominal=True)
    require(digest(obs["nominal_rows"]) == plan["expected_prelaunch_nominal_sha256"],
            "retained nominal economic extraction differs from exact prelaunch projection")
    ref, ref_rows, ref_missing = _did(nominal, weights, POST, nominal=True)
    require(ref is not None and not ref_missing, "missing nominal reference support")
    direction = (ref > 0) - (ref < 0)
    require(direction == plan["intended_direction"], "precommitted nominal direction contradiction")
    changes = _nominal_changes(nominal, weights)
    binding = (abs(ref) >= THRESHOLD_BP and changes["paid_quantity_changed_rows"] > 0
               and changes["paid_payment_changed_rows"] > 0)
    did, did_rows, missing = _did(trades, weights, POST, nominal=False)
    before_public, before_rows, before_missing = _did(trades, weights, DESCRIPTIVE, nominal=False)
    pre_ref, pre_ref_rows, _ = _did(nominal, weights, DESCRIPTIVE, nominal=True)
    signed = None if did is None else did * direction
    if not binding:
        market_status, market_reason = "valid_non_success", "nonbinding_stimulus_not_market_defect"
    elif did is None:
        market_status, market_reason = "unresolved", "missing_common_paid_trade_day_support"
    elif signed is not None and signed >= THRESHOLD_BP:
        market_status, market_reason = "success", "signed_paid_vwap_did_at_least_10bp"
    else:
        market_status, market_reason = "valid_non_success", "signed_paid_vwap_did_below_10bp"
    def contrast(a: str, b: str) -> Fraction | None:
        x, y = cash[a], cash[b]
        return None if x is None or y is None else x-y
    activity = {
        row["role"]: {
            "own_action_count": row["terminal"]["own_action_count"],
            "own_fill_count": row["terminal"]["own_fill_count"],
            "own_turnover_minor": row["terminal"]["own_turnover_minor"],
            "paid_fee_minor": row["terminal"]["paid_fee_minor"],
            "positive_aggregate_paid_fee": row["terminal"]["paid_fee_minor"] > 0,
            "status": ("explicit_hold_zero" if row["role"] in PAIR else
                       "active_no_own_fills" if row["terminal"]["own_fill_count"] == 0 else
                       "active_own_fills_zero_aggregate_paid_fee" if row["terminal"]["paid_fee_minor"] == 0 else
                       "active_positive_aggregate_paid_fee"),
        } for row in obs["arms"]
    }
    ar = contrast("A", "R")
    if ar is None:
        decision_status, decision_reason = "valid_non_success", "actual_terminal_not_fully_flat"
    elif ar >= THRESHOLD_BP:
        decision_status, decision_reason = "success", "actual_cash_net_A_minus_R_at_least_10bp"
    else:
        decision_status, decision_reason = "valid_non_success", "actual_cash_net_A_minus_R_below_10bp"
    evidence = {
        "version": RESULT_VERSION, "metric_protocol_sha256": METRIC_PROTOCOL_SHA256,
        "metric_plan_sha256": expected_metric_plan_sha256, "observations_sha256": expected_observations_sha256,
        "block_plan_sha256": plan["block_plan_sha256"], "block_commitment": plan["block_commitment"],
        "source_lock_sha256": expected_source_lock_sha256, "prefix_receipt_sha256": obs["prefix_receipt_sha256"],
        "prelaunch_metric_plan": plan, "observations": obs,
        "nominal_binding": {"binding": binding, "intended_direction": direction, "reference_did_bp": _fraction(ref),
                            "per_symbol": ref_rows, "actual_paid_changes": changes},
        "market_gate": {"status": market_status, "reason": market_reason, "did_bp": _fraction(did),
                        "signed_did_bp": _fraction(signed), "per_symbol": did_rows, "missing_trade_days": missing},
        "descriptive_D8_D9_only": {"trade_did_bp": _fraction(before_public), "per_symbol": before_rows,
                                  "missing_trade_days": before_missing, "reference_did_bp": _fraction(pre_ref),
                                  "reference_per_symbol": pre_ref_rows, "gate_eligible": False},
        "decision_gate": {"status": decision_status, "reason": decision_reason, "A_minus_R_cash_bp": _fraction(ar),
                          "actual_flat_cash_return_bp_by_role": {k: _fraction(v) for k, v in cash.items()},
                          "actual_terminal_activity_by_role": activity,
                          "A_R_both_positive_aggregate_paid_fee": (
                              activity["A"]["positive_aggregate_paid_fee"]
                              and activity["R"]["positive_aggregate_paid_fee"]),
                          "activity_is_separate_from_cash_contrast_gate": True,
                          "secondary_cash_contrast_bp": {f"{a}_minus_{b}": _fraction(contrast(a,b))
                              for a,b in (("A","H"),("B","R"),("B","H"),("B","A"))}},
        "research_only": True, "ranking_eligible": False,
    }
    return canonical({**evidence, "metric_evidence_sha256": digest(evidence)})

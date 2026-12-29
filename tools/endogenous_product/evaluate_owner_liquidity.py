"""Separate evaluator process. Invoke only through owner_liquidity_bridge.py.

The bridge validates original portable runtime/ACL/primary result; the child
uses the distinct precommitted evaluator source and reads original DB only.
"""
from __future__ import annotations

import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ADDON = HERE.parents[1]
U = runpy.run_path(str(HERE / "owner_liquidity_identity.py"))


def main():
    if len(sys.argv) != 4:
        raise ValueError("bridge descriptor, digest and pending output required")
    inp, expected, out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    desc = U["read"](inp, expected)
    if (
        desc["version"] != "marketworld-owner-liquidity-offline-copy-input-v2"
        or desc["evaluator_source_sha256"] != U["evaluator_sha"](ADDON)
        or desc["ranking_eligible"] is not False or desc["score_eligible"] is not False
        or inp.parent != out.parent or out.name != "private-liquidity-pending.json"
        or inp.name != "private-liquidity-evaluator-input.json"
    ):
        raise ValueError("exact evaluator handoff differs")
    # Verify this really is the separate import tree, not the installed host.
    import marketworld
    if Path(marketworld.__file__).resolve().parent != ADDON / "src" / "marketworld":
        raise ValueError("separate precommitted evaluator import required")
    from marketworld.evaluation.intraday_bound_quote_risk_v2 import BoundQuoteRiskPolicyV2
    from marketworld.evaluation.standardized_book_liquidity_research import LiquidityPolicy
    from marketworld.evaluation.owner_liquidity_offline import evaluate_diagnostic
    from marketworld.storage.fee_execution_init import PreparedFeeExecution

    root = Path(desc["primary_session"])
    frozen = U["read"](inp.parent / "private-liquidity-precommit.json", desc["diagnostic_precommit_sha256"])
    if (
        frozen["primary_session"] != str(root)
        or frozen["primary_precommit_sha256"] != desc["primary_precommit_sha256"]
        or frozen["primary_activation_sha256"] != desc["primary_activation_sha256"]
        or frozen["evaluator_source_sha256"] != desc["evaluator_source_sha256"]
        or frozen["liquidity_policy_sha256"] != desc["liquidity_policy_sha256"]
        or frozen["liquidity_policy"] != desc["liquidity_policy"]
    ):
        raise ValueError("prospective diagnostic freeze differs")
    for path, digest in (
        (root / "private-precommit.json", desc["primary_precommit_sha256"]),
        (root / "private-activation-seal.json", desc["primary_activation_sha256"]),
        (root / "safe-independent-local-result.json", desc["original_independent_result_sha256"]),
        (root / "private-local-external-inventory.json", desc["original_inventory_sha256"]),
        (root / "fee-manifest.json", desc["manifest_sha256"]),
        (root / "fee-edition.json", desc["edition_sha256"]),
        (root / "operator" / "full.sqlite3", desc["db_sha256"]),
    ):
        U["regular"](path)
        if U["file_sha"](path) != digest:
            raise ValueError("original verified input differs")
    context = PreparedFeeExecution(
        manifest_bytes=(root / "fee-manifest.json").read_bytes(),
        edition_bytes=(root / "fee-edition.json").read_bytes(),
        expected_edition_sha256=desc["edition_sha256"],
        expected_economic_plan_sha256=desc["economic_plan_sha256"],
        expected_actual_source_sha256=desc["actual_source_sha256"],
    )
    # This independent evaluator opens only the pre-authorized exclusive
    # diagnostic sibling copy, never the legacy-published original DB.
    source = root / "operator" / "full.sqlite3"
    copied = inp.parent / "private-liquidity-evaluation-copy.sqlite3"
    U["regular"](copied)
    if (desc["copy_db_name"] != copied.name
        or desc["copy_db_sha256"] != desc["db_sha256"]
        or type(desc["copy_db_bytes"]) is not int
        or not 0 < desc["copy_db_bytes"] <= 1 << 30
        or copied.stat().st_size != desc["copy_db_bytes"]
        or copied.samefile(source)
        or getattr(copied.stat(), "st_nlink", 1) != 1
        or U["file_sha"](copied) != desc["copy_db_sha256"]
    ):
        raise ValueError("exact protected evaluation copy differs")
    lp = dict(desc["liquidity_policy"])
    lp["reference_prices_ticks"] = tuple(tuple(p) for p in lp["reference_prices_ticks"])
    lp["notional_tiers_minor"] = tuple(lp["notional_tiers_minor"])
    policy = LiquidityPolicy(**lp)
    risk = BoundQuoteRiskPolicyV2(**desc["risk_policy"])
    aggregate = evaluate_diagnostic(
        copied, context, desc["entrant"], risk, policy,
        expected_liquidity_policy_sha256=desc["liquidity_policy_sha256"],
        expected_risk_policy_sha256=desc["risk_policy_sha256"],
        expected_risk_execution_sha256=desc["risk_execution_sha256"],
        expected_db_sha256=desc["db_sha256"],
        expected_head_sequence=desc["verified_head_sequence"],
        expected_head_sha256=desc["verified_head_sha256"],
        expected_state_fingerprint=desc["state_fingerprint"],
        expected_risk_rows_sha256=desc["risk_rows_sha256"],
    )
    if U["file_sha"](source) != desc["db_sha256"] or U["file_sha"](copied) != desc["copy_db_sha256"]:
        raise ValueError("source or exact evaluation copy changed")
    U["write"](out, {
        **aggregate, "evaluation_copy_sha256": desc["copy_db_sha256"],
        "evaluation_reads_copy_only": True, "evaluator_source_sha256": desc["evaluator_source_sha256"],
        "diagnostic_precommit_sha256": desc["diagnostic_precommit_sha256"],
        "original_independent_result_sha256": desc["original_independent_result_sha256"],
        "original_inventory_sha256": desc["original_inventory_sha256"],
        "scope": "separate-owner-local-static-book-diagnostic-not-a-rank",
    })


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("isolated liquidity evaluator failed:", type(exc).__name__, file=sys.stderr, flush=True)
        raise SystemExit(1)

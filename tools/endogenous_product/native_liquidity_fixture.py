"""Native short engineering fixture; original producer and separate evaluator processes."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

from marketworld.evaluation.intraday_bound_quote_risk_v2 import (
    BoundQuoteRiskPolicyV2, replay_fee_bound_quote_risk_v2, risk_execution_identity,
)
from marketworld.evaluation.intraday_independent_valuation_research import digest
from marketworld.storage.fee_execution_init import PreparedFeeExecution

RISK = BoundQuoteRiskPolicyV2(120, 4, 4, 500, 4, 100)


def need(ok, text):
    if not ok:
        raise ValueError(text)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def context(root, record):
    return PreparedFeeExecution(
        manifest_bytes=(root / "fixture-manifest.json").read_bytes(),
        edition_bytes=(root / "fixture-edition.json").read_bytes(),
        expected_edition_sha256=record["edition_sha256"],
        expected_economic_plan_sha256=record["plan_sha256"],
        expected_actual_source_sha256=record["source_sha256"],
    )


def legacy(root):
    from marketworld.market.models import Side
    from marketworld.storage.fee_execution_init import initialize_fee_execution_v2
    from marketworld.storage.fee_policy_manifest import (
        FeePolicyInitManifestV2, build_fee_execution_edition, canonical_edition, canonical_manifest,
    )
    from marketworld.storage.hybrid_writer import open_hybrid_manager
    from marketworld.storage.v10_init import InitManifest

    root.mkdir()
    import inspect
    need("liquidity_diagnostic" not in inspect.signature(replay_fee_bound_quote_risk_v2).parameters,
         "legacy original runtime was replaced")
    manifest = FeePolicyInitManifestV2(
        schema_version=2, fee_policy="account-carry-fee-v1",
        genesis=InitManifest.model_validate({
            "run_id": "native-short-liquidity", "seed": 17, "duration_ticks": 125,
            "fee_bps": 5, "equity_sample_interval_ticks": 1,
            "instruments": [{"instrument_id": "F01", "name": "one", "initial_price_ticks": 100}],
            "participants": [
                {"participant_id": "entrant", "cash_minor": 10000000},
                {"participant_id": "maker", "cash_minor": 10000000, "positions": {"F01": 2000}},
            ],
        }),
    )
    source = hashlib.sha256(b"native short engineering source").hexdigest()
    plan = hashlib.sha256(b"native short engineering plan").hexdigest()
    material = canonical_manifest(manifest)
    edition = canonical_edition(build_fee_execution_edition(
        manifest, economic_plan_sha256=plan, actual_source_sha256=source,
    ))
    (root / "fixture-manifest.json").write_bytes(material)
    (root / "fixture-edition.json").write_bytes(edition)
    rec = {"source_sha256": source, "plan_sha256": plan,
           "edition_sha256": hashlib.sha256(edition).hexdigest()}
    c = context(root, rec)
    db = root / "fixture.sqlite3"
    tokens = initialize_fee_execution_v2(
        db, manifest_bytes=material, edition_bytes=edition,
        expected_edition_sha256=rec["edition_sha256"],
        expected_economic_plan_sha256=plan, expected_actual_source_sha256=source,
    )["participant_tokens"]
    rid = c.config.run_id
    with open_hybrid_manager(db) as manager:
        maker = manager.authenticate(rid, tokens["maker"])
        entrant = manager.authenticate(rid, tokens["entrant"])
        for tick in range(1, 126):
            manager.advance_run(rid, tick)
            if tick == 121:
                manager.submit_order(maker, "ask", "ask", "F01", Side.SELL, 101, 65)
                manager.submit_order(maker, "bid", "bid", "F01", Side.BUY, 99, 20)
                f = manager.submit_order(entrant, "take", "take", "F01", Side.BUY, 101, 20)
                need(len(f.trades) == 1, "real actual paid fill missing")
                manager.submit_order(entrant, "own", "own", "F01", Side.BUY, 100, 10)
            elif tick == 122:
                manager.cancel_order(maker, "cancel-ask", "ask")
            elif tick == 123:
                manager.cancel_order(maker, "cancel-bid", "bid")
            elif tick == 124:
                manager.submit_order(maker, "ask2", "ask2", "F01", Side.SELL, 102, 30)
    db_hash = sha(db)
    rex = digest(risk_execution_identity(c, "entrant", RISK))
    r = replay_fee_bound_quote_risk_v2(
        db, c, "entrant", RISK, expected_risk_policy_sha256=RISK.commitment,
        expected_risk_execution_sha256=rex,
    )
    need(sha(db) == db_hash and r["coverage"]["expected_market_points"] == 5
         and r["actual_paid_settlement"]["paid_fees_minor"] == 1,
         "legacy read-only replay differs")
    t = r["fee_trace_identity"]
    rec.update(
        db_sha256=db_hash, head_sequence=t["verified_head_sequence"], head_sha256=t["verified_head_sha256"],
        state_fingerprint=r["state_fingerprint"], risk_rows_sha256=r["rows_sha256"],
        legacy_full_risk_sha256=digest(r), risk_execution_sha256=rex,
        actual_paid_fees_minor=r["actual_paid_settlement"]["paid_fees_minor"],
    )
    (root / "private-fixture-identity.json").write_bytes(canonical(rec))


def addon(root, output):
    from marketworld.evaluation.owner_liquidity_offline import evaluate_diagnostic
    from marketworld.evaluation.standardized_book_liquidity_research import LiquidityPolicy
    from marketworld import __file__ as mw_file
    expected_src = Path(__file__).resolve().parents[2] / "src" / "marketworld"
    need(Path(mw_file).resolve().parent == expected_src, "separate exact addon source required")
    rec = json.loads((root / "private-fixture-identity.json").read_bytes())
    c = context(root, rec)
    db = root / "fixture.sqlite3"
    policy = LiquidityPolicy(120, 124, 1, (("F01", 100),), (1000, 5000))
    old = replay_fee_bound_quote_risk_v2(
        db, c, "entrant", RISK, expected_risk_policy_sha256=RISK.commitment,
        expected_risk_execution_sha256=rec["risk_execution_sha256"],
    )
    need(digest(old) == rec["legacy_full_risk_sha256"], "original portable/default risk result differs")
    args = dict(
        expected_liquidity_policy_sha256=policy.commitment,
        expected_risk_policy_sha256=RISK.commitment,
        expected_risk_execution_sha256=rec["risk_execution_sha256"], expected_db_sha256=rec["db_sha256"],
        expected_head_sequence=rec["head_sequence"], expected_head_sha256=rec["head_sha256"],
        expected_state_fingerprint=rec["state_fingerprint"],
        expected_risk_rows_sha256=rec["risk_rows_sha256"],
    )
    result = evaluate_diagnostic(db, c, "entrant", RISK, policy, **args)
    # Explicit actual partial depth and deterministic equality; no random sample.
    b, s, b2, s2 = result["by_tier_and_side"]
    need(result["symbol_cells"] == 5 and result["two_sided_quoted_cells"] == 1
         and (b["full_fill_cells"], s["full_fill_cells"]) == (2, 2)
         and (b2["partial_fill_cells"], s2["partial_fill_cells"]) == (2, 2)
         and (b2["reference_filled_minor"], s2["reference_filled_minor"]) == (7500, 4000)
         and result["first_observed_cut"]["tick"] == 120 and result["last_observed_cut"]["tick"] == 124
         and sha(db) == rec["db_sha256"], "actual static liquidity probe differs")
    need(evaluate_diagnostic(db, c, "entrant", RISK, policy, **args) == result, "non-deterministic result")
    for k in ("expected_db_sha256", "expected_risk_rows_sha256", "expected_head_sha256"):
        try:
            evaluate_diagnostic(db, c, "entrant", RISK, policy, **{**args, k: "0"*64})
        except ValueError:
            pass
        else:
            raise ValueError("wrong original identity accepted")
    need(sha(db) == rec["db_sha256"], "negative tests modified DB")
    output.write_bytes(canonical({
        "scope": "native short engineering fixture; not owner full session or scientific rank",
        "original_portable_risk_exact_equal": True, "wrong_identity_rejections": 3,
        "actual_fixture_paid_fees_minor": rec["actual_paid_fees_minor"], "aggregate": result,
    }))


if __name__ == "__main__":
    if sys.argv[1] == "legacy":
        legacy(Path(sys.argv[2]))
    elif sys.argv[1] == "addon":
        addon(Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        raise ValueError("unknown smoke mode")

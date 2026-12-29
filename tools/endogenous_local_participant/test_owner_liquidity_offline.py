"""Real short V14 closed-cut replay parity; no production host or new cohort."""
from __future__ import annotations

import hashlib
import tempfile
import unittest
import runpy
from types import SimpleNamespace
from unittest.mock import Mock
from pathlib import Path

from marketworld.evaluation.intraday_bound_quote_risk_v2 import (
    BoundQuoteRiskPolicyV2, replay_fee_bound_quote_risk_v2, risk_execution_identity,
)
from marketworld.evaluation.intraday_independent_valuation_research import digest
from marketworld.evaluation.owner_liquidity_offline import evaluate_diagnostic, file_sha
from marketworld.evaluation.standardized_book_liquidity_research import LiquidityPolicy
from marketworld.market.models import Side
from marketworld.storage.fee_execution_init import PreparedFeeExecution, initialize_fee_execution_v2
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2, build_fee_execution_edition, canonical_edition, canonical_manifest,
)
from marketworld.storage.hybrid_writer import open_hybrid_manager
from marketworld.storage.v10_init import InitManifest


class OfflineReplayTests(unittest.TestCase):
    def test_actual_five_closed_cuts_and_original_identity(self):
        with tempfile.TemporaryDirectory(prefix="marketworld-liquidity-offline-") as tmp:
            root = Path(tmp)/"primary"
            diag = Path(tmp)/"diagnostic"
            (root/"operator").mkdir(parents=True)
            diag.mkdir()
            db = root/"operator/full.sqlite3"
            manifest = FeePolicyInitManifestV2(
                schema_version=2, fee_policy="account-carry-fee-v1",
                genesis=InitManifest.model_validate({
                    "run_id": "liquidity-offline-fixture", "seed": 17, "duration_ticks": 125,
                    "fee_bps": 5, "equity_sample_interval_ticks": 1,
                    "instruments": [{"instrument_id": "F01", "name": "one", "initial_price_ticks": 100}],
                    "participants": [
                        {"participant_id": "entrant", "cash_minor": 10000000},
                        {"participant_id": "maker", "cash_minor": 10000000, "positions": {"F01": 2000}},
                    ],
                }),
            )
            source = hashlib.sha256(b"short actual liquidity source").hexdigest()
            plan = hashlib.sha256(b"short actual liquidity plan").hexdigest()
            material = canonical_manifest(manifest)
            edition = canonical_edition(build_fee_execution_edition(
                manifest, economic_plan_sha256=plan, actual_source_sha256=source,
            ))
            args = dict(manifest_bytes=material, edition_bytes=edition,
                        expected_edition_sha256=hashlib.sha256(edition).hexdigest(),
                        expected_economic_plan_sha256=plan, expected_actual_source_sha256=source)
            context = PreparedFeeExecution(**args)
            tokens = initialize_fee_execution_v2(db, **args)["participant_tokens"]
            rid = context.config.run_id
            with open_hybrid_manager(db) as manager:
                maker = manager.authenticate(rid, tokens["maker"])
                entrant = manager.authenticate(rid, tokens["entrant"])
                for tick in range(1, 126):
                    manager.advance_run(rid, tick)
                    if tick == 121:
                        manager.submit_order(maker, "ask", "ask", "F01", Side.SELL, 101, 50)
                        manager.submit_order(maker, "bid", "bid", "F01", Side.BUY, 99, 20)
                        fill = manager.submit_order(entrant, "take", "take", "F01", Side.BUY, 101, 5)
                        self.assertEqual(len(fill.trades), 1)
                        manager.submit_order(entrant, "own", "own", "F01", Side.BUY, 100, 10)
                    elif tick == 122:
                        manager.cancel_order(maker, "cancel-ask", "ask")
                    elif tick == 123:
                        manager.cancel_order(maker, "cancel-bid", "bid")
                    elif tick == 124:
                        manager.submit_order(maker, "ask2", "ask2", "F01", Side.SELL, 102, 30)
            risk = BoundQuoteRiskPolicyV2(120, 4, 4, 500, 4, 100)
            rex = digest(risk_execution_identity(context, "entrant", risk))
            before = file_sha(db)
            old = replay_fee_bound_quote_risk_v2(
                db, context, "entrant", risk, expected_risk_policy_sha256=risk.commitment,
                expected_risk_execution_sha256=rex,
            )
            self.assertEqual(old["coverage"]["expected_market_points"], 5)
            self.assertEqual(old["actual_paid_settlement"]["positions"], {"F01": 5})
            identity = old["fee_trace_identity"]
            policy = LiquidityPolicy(120, 124, 1, (("F01", 100),), (1000, 5000))
            kwargs = dict(
                expected_liquidity_policy_sha256=policy.commitment,
                expected_risk_policy_sha256=risk.commitment,
                expected_risk_execution_sha256=rex, expected_db_sha256=before,
                expected_head_sequence=identity["verified_head_sequence"],
                expected_head_sha256=identity["verified_head_sha256"],
                expected_state_fingerprint=old["state_fingerprint"],
                expected_risk_rows_sha256=old["rows_sha256"],
            )
            result = evaluate_diagnostic(db, context, "entrant", risk, policy, **kwargs)
            self.assertEqual(result["symbol_cells"], 5)
            self.assertEqual(result["first_observed_cut"]["tick"], 120)
            self.assertEqual(result["last_observed_cut"]["tick"], 124)
            self.assertLess(result["last_observed_cut"]["sequence"], identity["verified_head_sequence"])
            self.assertEqual(result["two_sided_quoted_cells"], 1)
            self.assertEqual(result["two_sided_fresh_cells"], 1)
            buy, sell, buy2, sell2 = result["by_tier_and_side"]
            self.assertEqual((buy["full_fill_cells"], buy["zero_fill_cells"]), (2, 3))
            self.assertEqual((sell["full_fill_cells"], sell["zero_fill_cells"]), (2, 3))
            self.assertEqual((buy2["partial_fill_cells"], buy2["zero_fill_cells"]), (2, 3))
            self.assertEqual((sell2["partial_fill_cells"], sell2["zero_fill_cells"]), (2, 3))
            self.assertEqual((buy2["reference_filled_minor"], sell2["reference_filled_minor"]), (7500, 4000))
            self.assertEqual(result["original_risk_rows_sha256"], old["rows_sha256"])
            self.assertEqual(result["original_state_fingerprint"], old["state_fingerprint"])
            self.assertFalse(result["ranking_eligible"])
            self.assertNotIn("rows", result)
            self.assertEqual(evaluate_diagnostic(db, context, "entrant", risk, policy, **kwargs), result)
            for bad in (
                {**kwargs, "expected_db_sha256": "0"*64},
                {**kwargs, "expected_risk_rows_sha256": "0"*64},
                {**kwargs, "expected_head_sha256": "0"*64},
                {**kwargs, "expected_liquidity_policy_sha256": "0"*64},
            ):
                with self.assertRaises(ValueError):
                    evaluate_diagnostic(db, context, "entrant", risk, policy, **bad)
            again = replay_fee_bound_quote_risk_v2(
                db, context, "entrant", risk, expected_risk_policy_sha256=risk.commitment,
                expected_risk_execution_sha256=rex,
            )
            self.assertEqual(old, again)
            self.assertEqual(file_sha(db), before)
            # Actual short V14 replay from an exact distinct copied DB. ACLs
            # are controlled test doubles on Linux; separate native original
            # genesis probe measured real DACL and exclusive-copy primitive.
            bridge = runpy.run_path(str(Path(__file__).resolve().parents[1]/
                                       "endogenous_product/owner_liquidity_bridge.py"))
            sid="fixture-owner"
            acl=Mock()
            acl.directory_acl_ok.return_value=True
            legacy={"owner":"S-1-5-32-544","protected":True,"rules":[
                {"sid":p,"access":"Allow","inherited":False,"rights":2032127,
                 "inheritance":0,"propagation":0}
                for p in ("S-1-5-18","S-1-5-32-544","S-1-3-4")]}
            target_acl={"owner":"S-1-5-32-544","protected":False,"rules":[]}
            acl.read_acl.side_effect=lambda p,*a,**k: legacy if p==db else target_acl
            acl.inherited_file_acl_ok.side_effect=lambda a,s: a is target_acl
            h=SimpleNamespace(GIB=1<<30,file_sha=file_sha)
            iv={"files":{"full.sqlite3":{"bytes":db.stat().st_size,"sha256":before}}}
            snap, copy_report=bridge["copy_verified_db"](
                h,acl,sid,sid,root,diag,iv,{"sealed_database_sha256":before})
            try:
                self.assertEqual(evaluate_diagnostic(snap,context,"entrant",risk,policy,**kwargs),result)
                self.assertEqual(file_sha(db),file_sha(snap))
                self.assertTrue(copy_report["copy_distinct_identity"])
                print("short V14 copy bytes=%d sampled RSS=%d samples=%d" %
                      (copy_report["transient_copy_disk_bytes"],copy_report["copy_sampled_process_rss_bytes"],
                       copy_report["copy_rss_samples"]))
            finally:
                bridge["remove_owned_copy"](acl,snap)
            self.assertFalse(snap.exists())
            self.assertEqual(file_sha(db),before)


if __name__ == "__main__":
    unittest.main()

"""Pure native harness source checks. No seed derivation, nominal world or exchange."""
from __future__ import annotations

import ast
import copy
import importlib.util
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "tools" / "endogenous_public_study_native"
SPEC = importlib.util.spec_from_file_location("native_harness_source_test", HERE / "native_driver.py")
assert SPEC is not None and SPEC.loader is not None
driver = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(driver)

# Deliberately fictional, non-seed commitments. Validation tests do not call
# derive_seed_slots or the freeze/host/supervise entry points.
H = "a" * 64
K = "b" * 64
COMMIT = "c" * 40
TREE = "d" * 40
SLOTS = [{"slot": n, "H0_arm_sha256": H, "H_arm_sha256": K} for n in range(1, 5)]


def approval() -> dict:
    return {
        "version": driver.STAGE_A_VERSION, "scope": "four-public-slots-nominal-fee-source-no-exchange",
        "design_commit": COMMIT, "design_sha256": H, "source_commit": COMMIT, "source_tree": TREE,
        "prior_runtime_zip_sha256": driver.PRIOR_RUNTIME_ZIP_SHA,
        "prior_runtime_manifest_sha256": driver.PRIOR_MANIFEST_SHA,
        "runtime_hash_lock_sha256": driver.RUNTIME_LOCK_SHA,
        "runner_files_sha256": {}, "verifier_files_sha256": {},
        "verifier_entrypoint": "invalid-fixture-not-executed.py", "metric_entrypoint": "",
        "approved_seed_slots": [{"slot": n} for n in range(1, 5)],
        "aggregate_reducer_commit": driver.AGGREGATOR_COMMIT,
        "aggregate_reducer_tree": driver.AGGREGATOR_TREE,
        "aggregate_reducer_sha256": driver.AGGREGATOR_SHA,
        "no_exchange_no_DB": True, "stage_b_authorized": False, "no_reroll": True,
    }


def activation() -> tuple[dict, dict]:
    p = {"design_sha256": H, "cohort_sha256": K, "slots": SLOTS}
    owner = {
        "version": driver.STAGE_B_VERSION, "scope": "four-fixed-public-pairs",
        "external_precommit_sha256": H, "freeze_bundle_sha256": K,
        "freeze_bundle_manifest_sha256": H, "design_sha256": H, "cohort_sha256": K,
        "slots": copy.deepcopy(SLOTS), "arm_order": ["H0", "H"], "max_parallel_slots": 2,
        "no_reroll": True, "no_replacement": True, "preserve_all_outcomes": True,
        "no_HTTP": True, "no_LLM": True, "ranking_eligible": False, "score_eligible": False,
    }
    return p, owner


def safe_result() -> dict:
    def proof(arm: str) -> dict:
        return {
            "arm_kind": arm, "actual_completed_tick": 841, "actual_market_windows": 720,
            "actual_explicit_hold_applications": 180, "actual_own_actions": 0, "actual_own_fills": 0,
            "verified_paid_cut_count": 181, "actual_paid_fee_minor": 0, "actual_cash_minor": 100_000_000,
            "actual_independent_system_fee_minor": 0, "actual_all_history_formal_trades": 0,
            "actual_formal_trades": 0, "actual_formal_volume": 0, "actual_formal_turnover_minor": 0,
            "independently_verified_history_bars_sha256": H, "history_counts": {},
            "semantic_pre_effect_paid_accounts_sha256": H, "semantic_pre_effect_public_sha256": H,
            "semantic_pre_effect_actor_sha256": H, "semantic_pre_public_paid_accounts_sha256": H,
            "semantic_pre_public_full_projection_sha256": H, "full_projection_verified": True,
            "external_endogenous_actor_intent_replay_verified": True,
            "actual_actor_replay": {
                "actual_independent_actor_generations": 84000, "actual_verified_cancels": 0,
                "actual_verified_submits": 0, "actor_audit": {}, "semantic_actual_checkpoints": {"312": {}, "360": {}},
                "role_sizing": {}, "all_840_actor_diagnostics": {}, "formal_720_actor_diagnostics": {},
                "actual_paid_coverage": {"formal_paid_trades": 0, "formal_paid_shares": 0, "formal_paid_turnover_minor": 0,
                                         "role_genesis_capital": {"value": {"accounts": 20}}},
                "scope": "Independent report/sentiment/anchor/RNG/intent/reservation/sizing formulas from externally admitted public rows and pre-action replay states; exact durable cancel/submit/receipt and actual paid role flow. Exchange implementation replay shared with attested wheel; outer separate all-account settlement, history, public projection and immutable source/admission required.",
                "independent_actor_replay_state_fingerprint": H, "independent_actor_replay_fee_state_sha256": H,
                "actual_terminal_sequence": 1,
            },
            "peak_sampled_process_rss_bytes": 1, "peak_sampled_arm_workspace_bytes": 1,
            "prior_day_maps": 30, "H_accepted_physical_branch": arm == "H",
            "H0_verified_actual_null_boundary": arm == "H0", "sealed_db_sha256": H, "sealed_db_bytes": 1,
        }
    return {
        "version": "endogenous-public-study-independent-evidence-v2",
        "status": "independent-actual-public-study-slot-verified-unranked",
        "cohort_sha256": K, "design_sha256": H, "inventory_sha256": H,
        "slot": 1, "public_study_seed": 1,  # fixed fake fixture, not derived study seed
        "H": proof("H"), "H0": proof("H0"),
        "actual_market_causal_model_contrast": {
            "version":"public-known-hold-pair-causal-metrics-v1", "semantic_pre_effect_equal":True,
            "pre_effect_market_windows":192,"pre_effect_tick":312,"target_symbols":["F01","F06","F11","F16"],
            "non_target_symbols":[],"non_target_interpretation":"descriptive network spillover, not untreated control basket",
            "periods":{},"scope":"one known public deterministic model pair, no formal rank or real-world causal generalization",
            "pre_public_semantics": {},
        },
        "actual_nominal_physical_flow_contrast": {
            "pre_effect_truth_equal":True,"true_effective_days":list(range(8,18)),
            "non_target_interpretation":"descriptive network spillover, not untreated control basket",
            "periods":{},"scope":"actual nominal model ledger paid physical flows; no equity price assignment",
        },
        "actual_nominal_binding": {
            "binding":False,"frozen_reference_delta_bps":{"numerator":0,"denominator":1},
            "nominal_paid_quantity_delta":0,"nominal_paid_payment_minor_delta":0,
            "actual_quantity_component_divergence":False,"actual_payment_component_divergence":False,
            "actual_seller_rows_sha256":H,"frozen_direction":None,"actual_signed_paid_delta_bps":None,
            "actual_complete_paired_target_paid_support":False,"primary_success":False,
        },
        "primary_success": False,
        "liquidity_diagnostic": {"H":{},"H0":{},"separate_all_arm_all_phase_screen":False,"does_not_select_or_replace_slots":True},
        "ranking_eligible": False, "score_eligible": False, "HTTP_session": False,
        "terminal_HTTP_ACK": None, "LLM_participant": False, "full_hour_completed": False,
        "scope": "one fixed prospective public-seed 20/100 matched deterministic model pair, independently reprocessed actual 840 ticks/all roles, physical/public/cut/fee/paid and order replay; absent support and contrary effect retained, not judged technical failure; no formal rank, blind skill, real-time hour or real-world generalization",
    }


class TestNativeHarnessSource(unittest.TestCase):
    def test_stage_a_only_four_ordered_slots_no_exchange(self) -> None:
        d = {"source_commit": COMMIT, "source_tree": TREE}
        driver._stage_a_common(approval(), H, d)
        for key, value in (("stage_b_authorized", True), ("no_exchange_no_DB", False),
                           ("approved_seed_slots", [{"slot": 1}]), ("design_commit", "unknown"),
                           ("no_reroll", False)):
            a = approval()
            a[key] = value
            with self.assertRaises(ValueError):
                driver._stage_a_common(a, H, d)

    def test_stage_b_requires_one_exact_four_pair_activation(self) -> None:
        p, a = activation()
        driver._activation(a, p, H, K, H)
        for key, value in (("max_parallel_slots", 3), ("slots", SLOTS[:2]),
                           ("arm_order", ["H", "H0"]), ("no_replacement", False),
                           ("preserve_all_outcomes", False), ("ranking_eligible", True)):
            bad = copy.deepcopy(a)
            bad[key] = value
            with self.assertRaises(ValueError):
                driver._activation(bad, p, H, K, H)

    def test_safe_result_scientific_red_is_valid_but_no_raw(self) -> None:
        p, _ = activation()
        value = safe_result()
        self.assertFalse(driver._verify_safe_result(driver.canonical(value) + b"\n", p, 1, H, 1)["primary_success"])
        for key, bad in (("inventory_sha256", K), ("ranking_eligible", True), ("slot", 2),
                         ("H0", {"external_endogenous_actor_intent_replay_verified": False}),
                         ("HTTP_session", True), ("public_study_seed", 2)):
            changed = copy.deepcopy(value)
            changed[key] = bad
            with self.assertRaises(ValueError):
                driver._verify_safe_result(driver.canonical(changed) + b"\n", p, 1, H, 1)
        changed = copy.deepcopy(value)
        changed["H"]["actual_actor_replay"]["actor_audit"]["token"] = "unapproved-value"
        with self.assertRaises(ValueError):
            driver._verify_safe_result(driver.canonical(changed) + b"\n", p, 1, H, 1)

        changed = copy.deepcopy(value)
        changed["H"]["actual_actor_replay"]["actor_audit"]["text"] = "/home/private/file"
        with self.assertRaises(ValueError):
            driver._verify_safe_result(driver.canonical(changed) + b"\n", p, 1, H, 1)

    def test_host_safe_status_nested_numeric_maps_and_scope(self) -> None:
        p, _ = activation()
        good = {"version": "endogenous-public-study-hold-slot-runtime-v2", "cohort_sha256": K,
                "slot": 1, "host_status": "completed-engineering-only", "actual_completed_arms": ["H0", "H"],
                "actual_market_windows": {"H0": 720, "H": 720},
                "actual_explicit_hold_decisions": {"H0": 180, "H": 180},
                "actual_db_bytes": {"H0": 1, "H": 1}, "peak_sampled_process_rss_bytes": {"H0": 1, "H": 1},
                "peak_sampled_arm_workspace_bytes": {"H0": 1, "H": 1},
                "external_independent_causal_verification": "pending",
                "external_endogenous_actor_intent_replay": "pending",
                "ranking_eligible": False, "score_eligible": False, "full_hour_completed": False}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw, safe = root / "raw", root / "safe"
            raw.mkdir(); safe.mkdir()
            proof = raw / "safe-endogenous-slot-engine-status.json"
            proof.write_bytes(driver.canonical(good) + b"\n")
            driver._copy_host_status(safe, raw, p, 1)
            self.assertEqual((safe / "safe-host-engine-status.json").read_bytes(), proof.read_bytes())
            for field, val in (("actual_db_bytes", {"H0": 1, "H": "C:\\private.db"}),
                               ("actual_market_windows", {"H0": 720, "H": 719}),
                               ("external_independent_causal_verification", "arbitrary text")):
                changed = copy.deepcopy(good)
                changed[field] = val
                proof.write_bytes(driver.canonical(changed) + b"\n")
                with self.assertRaises(ValueError):
                    driver._copy_host_status(safe, raw, p, 1)

    def test_outer_schema_rejection_retains_actual_zero_exits(self) -> None:
        p, _ = activation()
        def process(label: str) -> dict:
            return {"label": label, "actual_process_exit_code": 0, "resource_samples": 1,
                    "peak_sampled_tree_rss_bytes": 1, "peak_pair_workspace_bytes": 1,
                    "peak_per_arm_workspace_bytes": {"H":1,"H0":1},
                    "peak_per_arm_db_bytes": {"H":1,"H0":1},"wall_seconds":1.0,
                    "failure": None,"measurement_scope":"sampled-trusted-process-tree-and-disk-not-hard-isolation"}
        h, v = process("host"), process("verifier")
        status = driver._safe_supervisor_status(Namespace(slot=1), p, h, v,
                                                "verifier-result-rejected-retained-no-retry")
        self.assertEqual(status["actual_verifier_process"]["actual_process_exit_code"], 0)
        self.assertIsNone(status["actual_verifier_process"]["failure"])
        self.assertFalse(status["ranking_eligible"])
        self.assertEqual(driver._safe_supervisor_status(Namespace(slot=1), p, h, None,
                          "host-result-rejected-retained-no-retry")["actual_host_process"]["actual_process_exit_code"], 0)
        bad = copy.deepcopy(v)
        bad["peak_per_arm_db_bytes"]["H"] = "private/path"
        with self.assertRaises(ValueError):
            driver._safe_supervisor_status(Namespace(slot=1), p, h, bad, "verifier-result-rejected-retained-no-retry")

    def test_exact_canonical_record_no_duplicates_no_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "record.json"
            driver.record(path, {"a": 1})
            self.assertEqual(driver.read_record(path, driver.file_sha(path)), {"a": 1})
            with self.assertRaises(FileExistsError):
                driver.record(path, {"a": 2})
            bad = root / "duplicate.json"
            bad.write_bytes(b'{"a":1,"a":2}')
            with self.assertRaises(ValueError):
                driver.read_record(bad, driver.file_sha(bad))
            with self.assertRaises(ValueError):
                driver.read_record(path, H)

    def test_templates_inert_fixed_matrix_safe_only(self) -> None:
        a = (HERE / "native_stage_a_workflow_inert.yml.txt").read_text()
        b = (HERE / "native_stage_b_workflow_inert.yml.txt").read_text()
        self.assertIn("if: ${{ false }}", a)
        self.assertIn("if: ${{ false }}", b)
        self.assertIn("max-parallel: 2", b)
        self.assertIn("fail-fast: false", b)
        self.assertIn("slot: [1, 2]", b)
        self.assertIn("slot: [3, 4]", b)
        self.assertIn("needs: [first-wave]", b)
        self.assertIn("needs.first-wave.result == 'success'", b)
        self.assertIn("if: always()", b)
        uploads = [
            part.split("  second-wave:", 1)[0].split("  wave-status:", 1)[0]
            for part in b.split("actions/upload-artifact")[1:]
        ]
        for upload in uploads:
            self.assertNotIn("private-actual", upload)
            self.assertNotIn("private-supervisor", upload)
            self.assertNotIn("**", upload)
        self.assertIn("safe-independent-slot-result.json", uploads[0])

    def test_freeze_no_market_and_gate_before_seed_derivation(self) -> None:
        source = (HERE / "native_driver.py").read_text()
        tree = ast.parse(source)
        freeze = next(x for x in tree.body if isinstance(x, ast.FunctionDef) and x.name == "_freeze")
        text = ast.get_source_segment(source, freeze)
        assert text is not None
        pos = text.index("c.derive_seed_slots")
        self.assertLess(text.index("_stage_a_common"), pos)
        self.assertLess(text.index("_exact_code"), pos)
        self.assertLess(text.index("verify_runtime_source_lock_v1("), pos)
        self.assertLess(text.index("verifier_help ="), pos)
        self.assertNotIn("run_endogenous_public_study_slot", text)
        self.assertNotIn("initialize_fee_execution", text)
        self.assertNotIn("write_nominal_physical_ledger", text)


if __name__ == "__main__":
    unittest.main()

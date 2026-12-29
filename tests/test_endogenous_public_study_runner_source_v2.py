"""Source-level rejection/true-null path fixtures; never initialize or execute a market."""
from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock, patch

from marketworld.scenarios.bound_formal_engine import BoundFormalEngine, DurableCut, canonical
from marketworld.scenarios.endogenous_public_study_formal_v2 import EndogenousPublicStudyFormalEngineV2
from marketworld.scenarios.endogenous_public_study_runtime_v2 import run_endogenous_public_study_slot
from marketworld.scenarios.public_study_cohort_v2 import PublicStudyNullStimulus


class TestEndogenousPublicStudyRunnerSourceV2(unittest.TestCase):
    def test_unadmitted_cohort_rejected_before_side_effects(self) -> None:
        with patch(
            "marketworld.scenarios.endogenous_public_study_runtime_v2.prepare_study_genesis"
        ) as prepare:
            with self.assertRaises(RuntimeError):
                run_endogenous_public_study_slot(
                    Path("never-created-test-fixture"), cast(Any, object()), 1,
                    expected_cohort_sha256="a" * 64,
                    expected_h0_arm_sha256="b" * 64,
                    expected_h_arm_sha256="c" * 64,
                    source_lock_bytes=b"", source_artifacts=cast(Any, object()),
                    common_manifest_bytes=b"", h0_edition_bytes=b"", h_edition_bytes=b"",
                )
            prepare.assert_not_called()

    def test_null_D5_closure_never_calls_physical_branch_helper(self) -> None:
        # Only synthetic state-machine guards; no manager/DB or stimulus generation.
        state = cast(Any, object.__new__(EndogenousPublicStudyFormalEngineV2))
        cut = DurableCut(264, 1, "a" * 64, 0)
        state._study_arm = SimpleNamespace(has_physical=False, kind="H0")
        state._study_stimulus = object.__new__(PublicStudyNullStimulus)
        state._pending = SimpleNamespace(market_window=144)
        state._completed_decisions = 36
        state._branch = None
        state._null_control_boundary = None
        state._published = True
        state._cut = Mock(return_value=cut)
        state._check_budget = Mock()
        state._manager = Mock()
        state._run_id = "fixture"
        with patch.object(BoundFormalEngine, "_close_window") as physical, patch(
            "marketworld.scenarios.endogenous_public_study_formal_v2.stream_state_fingerprint",
            return_value="b" * 64,
        ):
            state._close_window()
        physical.assert_not_called()
        self.assertIsNone(state._branch)
        self.assertFalse(state.null_control_boundary.has_physical_command)
        self.assertEqual(state.null_control_boundary.market_window, 144)
        self.assertEqual(state.null_control_boundary.cut, cut)

    def test_actual_H_branch_mismatch_poisoned_and_rejected(self) -> None:
        state = cast(Any, object.__new__(EndogenousPublicStudyFormalEngineV2))
        state._study_arm = SimpleNamespace(
            has_physical=True, nominal=SimpleNamespace(shocked_ledger_sha256="a" * 64),
        )

        def fake_close(current: Any) -> None:
            current._completed_windows = 144
            current._branch = SimpleNamespace(candidate_ledger_sha256="b" * 64)
            current._poisoned = False

        with patch.object(BoundFormalEngine, "_close_window", new=fake_close):
            with self.assertRaises(RuntimeError):
                state._close_window()
        self.assertTrue(state._poisoned)

        def fake_close_exact(current: Any) -> None:
            current._completed_windows = 144
            current._branch = SimpleNamespace(candidate_ledger_sha256="a" * 64)

        with patch.object(BoundFormalEngine, "_close_window", new=fake_close_exact):
            state._close_window()

    def test_nonhold_or_wrong_cut_rejected_before_order_application(self) -> None:
        state = cast(Any, object.__new__(EndogenousPublicStudyFormalEngineV2))
        state._pending = SimpleNamespace(decision_round=1, cut=DurableCut(121, 1, "a" * 64, 2))
        state._published = True
        state._require_cut = Mock()
        with patch.object(BoundFormalEngine, "apply_decision") as apply:
            with self.assertRaises(ValueError):
                state.apply_decision(canonical({
                    "protocol": "marketworld-economic-window-v1", "round": 1,
                    "observed_revision": 1, "actions": [],
                }))
            with self.assertRaises(ValueError):
                state.apply_decision(canonical({
                    "protocol": "marketworld-economic-window-v1", "round": 1,
                    "observed_revision": 2, "actions": [{
                        "kind": "submit", "order_id": "fixture-order", "instrument_id": "F01",
                        "side": "buy", "price_ticks": 1, "quantity": 1,
                    }],
                }))
            apply.assert_not_called()


if __name__ == "__main__":
    unittest.main()

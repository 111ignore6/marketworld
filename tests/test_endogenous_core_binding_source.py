"""Source-only commitment and history replay fixtures; no market/database execution."""
from __future__ import annotations

import unittest
from dataclasses import asdict

from marketworld.scenarios.bound_fee_history_writer import replay_endogenous_reports
from marketworld.scenarios.bound_policy_core import (
    ENDOGENOUS_PROFILE,
    PROFILE,
    VERSION,
    PolicyPlanCore,
    canonical,
    digest,
    fixed_policy_record,
    fixed_world_config,
)
from marketworld.scenarios.economic_world import Disclosure, PublicWindow
from marketworld.scenarios.endogenous_policy import EndogenousPolicy
from marketworld.scenarios.public_known_hold_formal import PublicKnownHoldFormalEngineV1
from marketworld.scenarios.public_known_maker_center_ablation import MakerCenterHoldFormalEngine
from marketworld.scenarios.runtime_source_lock_v1 import ExpectedRuntimeArtifactsV1


class TestEndogenousCoreBindingSource(unittest.TestCase):
    def test_legacy_canonical_record_preserved_and_new_profile_committed(self) -> None:
        self.assertEqual(fixed_policy_record(), fixed_policy_record(PROFILE))
        self.assertEqual(
            digest(canonical(fixed_policy_record())),
            "b3f2d036badb998383d9c1e09f3cf12e7f0abb442c6f60a0d38f88779b1e8657",
        )
        # Synthetic commitment shape only; the fixed zero literal never initializes a world.
        artifacts = ExpectedRuntimeArtifactsV1("1" * 40, "2" * 40, "3" * 64,
                                               "4" * 64, "5" * 64)
        base = {
            "version": VERSION,
            "profile": PROFILE,
            "world_config": asdict(fixed_world_config(0)),
            "stimulus_manifest_sha256": "a" * 64,
            "seed_commitment": "b" * 64,
            "physical_shock_sha256": "c" * 64,
            "nominal_baseline_ledger_sha256": "d" * 64,
            "actual_source_lock_sha256": "e" * 64,
            "source_artifacts": asdict(artifacts),
            "policies": fixed_policy_record(),
        }

        def load(record: object) -> PolicyPlanCore:
            raw = canonical(record)
            return PolicyPlanCore(raw, digest(raw), "e" * 64, artifacts)

        old = load(base)
        new = dict(base, profile=ENDOGENOUS_PROFILE, policies=fixed_policy_record(ENDOGENOUS_PROFILE))
        current = load(new)
        self.assertNotEqual(old.expected_core_sha256, current.expected_core_sha256)
        self.assertEqual(current.public_commitment()["profile"], ENDOGENOUS_PROFILE)
        self.assertEqual(
            current.record()["policies"]["actors"]["background_role_allocation_policy"],
            "seeded-value-coverage-v1",
        )
        for tampered in (
            dict(new, policies=base["policies"]),
            dict(base, profile=ENDOGENOUS_PROFILE),
            dict(new, profile="uncommitted"),
            dict(new, policies=dict(new["policies"], ranking_eligible=True)),
        ):
            with self.assertRaises(ValueError):
                load(tampered)

    def test_archived_manually_initialized_subclasses_keep_absent_default(self) -> None:
        self.assertIsNone(PublicKnownHoldFormalEngineV1._endogenous)
        self.assertIsNone(MakerCenterHoldFormalEngine._endogenous)

    def test_report_replay_is_public_only_and_issuer_bound(self) -> None:
        def row(day: int, mark: int) -> PublicWindow:
            disclosure = Disclosure("F01", day - 2, day, 4000, 10, 500, mark)
            return PublicWindow(day, 0, 10000, (disclosure,), (),
                                (("F01", mark),), (("composite", mark),))

        first = replay_endogenous_reports([row(-120, 100), row(-119, 200)], {"F01": 1})
        twin = replay_endogenous_reports([row(-120, 800), row(-119, 900)], {"F01": 1})
        wrong_issuer = replay_endogenous_reports([row(-120, 100), row(-119, 200)], {"F01": 2})
        self.assertEqual(first.report_digest, twin.report_digest)
        self.assertNotEqual(first.report_digest, wrong_issuer.report_digest)
        self.assertEqual(first.audit_record()["market_tick"], 0)
        with self.assertRaises(ValueError):
            replay_endogenous_reports([row(-119, 100)], {"F01": 1})
        with self.assertRaises(ValueError):
            first.start_market_window({}, {}, 1)
        live = EndogenousPolicy({"F01": 1})
        live.advance_public(row(-120, 100))
        with self.assertRaises(ValueError):
            live.advance_public(row(-119, 100))


if __name__ == "__main__":
    unittest.main()

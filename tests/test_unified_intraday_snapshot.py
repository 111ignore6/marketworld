"""Source-only guard tests; integrated 720/180 actual proof is separate."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from marketworld.evaluation import unified_intraday_snapshot as snapshot
from marketworld.scenarios.economic_trial import _init_manifest
from marketworld.scenarios.economic_world import WorldConfig, generate_world


class PacedSourceGuards(TestCase):
    def test_source_snapshot_requires_exact_files_and_rejects_official(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in snapshot.FILES:
                (root / name).write_bytes(b"fixture")
            committed = snapshot.paced_snapshot_commitment(root)
            (root / "research-report.json").write_bytes(b"draft-final-report-frozen-separately")
            self.assertEqual(snapshot.paced_snapshot_commitment(root), committed)
            for name in (
                "report.json",
                "failure.json",
                "private-unified-edition.json",
                "private-network-ledger.jsonl",
                "market.sqlite3-wal",
            ):
                p = root / name
                p.write_bytes(b"forbidden")
                with self.assertRaisesRegex(ValueError, "official, failed, unsealed"):
                    snapshot.paced_snapshot_commitment(root)
                p.unlink()
            (root / "private-operator-decision-exchanges.jsonl").unlink()
            with self.assertRaisesRegex(ValueError, "regular artifact"):
                snapshot.paced_snapshot_commitment(root)

    def test_actual_six_window_world_not_relabelled_as_paced(self):
        world = generate_world(WorldConfig(42, "normal", firms=20, background_traders=100))
        manifest = _init_manifest(
            world,
            1,
            "notional-v1",
            "continuous-v1",
            background_role_allocation_policy="seeded-stratified-v1",
        )
        with TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(ValueError, "world regeneration differs"):
                snapshot.audit_paced_market_snapshot(Path(tmp), world, manifest, {})

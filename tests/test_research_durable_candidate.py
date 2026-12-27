"""Optional actual-evidence integration: set MARKETWORLD_RESEARCH_WORLD."""

import json
import os
import shutil
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from marketworld.evaluation.research_durable import FILES, artifact_commitment, durable_research


class ArtifactTests(unittest.TestCase):
    def test_sidecar_refused(self):
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for name in FILES:
                (root / name).write_bytes(b"fixture")
            (root / "market.sqlite3-wal").write_bytes(b"extra")
            with self.assertRaisesRegex(ValueError, "sidecar"):
                artifact_commitment(root)

    def test_symlink_refused(self):
        # Windows symlink requires permission; no obligation to bypass it.
        with TemporaryDirectory() as temp:
            root = Path(temp)
            for name in FILES:
                (root / name).write_bytes(b"fixture")
            link = root / "report.json"
            link.unlink()
            try:
                link.symlink_to(root / "world-config.json")
            except OSError:
                self.skipTest("symbolic link unavailable")
            with self.assertRaisesRegex(ValueError, "regular artifact"):
                artifact_commitment(root)


@unittest.skipUnless(
    os.environ.get("MARKETWORLD_RESEARCH_WORLD"), "operator-owned real evidence directory needed"
)
class ActualEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.source = Path(os.environ["MARKETWORLD_RESEARCH_WORLD"])
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in FILES:
            shutil.copyfile(self.source / name, self.root / name)
        self.commitment = artifact_commitment(self.root)

    def test_actual_replay_and_nonmutating_candidate(self):
        report = durable_research(self.root, self.commitment)
        self.assertEqual(report["legacy_v1_metrics"]["period_count"], 181)
        self.assertEqual(report["research_report"]["marked_curve_diagnostic"]["period_count"], 180)
        self.assertEqual(report["metric_differences_candidate_minus_legacy"]["total_return"], 0)
        self.assertTrue(report["provenance"]["integrity_and_replay_verified"])
        self.assertEqual(artifact_commitment(self.root), self.commitment)

    def test_artifact_commitment_detects_changed_report(self):
        path = self.root / "report.json"
        path.write_bytes(path.read_bytes() + b"\n")
        with self.assertRaisesRegex(ValueError, "commitment differs"):
            durable_research(self.root, self.commitment)

    def test_public_projection_detects_recommitted_false_window(self):
        path = self.root / "public-window-evidence.jsonl"
        lines = path.read_text().splitlines()
        row = json.loads(lines[-1])
        row["public_window_sha256"] = "0" * 64
        lines[-1] = json.dumps(row)
        path.write_text("\n".join(lines) + "\n")
        with self.assertRaisesRegex(ValueError, "public window evidence differs"):
            durable_research(self.root, artifact_commitment(self.root))

    def test_future_or_different_policy_scope_rejected(self):
        path = self.root / "report.json"
        obj = json.loads(path.read_text())
        obj["maker_quote_anchor_policy"] = "reference-on-untraded-v1"
        path.write_text(json.dumps(obj))
        with self.assertRaisesRegex(ValueError, "supported completed"):
            durable_research(self.root, artifact_commitment(self.root))

    def test_recommitted_corrupt_sealed_head_rejected(self):
        with closing(sqlite3.connect(self.root / "market.sqlite3")) as db:
            db.execute("UPDATE runs SET head_hash=?", (b"x" * 32,))
            db.commit()
        with self.assertRaises((ValueError, RuntimeError)):
            durable_research(self.root, artifact_commitment(self.root))


if __name__ == "__main__":
    unittest.main()

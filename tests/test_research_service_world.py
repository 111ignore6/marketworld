import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from pydantic import ValidationError

from marketworld.control.economics import EconomicSettings
from marketworld.scenarios.economic_matrix_dispatch import _validate_report
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.network_accounting import audit_accounted_days
from marketworld.scenarios.network_world import (
    generate_network_world,
    verify_network_ledger,
    write_network_ledger,
)
from marketworld.scenarios.research_service_world import (
    RESEARCH_VERSION,
    generate_research_service_world,
    service_schedule,
    verify_research_service_ledger,
    write_research_service_ledger,
)


class TestResearchServiceWorld(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        seed = int.from_bytes(
            sha256(b"marketworld-service-cost-study-v1:000").digest()[:8], "big"
        )
        cls.config = WorldConfig(seed=seed)
        cls.baseline = generate_network_world(cls.config)
        cls.research = generate_research_service_world(cls.config, "severe")

    def test_canonical_bytes_unchanged(self):
        self.assertEqual(
            self.baseline.ledger_sha256,
            "73d295c0e7d7413086db83b7f67a183fb2bc814dfdcf1474ae5507477bb16809",
        )

    def test_schedule_bounds_and_seed_replay(self):
        self.assertEqual(self.research.schedule, service_schedule(self.config, "severe"))
        self.assertNotEqual(
            self.research.schedule, service_schedule(WorldConfig(seed=1), "severe")
        )
        for severity, low, high in (("elevated", 12500, 15000), ("severe", 17500, 20000)):
            schedule = service_schedule(self.config, severity)
            self.assertEqual([d for d, _ in schedule], list(range(123, 143)))
            self.assertTrue(all(low <= v <= high for _, v in schedule))

    def test_truth_cash_and_delayed_projection(self):
        self.assertEqual(self.baseline.truth[:123], self.research.truth[:123])
        self.assertNotEqual(self.baseline.truth[123], self.research.truth[123])
        self.assertEqual(
            [x for x in self.baseline.trading if x.day < 5],
            [x for x in self.research.trading if x.day < 5],
        )
        self.assertNotEqual(
            [x for x in self.baseline.trading if x.day == 5],
            [x for x in self.research.trading if x.day == 5],
        )
        self.assertEqual(
            self.research.summary["initial_money_minor"], self.research.summary["final_money_minor"]
        )
        with self.assertRaisesRegex(ValueError, "service payment"):
            audit_accounted_days(
                self.baseline.network_firms,
                self.baseline.opening,
                self.baseline.opening_external_cash_minor,
                self.research.truth,
            )

    def test_public_notices_only_released_actual_rate(self):
        rates = dict(self.research.schedule)
        count = 0
        for window in self.research.trading:
            expected = rates.get(self.config.history_days + window.day - 2)
            notices = [x for x in window.news if x.event_id.startswith("service-cost-day-")]
            if expected is None or window.window != 0:
                self.assertEqual(notices, [])
                continue
            count += len(notices)
            self.assertEqual(len(notices), 5)
            for notice in notices:
                self.assertEqual(notice.signal_bps, 0)
                self.assertFalse(notice.unverified)
                self.assertIn(f"tariff {expected} basis points", notice.headline)
        self.assertEqual(count, 100)

    def test_official_admission_rejects_research_marker(self):
        with self.assertRaises(ValidationError):
            EconomicSettings(seed=1, world_model=RESEARCH_VERSION)
        with self.assertRaisesRegex(ValueError, "research-only"):
            _validate_report({"research_only": True, "score_eligible": False}, {}, {})

    def test_research_ledger_provenance_and_reject_tampering(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "candidate.jsonl"
            digest = write_research_service_ledger(self.research, p)
            self.assertEqual(digest, self.research.ledger_sha256)
            actual, recreated = verify_research_service_ledger(self.config, "severe", p)
            self.assertEqual(actual, digest)
            self.assertEqual(recreated.schedule, self.research.schedule)
            lines = p.read_bytes().splitlines(keepends=True)
            header = json.loads(lines[0])
            self.assertEqual(header["version"], RESEARCH_VERSION)
            self.assertEqual(
                header["research"]["service_cost_schedule"],
                [list(x) for x in self.research.schedule],
            )
            header["research"]["service_cost_schedule"][0][1] += 1
            p.write_bytes(
                json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
                + b"\n" + b"".join(lines[1:])
            )
            with self.assertRaisesRegex(ValueError, "retained research"):
                verify_research_service_ledger(self.config, "severe", p)

    def test_official_ledger_rejects_candidate(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "candidate.jsonl"
            with self.assertRaisesRegex(ValueError, "canonical NetworkWorld"):
                write_network_ledger(self.research, path)  # type: ignore[arg-type]
            write_research_service_ledger(self.research, path)
            with self.assertRaisesRegex(ValueError, "retained network ledger differs"):
                verify_network_ledger(self.baseline, path)
            with self.assertRaisesRegex(ValueError, "canonical NetworkWorld"):
                verify_network_ledger(self.research, path)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()

"""Platform-neutral negative checks for the unchanged-package bridge logic.

These are not a Windows ACL or product-native execution qualification.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import runpy
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent
B = runpy.run_path(str(HERE / "owner_liquidity_bridge.py"))
U = B["UTIL"]


class BridgeGuardTests(unittest.TestCase):
    def test_wrong_runner_bytes_rejected_before_loading(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "fake.py"
            p.write_text("raise RuntimeError('must never execute')")
            with self.assertRaisesRegex(ValueError, "source differs"):
                B["original_runner"](p)

    def test_sibling_freeze_and_prior_attempt_refusal(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "session"
            root.mkdir()
            diag = Path(t) / "diagnostics"
            for name in ("private-precommit.json", "private-activation-seal.json"):
                (root / name).write_text("{}")
            original = {p.name: p.read_bytes() for p in root.iterdir()}
            a = SimpleNamespace(session=root, diagnostic_root=diag,
                                precommit_sha256="a"*64, activation_sha256="b"*64)
            acl = Mock()
            runner = Mock(FILE_KEYS={}, HOST_COMMIT="host", HOST_TREE="tree")
            runner.load.return_value = (root, acl, "sid", {}, {}, None, None)
            runner.make_root.side_effect = lambda h, acl, path: (path.mkdir() or path, "sid")
            h = SimpleNamespace(canonical=U["canonical"], sha=U["sha"], file_sha=U["file_sha"],
                                record=U["write"])
            base = SimpleNamespace(genesis=SimpleNamespace(
                risk=SimpleNamespace(formal_start_tick=120, end=840, maximum_quote_age_ticks=4),
                fee=SimpleNamespace(config=SimpleNamespace(instruments=(
                    SimpleNamespace(instrument_id="F01", initial_price_ticks=100),
                ))),
            ))
            g = B["freeze"].__globals__
            with patch.dict(g, {"prepared": lambda *args: base}):
                B["freeze"](a, runner, h)
                frozen_path = diag / "private-liquidity-precommit.json"
                rec = json.loads(frozen_path.read_bytes())
                self.assertEqual(rec["liquidity_policy"]["notional_tiers_minor"], [100000, 1000000, 10000000])
                self.assertEqual(rec["primary_precommit_sha256"], "a"*64)
                self.assertEqual(rec["primary_activation_sha256"], "b"*64)
                self.assertEqual({p.name: p.read_bytes() for p in root.iterdir()}, original)
                (root / "private-attempt.json").write_text("{}")
                runner.make_root.reset_mock()
                with self.assertRaisesRegex(ValueError, "already attempted"):
                    B["freeze"](a, runner, h)
                runner.make_root.assert_not_called()
                with self.assertRaisesRegex(ValueError, "separate diagnostic"):
                    B["freeze"](SimpleNamespace(**{**vars(a), "diagnostic_root": root}), runner, h)

    def test_incomplete_gate_and_tampered_freeze_stop_before_evaluator(self):
        runner = Mock()
        runner.gate_decision.return_value = "stop"
        with self.assertRaisesRegex(ValueError, "completion gate"):
            B["verify_completed"](Mock(), runner, Mock(), Mock(), Mock(), "sid", {})
        with tempfile.TemporaryDirectory() as t:
            root, diag = Path(t) / "primary", Path(t) / "diagnostic"
            root.mkdir()
            diag.mkdir()
            freeze = diag / "private-liquidity-precommit.json"
            freeze.write_text("{}")
            a = SimpleNamespace(session=root, diagnostic_root=diag, diagnostic_precommit_sha256="0"*64)
            h = Mock()
            h.read.side_effect = ValueError("exact digest mismatch")
            runner.load.return_value = (root, Mock(), "sid", {}, {}, None, None)
            runner.check_root.return_value = "sid"
            with patch.object(B["diagnose"].__globals__["subprocess"], "run") as child:
                with self.assertRaisesRegex(ValueError, "digest mismatch"):
                    B["diagnose"](a, runner, h)
                child.assert_not_called()


if __name__ == "__main__":
    unittest.main()

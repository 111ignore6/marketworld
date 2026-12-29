"""Platform-neutral negative checks for the unchanged-package bridge logic.

These are not a Windows ACL or product-native execution qualification.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import runpy
import tempfile
import os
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


class CopyGuardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="mw-liquidity-copy-guard-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)/"primary"
        self.diag = Path(self.temp.name)/"diagnostic"
        self.operator = self.root/"operator"
        self.operator.mkdir(parents=True)
        self.diag.mkdir()
        self.db = self.operator/"full.sqlite3"
        self.db.write_bytes(b"disposable expected source bytes"*10)
        self.sid = "test-owner"
        self.sha = U["file_sha"](self.db)
        self.iv = {"files":{"full.sqlite3":{"bytes":self.db.stat().st_size,"sha256":self.sha}}}
        self.primary = {"sealed_database_sha256":self.sha}
        self.legacy = {"protected":True,"owner":"S-1-5-32-544","rules":[
            {"sid":principal,"access":"Allow","inherited":False,"rights":2032127,
             "inheritance":0,"propagation":0}
            for principal in ("S-1-5-18","S-1-5-32-544","S-1-3-4")
        ]}
        self.target_acl = {"protected":False,"owner":"S-1-5-32-544","rules":[]}
        self.acl = Mock()
        self.acl.no_reparse.side_effect = lambda path: (
            (_ for _ in ()).throw(ValueError("reparse prohibited"))
            if path.is_symlink() else None
        )
        self.acl.directory_acl_ok.return_value=True
        self.acl.read_acl.side_effect=lambda path,sid,file=False: (
            self.legacy if path==self.db else self.target_acl
        )
        self.acl.inherited_file_acl_ok.side_effect=lambda a,sid:a is self.target_acl
        self.h=SimpleNamespace(GIB=1<<30,file_sha=U["file_sha"])

    def copy(self, root=None, diag=None, iv=None, primary=None):
        return B["copy_verified_db"](self.h,self.acl,self.sid,self.sid,root or self.root,
                                     diag or self.diag,iv or self.iv,primary or self.primary)

    def test_exact_known_legacy_acl_and_copy_cleanup(self):
        self.assertEqual(B["original_db_acl_profile"](self.legacy,self.acl,self.sid),
                         "exact-python0700-owner-rights-system-administrators-v1")
        p, proof = self.copy()
        self.assertEqual(U["file_sha"](self.db),self.sha)
        self.assertEqual(U["file_sha"](p),self.sha)
        self.assertFalse(os.path.samefile(self.db,p))
        self.assertEqual(proof["transient_copy_disk_bytes"],self.db.stat().st_size)
        self.assertEqual(proof["copy_buffer_limit_bytes"],1<<20)
        self.assertGreater(proof["copy_rss_samples"],0)
        self.assertTrue(proof["strict_inherited_target_acl"])
        B["remove_owned_copy"](self.acl,p)
        self.assertFalse(p.exists())
        self.assertEqual(U["file_sha"](self.db),self.sha)

    def test_arbitrary_acl_owner_flags_are_not_accepted(self):
        import copy
        for transform in (
            lambda x:x["rules"][0].update(sid="arbitrary-grant"),
            lambda x:x.update(owner="unrelated-owner"),
            lambda x:x["rules"][0].update(inherited=True),
            lambda x:x["rules"].append(dict(x["rules"][0])),
            lambda x:x["rules"][0].update(access="Deny"),
        ):
            a=copy.deepcopy(self.legacy);transform(a)
            with self.assertRaises(ValueError):
                B["original_db_acl_profile"](a,self.acl,self.sid)
        self.acl.directory_acl_ok.return_value=False
        with self.assertRaisesRegex(ValueError,"protection differs"):
            self.copy()
        self.assertFalse((self.diag/B["COPY_NAME"]).exists())

    def test_no_arbitrary_path_hash_size_disk_or_hardlinks(self):
        target=self.diag/B["COPY_NAME"]
        badiv={"files":{"full.sqlite3":{"bytes":self.db.stat().st_size+1,"sha256":self.sha}}}
        with self.assertRaises(ValueError):
            self.copy(iv=badiv)
        with self.assertRaises(ValueError):
            self.copy(primary={"sealed_database_sha256":"0"*64})
        with self.assertRaises(ValueError):
            self.copy(diag=self.operator)
        with patch.object(B["copy_verified_db"].__globals__["shutil"],"disk_usage",
                          return_value=SimpleNamespace(free=0)):
            with self.assertRaisesRegex(ValueError,"reserve"):
                self.copy()
        self.h.GIB=16
        with self.assertRaises(ValueError):
            self.copy()
        self.h.GIB=1<<30
        hardlink=self.operator/"extra-link"
        os.link(self.db,hardlink)
        try:
            with self.assertRaisesRegex(ValueError,"hardlink"):
                self.copy()
        finally:
            hardlink.unlink()
        target.write_bytes(b"unrelated existing destination")
        with self.assertRaises(ValueError):
            self.copy()
        self.assertEqual(target.read_bytes(),b"unrelated existing destination")
        self.assertEqual(U["file_sha"](self.db),self.sha)

    def test_bad_copied_hash_and_wrong_target_acl_cleanup(self):
        target=self.diag/B["COPY_NAME"]
        self.h.file_sha=lambda p: "0"*64 if p==target else U["file_sha"](p)
        with self.assertRaisesRegex(ValueError,"copy/hash"):
            self.copy()
        self.assertFalse(target.exists())
        self.assertEqual(U["file_sha"](self.db),self.sha)
        self.h.file_sha=U["file_sha"]
        self.acl.inherited_file_acl_ok.return_value=False
        self.acl.inherited_file_acl_ok.side_effect=lambda a,sid: False
        with self.assertRaisesRegex(ValueError,"copy/hash"):
            self.copy()
        self.assertFalse(target.exists())
        self.assertEqual(U["file_sha"](self.db),self.sha)


if __name__ == "__main__":
    unittest.main()

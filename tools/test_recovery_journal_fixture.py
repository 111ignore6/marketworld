"""Actual child-process termination at each transaction boundary."""
import json
from contextlib import closing
import shutil
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

CLI = Path(__file__).with_name("recovery_journal_fixture.py")


class TestRecovery(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.root = Path(self.t.name) / "fixture"
        self.cmd("init")

    def cmd(self, action, ok=True, extra=()):
        r = subprocess.run([sys.executable,str(CLI),action,str(self.root),*extra],
                           capture_output=True,text=True,timeout=20)
        self.assertEqual(r.returncode,0 if ok else 1)
        return json.loads(r.stdout) if r.stdout else None

    def kill_at(self, fault):
        p = subprocess.Popen([sys.executable,str(CLI),"run",str(self.root),"--fault-ready",fault],
                             stdout=subprocess.PIPE,text=True)
        try:
            self.assertEqual(p.stdout.readline().strip(),"FAULT_READY")
            self.cmd("run",ok=False) # live owner cannot be displaced
            p.kill()
            p.wait(timeout=10)
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            p.stdout.close()

    def verify_restart(self, fault, expected):
        self.kill_at(fault)
        result=self.cmd("run")
        self.assertEqual([r["state"] for r in result],expected)
        self.assertEqual(self.cmd("run"),result) # no reroll, no duplicate launch

    def test_kill_after_claim(self):
        self.verify_restart("a1:claim",["completed","interrupted","completed","completed"])

    def test_kill_uncommitted(self):
        self.verify_restart("a1:uncommitted",["completed","interrupted","completed","completed"])

    def test_kill_after_commit(self):
        self.verify_restart("a1:committed",["completed"]*4)

    def test_receipt_tamper(self):
        self.cmd("run")
        with closing(sqlite3.connect(self.root/"journal.sqlite3")) as db, db:
            db.execute("UPDATE arm SET receipt=X'00' WHERE id='a0'")
        self.cmd("run",ok=False)

    def test_partial_receipt(self):
        with closing(sqlite3.connect(self.root/"journal.sqlite3")) as db, db:
            db.execute("UPDATE arm SET receipt=X'00' WHERE id='a0'")
        self.cmd("run",ok=False)

    def test_stale_snapshot(self):
        old = self.root.parent/"old.sqlite3"
        shutil.copyfile(self.root/"journal.sqlite3",old)
        self.cmd("run")
        trusted = self.cmd("checkpoint")
        shutil.copyfile(old,self.root/"journal.sqlite3")
        self.cmd("run",ok=False,extra=("--expected-checkpoint",trusted))
        self.assertEqual([r["state"] for r in self.cmd("inspect")],["pending"]*4)

    def test_manifest_tamper(self):
        with (self.root/"manifest.json").open("ab") as f:
            f.write(b" ")
        self.cmd("run",ok=False)


if __name__ == "__main__":
    unittest.main()

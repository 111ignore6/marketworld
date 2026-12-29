"""Native no-market diagnostic ACL probe; combine with separate real paid HTTP smoke.

Run in exact Windows CPython 3.12.10 x64 with -I -B and an installed host wheel.
The injected budget exception tests reporting only, not actual RSS exhaustion.
No real market, bearer, raw trace, SID, private path or private payload emitted.
"""
from __future__ import annotations

import hashlib
import importlib.machinery
import importlib.util
import json
import shutil
import sys
import time
from pathlib import Path

from marketworld.scenarios.economic_trial import TrialBudget, TrialBudgetExceeded
from marketworld.scenarios.local_operator_diagnostics import LocalOperatorProgress


def load_local_launcher(path: Path):
    loader = importlib.machinery.SourceFileLoader("exact_local_launcher", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    if spec is None:
        raise RuntimeError("cannot load exact launcher")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = mod
    loader.exec_module(mod)
    return mod


def run(launcher_path: Path) -> dict:
    l = load_local_launcher(launcher_path)
    acl = l._helper(launcher_path.with_name("prior_preview_session.py.txt"),
                    l.PROTECTED_HELPER_SHA, "exact_preview_acl_helper")
    acl.runtime()
    root = acl.own_session()
    sid = acl.current_sid()
    result = {}
    try:
        legacy = root / "legacy-mode-probe"
        legacy.mkdir(mode=0o700)
        # Report only booleans: actual old path DACL behavior is observational,
        # not a claim about why any retained historical RED was unreadable.
        old_file = legacy / "disposable.txt"
        with old_file.open("xb") as f:
            f.write(b"disposable no-credential diagnostic only")
        try:
            result["legacy_file_strict_acl_accepted"] = acl.inherited_file_acl_ok(
                acl.read_acl(old_file, sid, file=True), sid)
        except Exception:
            result["legacy_file_strict_acl_accepted"] = None
        old_file.unlink()
        legacy.rmdir()

        operator = root / "operator"
        l._prepare_local_operator_root(operator, root, acl, sid)
        assert acl.directory_acl_ok(acl.read_acl(operator, sid), sid)
        assert not any(operator.iterdir())
        probe = operator / "disposable.txt"
        with probe.open("xb") as f:
            f.write(b"disposable no-credential diagnostic only")
        assert acl.inherited_file_acl_ok(acl.read_acl(probe, sid, file=True), sid)
        probe.unlink()

        record_path = root / "private-operator-progress.json"
        admission = hashlib.sha256(b"diagnostic-probe-only").hexdigest()
        budget = TrialBudget(wall_seconds=1200)

        def notify(record):
            acl.no_reparse(record_path)
            acl.no_reparse(record_path.with_name(record_path.name+".tmp"))
            acl.atom(record_path, record)

        progress = LocalOperatorProgress(started=time.perf_counter(), admission=admission,
                                         budget=budget, notify=notify)
        for phase in ("bound-genesis", "actual-bound-history", "actual-authenticated-readiness",
                      "actual-formal-windows"):
            progress.enter(phase)
        # These are deliberately injected diagnostic counters, not real fills.
        for i in range(25):
            progress.completed_window(decision=(i+1)%4==0)
        progress.report(exc=TrialBudgetExceeded("rss_bytes", budget.rss_bytes+1, budget.rss_bytes))
        state, safe = l._protected_record(record_path, acl, sid,
                    lambda raw: l._operator_progress_diagnostic(raw, admission))
        assert state == "validated-shape" and safe is not None
        assert safe["reported_status"] == "failed"
        assert safe["reported_phase"] == "actual-formal-windows"
        assert safe["reported_completed_windows"] == 25
        assert safe["reported_completed_decisions"] == 6
        assert safe["reported_budget_exceeded"] == {
            "resource":"rss_bytes", "observed":budget.rss_bytes+1, "limit":budget.rss_bytes}
        assert safe["reported_terminal_ack"] is False
        result.update(version="marketworld-native-local-operator-diagnostic-probe-v1",
                      diagnostic_probe_only=True, no_actual_market=True, no_credentials=True,
                      new_operator_exact_owner_system_acl=True,
                      new_child_exact_inherited_file_acl=True,
                      protected_parent_progress_state=state,
                      bounded_counter_budget_projection=True,
                      no_independent_market_verification=True)
    finally:
        # This exact fresh disposable session contains only synthetic probes.
        acl.no_reparse(root)
        shutil.rmtree(root)
    result["disposable_root_removed"] = not root.exists()
    return result


if __name__=="__main__":
    if len(sys.argv)!=2:
        raise SystemExit("usage: native_operator_diagnostics_probe.py exact-local_launch.py")
    print(json.dumps(run(Path(sys.argv[1]).resolve()), sort_keys=True, separators=(",",":")))

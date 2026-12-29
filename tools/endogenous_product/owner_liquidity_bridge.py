"""Owner-only bridge run under the UNCHANGED delivered portable interpreter.

Freeze a sibling diagnostic policy before the original run. After a completed
run, verify the original runner/primary result and launch a distinct evaluator
process. Does not write, launch or alter the original session or ZIP.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import time
import sys
import types

HERE = Path(__file__).resolve().parent
ADDON = HERE.parents[1]
UTIL = runpy.run_path(str(HERE / "owner_liquidity_identity.py"))
RUNNER_SHA = "ad6c63741221a63f1969d69a22205af47ea295b518abe5db75da42e89b67add4"
FREEZE_VERSION = "marketworld-owner-liquidity-sibling-precommit-v1"
INPUT_VERSION = "marketworld-owner-liquidity-offline-copy-input-v2"
COPY_NAME = "private-liquidity-evaluation-copy.sqlite3"
COPY_BUFFER = 1 << 20
COPY_DISK_RESERVE = 64 << 20
LEGACY_DACL_SIDS = {"S-1-5-18", "S-1-5-32-544", "S-1-3-4"}
TIERS = (100_000, 1_000_000, 10_000_000)


def need(ok, label):
    if not ok:
        raise ValueError(label)


def original_runner(path):
    UTIL["regular"](path)
    raw = path.read_bytes()
    need(UTIL["sha"](raw) == RUNNER_SHA, "delivered owner runner source differs")
    module = types.ModuleType("_mw_original_owner_runner")
    module.__file__ = str(path)
    sys.modules[module.__name__] = module
    exec(compile(raw, str(path), "exec"), module.__dict__)
    return module


def prepared(pre, files, expected, artifacts):
    # Use the original untouched runtime to reconstruct exact base admission.
    from marketworld.scenarios.bound_operator_runtime import FrozenOperatorInputs, _prepare
    op = FrozenOperatorInputs(
        core_bytes=files["private-core.json"], core_sha256=pre["core_sha256"],
        source_lock_bytes=files["source-lock.json"], source_lock_sha256=pre["source_lock_sha256"],
        source_artifacts=artifacts, expected_source_artifacts=expected,
        stimulus_bytes=files["stimulus.json"],
        manifest_bytes=files["fee-manifest.json"], manifest_sha256=pre["manifest_sha256"],
        edition_bytes=files["fee-edition.json"], edition_sha256=pre["edition_sha256"],
        transport_identity_bytes=files["transport-identity.json"],
        transport_commitment=pre["transport_commitment"],
        public_contract_core_bytes=files["public-contract-core.json"],
        public_contract_core_sha256=pre["base_public_contract_core_sha256"],
        admission_envelope_bytes=files["admission-envelope.json"],
        admission_commitment=pre["base_admission_commitment"],
        risk_execution_sha256=pre["risk_execution_sha256"],
    )
    return _prepare(op)


def policy_for(base):
    risk = base.genesis.risk
    refs = sorted((s.instrument_id, s.initial_price_ticks) for s in base.genesis.fee.config.instruments)
    need(all(type(price) is int and price > 0 for _, price in refs), "missing committed genesis prices")
    need(risk.formal_start_tick == 120 and risk.end == 840, "owner formal grid differs")
    return {
        "version": "standardized-static-book-liquidity-v1-research",
        "start_tick": 120, "end_tick": 840, "stride": 1,
        "reference_prices_ticks": refs,
        "notional_tiers_minor": TIERS,
        "maximum_quote_age_ticks": risk.maximum_quote_age_ticks,
    }


def freeze_record(a, runner, h, base):
    policy = policy_for(base)
    return {
        "version": FREEZE_VERSION,
        "primary_session": str(a.session),
        "primary_precommit_sha256": a.precommit_sha256,
        "primary_activation_sha256": a.activation_sha256,
        "primary_host_commit": runner.HOST_COMMIT,
        "primary_host_tree": runner.HOST_TREE,
        "evaluator_source_sha256": UTIL["evaluator_sha"](ADDON),
        "liquidity_policy": policy, "liquidity_policy_sha256": h.sha(h.canonical(policy)),
        "scope": "owner-local-predeclaration-not-blind-timing-proof",
        "score_eligible": False, "ranking_eligible": False,
    }


def freeze(a, runner, h):
    root, acl, sid, pre, files, expected, artifacts = runner.load(a, h)
    need(a.diagnostic_root != root, "separate diagnostic directory required")
    need(set(p.name for p in root.iterdir()) <= set(runner.FILE_KEYS) |
         {"private-precommit.json", "private-activation-seal.json", "safe-owner-acl.json"},
         "primary already attempted; prospective policy freeze refused")
    base = prepared(pre, files, expected, artifacts)
    record = freeze_record(a, runner, h, base)
    target, dsid = runner.make_root(h, acl, a.diagnostic_root)
    path = target / "private-liquidity-precommit.json"
    h.record(path, record)
    need(acl.inherited_file_acl_ok(acl.read_acl(path, dsid, file=True), dsid), "diagnostic precommit ACL differs")
    # Check again: an original run must not have started during policy freeze.
    need(not (root / "private-attempt.json").exists() and not (root / "operator").exists(),
         "primary attempt started during freeze; do not activate diagnostic")
    print(json.dumps({"diagnostic_root": str(target), "diagnostic_precommit_sha256": h.file_sha(path),
                      "liquidity_policy_sha256": record["liquidity_policy_sha256"],
                      "primary_market_started": False, "ranking_eligible": False}), flush=True)


def protected_read(h, acl, sid, path, expected=None, *, lf=False):
    acl.no_reparse(path)
    need(acl.inherited_file_acl_ok(acl.read_acl(path, sid, file=True), sid), "retained evidence ACL differs")
    return h.read(path, expected or h.file_sha(path), lf=lf)


def original_db_acl_profile(a, acl, sid):
    # CPython 3.12.10 mkdir(0700) protects SYSTEM, Administrators and
    # Owner Rights (S-1-3-4); original V14 stages in this directory and
    # publishes via hard link. Accept no arbitrary other principals.
    owner_ok = a["owner"] in {sid, "S-1-5-18", "S-1-5-32-544"}
    if owner_ok and acl.inherited_file_acl_ok(a, sid):
        return "direct-inherited-owner-system-v1"
    rules = a["rules"]
    if (
        owner_ok and a["protected"] is True and len(rules) == 3
        and {r["sid"] for r in rules} == LEGACY_DACL_SIDS
        and all(r["access"] == "Allow" and r["inherited"] is False
                and r["rights"] == 2032127 and r["inheritance"] == 0
                and r["propagation"] == 0 for r in rules)
    ):
        return "exact-python0700-owner-rights-system-administrators-v1"
    raise ValueError("original DB ACL differs from strict known publication profiles")


def authorize_original_db(h, acl, sid, root, iv, independent):
    operator = root / "operator"
    source = operator / "full.sqlite3"
    acl.no_reparse(root); acl.no_reparse(operator); acl.no_reparse(source)
    need(acl.directory_acl_ok(acl.read_acl(root, sid), sid)
         and acl.directory_acl_ok(acl.read_acl(operator, sid), sid),
         "original owner/operator protection differs")
    UTIL["regular"](source)
    stat = source.stat()
    nlink = getattr(stat, "st_nlink", None)
    need(nlink is None or nlink == 1, "original DB unexpected hardlink count")
    item = iv["files"]["full.sqlite3"]
    need(type(item["bytes"]) is int and 0 < item["bytes"] <= h.GIB
         and stat.st_size == item["bytes"]
         and item["sha256"] == independent["sealed_database_sha256"] == h.file_sha(source)
         and not any(source.with_name(source.name + suffix).exists()
                     for suffix in ("-wal", "-shm", "-journal", ".writer-lock")),
         "original sealed DB size/hash/sidecar identity differs")
    profile = original_db_acl_profile(acl.read_acl(source, sid, file=True), acl, sid)
    return source, item, profile


def remove_owned_copy(acl, copy_path):
    # Destination and sidecars were verified absent before exclusive creation;
    # no symlink/junction is ever followed or removed through its target.
    for p in (copy_path, *(copy_path.with_name(copy_path.name+s)
                           for s in ("-wal", "-shm", "-journal", ".writer-lock"))):
        acl.no_reparse(p)
        if p.exists():
            need(p.is_file(), "unexpected non-file evaluation copy artifact")
            p.unlink()


def copy_verified_db(h, acl, sid, dsid, root, diagnostic_root, iv, independent):
    # Trusted completed original root/primary result/inventory already checked.
    # Recheck source publication and use a new strict-inherited regular file.
    from marketworld.control.resources import sample_process
    source, item, profile = authorize_original_db(h, acl, sid, root, iv, independent)
    target = diagnostic_root / COPY_NAME
    acl.no_reparse(diagnostic_root); acl.no_reparse(target)
    need(diagnostic_root != root and diagnostic_root.parent == root.parent
         and acl.directory_acl_ok(acl.read_acl(diagnostic_root, dsid), dsid)
         and not target.exists()
         and not any(target.with_name(target.name+s).exists()
                     for s in ("-wal", "-shm", "-journal", ".writer-lock")),
         "fresh protected sibling evaluation destination required")
    retained_bytes = 0
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            path = Path(directory)/name
            acl.no_reparse(path)
            if path.is_file():
                retained_bytes += path.stat().st_size
    need(retained_bytes + item["bytes"] + COPY_DISK_RESERVE <= h.GIB
         and shutil.disk_usage(diagnostic_root).free >= item["bytes"] + COPY_DISK_RESERVE,
         "evaluation copy transient storage reserve unavailable")
    before = time.perf_counter()
    total = samples = peak_rss = 0
    def sample():
        nonlocal samples, peak_rss
        measured = sample_process(os.getpid())
        if measured is not None:
            samples += 1
            peak_rss = max(peak_rss, measured.rss_bytes)
            need(measured.rss_bytes <= h.GIB, "evaluation copy process RSS cap exceeded")
    created = False
    try:
        sample()
        with source.open("rb") as src, target.open("xb") as dst:
            created = True
            while True:
                block = src.read(COPY_BUFFER)
                if not block:
                    break
                total += len(block)
                need(total <= item["bytes"], "original DB grew during snapshot copy")
                dst.write(block)
                sample()
            dst.flush(); os.fsync(dst.fileno())
        acl.no_reparse(target)
        UTIL["regular"](target)
        ta = acl.read_acl(target, dsid, file=True)
        need(acl.inherited_file_acl_ok(ta, dsid)
             and ta["owner"] in {dsid, "S-1-5-18", "S-1-5-32-544"}
             and not os.path.samefile(source, target)
             and getattr(target.stat(), "st_nlink", 1) == 1
             and total == target.stat().st_size == item["bytes"]
             and h.file_sha(target) == h.file_sha(source) == item["sha256"],
             "exclusive inherited evaluation copy/hash differs")
        sample()
        need(samples > 0, "evaluation copy RSS sampling unavailable")
        return target, {
            "source_acl_profile": profile, "copy_bytes": total,
            "copy_sha256": item["sha256"], "copy_buffer_limit_bytes": COPY_BUFFER,
            "transient_copy_disk_bytes": total, "disk_reserve_bytes": COPY_DISK_RESERVE,
            "original_retained_workspace_bytes": retained_bytes,
            "copy_sampled_process_rss_bytes": peak_rss, "copy_rss_samples": samples,
            "copy_elapsed_seconds": time.perf_counter()-before,
            "copy_distinct_identity": True, "strict_inherited_target_acl": True,
        }
    except BaseException:
        if created:
            remove_owned_copy(acl, target)
        raise


def verify_completed(a, runner, h, root, acl, sid, pre):
    need(runner.gate_decision(a, h, root, acl, sid) == "complete", "original completion gate missing")
    status = protected_read(h, acl, sid, root / "safe-local-product-status.json")
    need(status["version"] == runner.STATUS_VERSION
         and status["status"] == "owner-session-independently-replayed-unranked"
         and status["precommit_sha256"] == a.precommit_sha256
         and status["activation_sha256"] == a.activation_sha256
         and status["actual_terminal_ack"] is True
         and status["independent_actual_settlement_verified"] is True
         and status["credential_cleanup_verified"] is True
         and status["ranking_eligible"] is False and status["score_eligible"] is False,
         "original successful completion missing")
    result_path = root / "safe-independent-local-result.json"
    raw = h.check(result_path, status["independent_result_sha256"])
    result = protected_read(h, acl, sid, result_path, status["independent_result_sha256"], lf=True)
    inv_path = root / "private-local-external-inventory.json"
    iv = protected_read(h, acl, sid, inv_path, result["inventory_sha256"])
    need(iv["version"] == h.INVENTORY_VERSION and iv["precommit_sha256"] == a.precommit_sha256
         and iv["actual_host_exit_code"] == iv["actual_participant_exit_code"] == 0,
         "original retained inventory identity differs")
    independent = h.verify_safe_result(raw, pre, a.precommit_sha256, iv, h.file_sha(inv_path))
    operator = root / "operator"
    need(h.inventory(operator) == iv["files"], "original protected inventory differs")
    trace = root / "participant" / "private-sdk-trace.jsonl"
    binding = root / "private-callback-binding.json"
    for path, key in ((trace, "client_trace_sha256"), (binding, "callback_binding_sha256")):
        need(acl.inherited_file_acl_ok(acl.read_acl(path, sid, file=True), sid)
             and h.file_sha(path) == iv[key], "original protected participant binding differs")
    authorize_original_db(h, acl, sid, root, iv, independent)
    risk = protected_read(h, acl, sid, operator / "private-bound-risk-evidence.json",
                          iv["files"]["private-bound-risk-evidence.json"]["sha256"], lf=True)
    evidence = protected_read(h, acl, sid, operator / "private-full-local-participant-evidence.json",
                              iv["files"]["private-full-local-participant-evidence.json"]["sha256"], lf=True)
    head = evidence["actual_final_head"]
    ident = risk["fee_trace_identity"]
    need(evidence["admission_commitment"] == pre["admission_commitment"]
         and evidence["risk_execution_sha256"] == risk["risk_execution_sha256"] == pre["risk_execution_sha256"]
         and evidence["terminal_ack"] is True
         and evidence["terminal_receipt_sha256"] == independent["terminal_receipt_sha256"]
         and evidence["actual_db_sha256"] == independent["sealed_database_sha256"]
         and evidence["actual_db_sha256"] == iv["files"]["full.sqlite3"]["sha256"]
         and evidence["risk_rows_sha256"] == risk["rows_sha256"]
         and evidence["verified_bound_projection"]["quote_tape"]["terminal_state_fingerprint"] == risk["state_fingerprint"]
         and ident["verified_head_sequence"] == head["head_sequence"]
         and ident["verified_head_sha256"] == head["head_sha256"]
         and head["logical_tick"] == evidence["actual_final_tick"] == 841,
         "original sealed DB/risk/head identity differs")
    return status, independent, iv, risk, evidence


def diagnose(a, runner, h):
    root, acl, sid, pre, files, expected, artifacts = runner.load(a, h)
    dsid = runner.check_root(acl, a.diagnostic_root)
    need(a.diagnostic_root != root, "separate diagnostic directory required")
    freeze_path = a.diagnostic_root / "private-liquidity-precommit.json"
    frozen = protected_read(h, acl, dsid, freeze_path, a.diagnostic_precommit_sha256)
    base = prepared(pre, files, expected, artifacts)
    need(h.canonical(frozen) == h.canonical(freeze_record(a, runner, h, base)),
         "prospective diagnostic precommit differs")
    status, independent, iv, risk, evidence = verify_completed(a, runner, h, root, acl, sid, pre)
    from marketworld.scenarios.bound_operator_runtime import ENTRANT
    fee = base.genesis.fee
    descriptor = {
        "version": INPUT_VERSION, "primary_session": str(root),
        "primary_precommit_sha256": a.precommit_sha256,
        "primary_activation_sha256": a.activation_sha256,
        "original_independent_result_sha256": status["independent_result_sha256"],
        "original_inventory_sha256": independent["inventory_sha256"],
        "diagnostic_precommit_sha256": a.diagnostic_precommit_sha256,
        "evaluator_source_sha256": frozen["evaluator_source_sha256"],
        "manifest_sha256": pre["manifest_sha256"], "edition_sha256": pre["edition_sha256"],
        "economic_plan_sha256": fee.expected_economic_plan_sha256,
        "actual_source_sha256": fee.expected_actual_source_sha256,
        "entrant": ENTRANT, "risk_policy": risk["policy"],
        "risk_policy_sha256": evidence["risk_policy_sha256"],
        "risk_execution_sha256": pre["risk_execution_sha256"],
        "liquidity_policy": frozen["liquidity_policy"],
        "liquidity_policy_sha256": frozen["liquidity_policy_sha256"],
        "db_sha256": independent["sealed_database_sha256"],
        "verified_head_sequence": risk["fee_trace_identity"]["verified_head_sequence"],
        "verified_head_sha256": risk["fee_trace_identity"]["verified_head_sha256"],
        "state_fingerprint": risk["state_fingerprint"], "risk_rows_sha256": risk["rows_sha256"],
        "ranking_eligible": False, "score_eligible": False,
    }
    # Exclusive one-shot diagnostic evidence; never contaminate original primary.
    inp = a.diagnostic_root / "private-liquidity-evaluator-input.json"
    tmp = a.diagnostic_root / "private-liquidity-pending.json"
    final = a.diagnostic_root / "safe-liquidity-diagnostic.json"
    need(not tmp.exists() and not final.exists(), "retained diagnostic attempt already exists")
    need(not inp.exists(), "retained diagnostic descriptor already exists")
    snapshot, copy_report = copy_verified_db(h, acl, sid, dsid, root, a.diagnostic_root, iv, independent)
    try:
        descriptor.update(copy_db_name=COPY_NAME, copy_db_sha256=copy_report["copy_sha256"],
                          copy_db_bytes=copy_report["copy_bytes"])
        h.record(inp, descriptor)
        need(acl.inherited_file_acl_ok(acl.read_acl(inp, dsid, file=True), dsid), "diagnostic input ACL differs")
        # This child is intentionally a DIFFERENT evaluator module tree and identity,
        # but shares the delivered CPython/runtime dependencies; no host invocation.
        bootstrap = ("import runpy,sys; src,script,*args=sys.argv[1:]; "
                     "sys.path.insert(0,src); sys.argv=[script,*args]; "
                     "runpy.run_path(script,run_name='__main__')")
        result = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", "-c", bootstrap, str(ADDON / "src"),
             str(HERE / "evaluate_owner_liquidity.py"), str(inp), h.file_sha(inp), str(tmp)],
            cwd=a.diagnostic_root, env=h._clean_env(), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1800, check=False,
        )
        need(result.returncode == 0, "isolated evaluator failed")
        aggregate = protected_read(h, acl, dsid, tmp)
        need(aggregate["evaluator_source_sha256"] == frozen["evaluator_source_sha256"]
             and aggregate["original_independent_result_sha256"] == status["independent_result_sha256"]
             and aggregate["diagnostic_precommit_sha256"] == a.diagnostic_precommit_sha256
             and aggregate["policy_sha256"] == frozen["liquidity_policy_sha256"]
             and aggregate["original_db_sha256"] == independent["sealed_database_sha256"]
             and aggregate["evaluation_reads_copy_only"] is True
             and aggregate["evaluation_copy_sha256"] == h.file_sha(snapshot) == copy_report["copy_sha256"]
             and not any(snapshot.with_name(snapshot.name+x).exists() for x in ("-wal","-shm","-journal",".writer-lock"))
             and h.file_sha(root/"operator/full.sqlite3") == copy_report["copy_sha256"]
             and aggregate["original_verified_head_sha256"] == descriptor["verified_head_sha256"]
             and aggregate["symbol_cells"] == 721 * len(fee.config.instruments)
             and aggregate["ranking_eligible"] is False and aggregate["score_eligible"] is False
             and aggregate["original_db_unchanged"] is True
             and h.inventory(root / "operator") == iv["files"]
             and h.file_sha(root / "safe-independent-local-result.json") == status["independent_result_sha256"]
             and h.file_sha(root / "private-precommit.json") == a.precommit_sha256
             and h.file_sha(root / "private-activation-seal.json") == a.activation_sha256
             and h.file_sha(root / "private-local-external-inventory.json") == independent["inventory_sha256"]
             and h.file_sha(root / "participant" / "private-sdk-trace.jsonl") == iv["client_trace_sha256"]
             and h.file_sha(root / "private-callback-binding.json") == iv["callback_binding_sha256"]
             and all(h.file_sha(root / name) == pre[key] for name, key in runner.FILE_KEYS.items()),
             "isolated evaluator evidence or original retained input differs")
    finally:
        remove_owned_copy(acl, snapshot)
    need(not snapshot.exists() and h.file_sha(root/"operator/full.sqlite3")==copy_report["copy_sha256"],
         "evaluation copy cleanup or original sealed DB differs")
    aggregate = {**aggregate, "copy_resource_report": copy_report,
                 "evaluation_copy_cleanup_verified": True,
                 "original_source_db_unchanged": True,
                 "child_aggregate_sha256": h.file_sha(tmp)}
    staged = final.with_name(final.name+".tmp")
    h.record(staged, aggregate)
    need(acl.inherited_file_acl_ok(acl.read_acl(staged, dsid, file=True), dsid),
         "final aggregate ACL differs")
    tmp.unlink()
    # Windows rename without replacement, as primary owner runner gate uses.
    os.rename(staged, final)
    print(json.dumps({"diagnostic_result": str(final), "result_sha256": h.file_sha(final),
                      "ranking_eligible": False, "original_session_unchanged": True}), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="operation", required=True)
    for mode in ("freeze-liquidity", "diagnose-liquidity"):
        x = sub.add_parser(mode)
        x.add_argument("--product-runner", type=Path, required=True)
        x.add_argument("--session", type=Path, required=True)
        x.add_argument("--precommit-sha256", required=True)
        x.add_argument("--activation-sha256", required=True)
        x.add_argument("--diagnostic-root", type=Path, required=True)
        if mode == "diagnose-liquidity":
            x.add_argument("--diagnostic-precommit-sha256", required=True)
    a = p.parse_args()
    try:
        runner = original_runner(a.product_runner.absolute())
        h = runner.launch_helpers()
        {"freeze-liquidity": freeze, "diagnose-liquidity": diagnose}[a.operation](a, runner, h)
        return 0
    except Exception as exc:
        print("owner-local diagnostic failed:", type(exc).__name__, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

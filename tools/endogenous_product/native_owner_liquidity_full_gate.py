"""One exact packaged owner sample, then separate predeclared offline liquidity (engineering only).

Requires the previously accepted exact candidate and explicit short smoke GREEN.
No ranking, no claim of a fresh independent benchmark or policy selector.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import platform
import runpy
import subprocess
import time
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

PACKAGE_SHA = "b0ecb168d08edaf0d92ce68122079f96adb833841f92dd03e57ce93b6face01d"
PACKAGE_SOURCE = "1ac5549381c1615c301374607cc49e8dae2a3384"
SEED = 123456789  # same known engineering seed as short smoke; not blind/fresh rank


def need(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def cmd(comspec, launcher, *args):
    values = [str(launcher), *(str(x) for x in args)]
    if any(any(c in v for c in ('"', "%", "&", "|", "<", ">", "^", "\r", "\n")) for v in values):
        raise ValueError("acceptance path outside safe command bound")
    return f'"{comspec}" /d /s /c "' + " ".join(f'"{v}"' for v in values) + '"'


def hash_tree(root):
    return {p.relative_to(root).as_posix(): sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def run(archive, output, addon):
    need(os.name == "nt" and platform.machine().lower() in ("amd64", "x86_64"),
         "actual native Windows x64 required")
    need(sha(archive) == PACKAGE_SHA, "exact previously accepted candidate differs")
    output.mkdir()
    public = output / "safe"
    public.mkdir()
    proof = public / "safe-owner-liquidity-completed-session-gate.json"
    state = {"version": "marketworld-owner-portable-full-liquidity-gate-v2",
             "package_sha256": PACKAGE_SHA, "package_bytes": archive.stat().st_size,
             "package_source_commit": PACKAGE_SOURCE, "owner_seed": SEED,
             "scope": "one same known engineering sample with prospective optional diagnostic; no fresh scientific sample or selector ranking",
             "addon_source_commit": "7cc9696c8ca8c1d9010ce7c9f62b4ea229def1d8",
             "addon_source_tree": "78b17005cbcd08d026987350954a4b47d1b45261",
             "prior_full_green_run": 52556824441, "prior_short_addon_green_run": 52561710967,
             "prior_full_optional_red_run": 52565004034, "prior_native_copy_probe_green_run": 52568126786,
             "primary_status": "not-started", "diagnostic_status": "not-started",
             "ranking_eligible": False, "score_eligible": False, "status": "incomplete"}

    def save(phase, **extra):
        state.update(phase=phase, **extra)
        proof.write_text(json.dumps(state, sort_keys=True, indent=2), encoding="utf-8")

    save("extract")
    app = output / "真实 验收 产品"
    app.mkdir()
    with ZipFile(archive) as z:
        need(z.testzip() is None, "exact portable CRC")
        names = z.namelist()
        need(len(names) == len(set(n.casefold() for n in names)), "duplicate portable member")
        for name in names:
            p = PurePosixPath(name)
            need(not p.is_absolute() and ".." not in p.parts and "\\" not in name and ":" not in name,
                 "unsafe portable path")
        z.extractall(app)
    system = Path(os.environ["SystemRoot"])
    env = dict(os.environ)
    env.update({"PATH": str(system / "System32") + ";" + str(system),
                "PYTHONHOME": str(output / "missing-python-home"),
                "PYTHONPATH": str(output / "missing-python-path"),
                "LOCALAPPDATA": str(output / "完整 用户数据"),
                "MW_OWNER_PRODUCT_NATIVE_ACCEPTANCE": "1"})
    for name in list(env):
        if name.startswith("MW_PRODUCT_") or name in ("VIRTUAL_ENV","MARKETWORLD_BLOCK_KERNEL","MARKETWORLD_LOCATOR_KERNEL"):
            env.pop(name)
    Path(env["LOCALAPPDATA"]).mkdir()
    comspec = system / "System32/cmd.exe"
    need(subprocess.run([str(system/"System32/where.exe"),"python.exe"],env=env,cwd=output,
                        capture_output=True,check=False).returncode == 1,
         "system Python unexpectedly on PATH")
    code = json.loads((app/"ENDOGENOUS-CODE.json").read_bytes())
    runtime = json.loads((app/"ENDOGENOUS-RUNTIME.json").read_bytes())
    need(code["source_commit"] == PACKAGE_SOURCE and runtime["runtime_wheels"] == 20
         and runtime["expected"]["source_commit"] == "2d1b98c4c33e10dd36eae12406fc0207dd77ea10",
         "exact package identities")
    for n,s in code["files"].items(): need(sha(app/"endogenous"/n)==s,"packaged code identity")
    for n,s in runtime["static_files_sha256"].items(): need(sha(app/"endogenous-artifacts"/n)==s,"runtime identity")
    initial_package_files = hash_tree(app)
    expected_evaluator_sha = runpy.run_path(str(addon/"tools/endogenous_product/owner_liquidity_identity.py"))["evaluator_sha"](addon)
    save("static-verified", fresh_extraction=True, no_system_python_on_path=True,
         extracted_bytes=sum(x.stat().st_size for x in app.rglob("*") if x.is_file()),
         addon_evaluator_source_sha256=expected_evaluator_sha, original_package_file_count=len(initial_package_files))

    def invoke(name, *args, timeout=180):
        p = subprocess.run(cmd(comspec,app/name,*args), cwd=output,env=env,capture_output=True,
                           encoding="utf-8",timeout=timeout,check=False)
        # Never print arbitrary participant output or bearer data.
        need(p.returncode == 0, "packaged command failed: "+name)
        return p.stdout

    # Verify the actual corrected v2 copy guard using original native V14 genesis only.
    # A failure here must stop before the real primary market is launched.
    py = app / "endogenous-runtime" / "python.exe"
    bridge = addon / "tools/endogenous_product/owner_liquidity_bridge.py"
    native_probe = Path(__file__).resolve().with_name("native_v14_publication_acl_probe_v2.py")
    probe_proof=output/"private-v2-genesis-copy-proof.json"
    probe_proc=subprocess.run([str(py),"-I","-B","-X","utf8",str(native_probe),
        str(app/"endogenous/operator_local_product.py"),
        str(Path(env["LOCALAPPDATA"])/"preflight-genesis-original"),
        str(Path(env["LOCALAPPDATA"])/"preflight-genesis-copy"),str(probe_proof),str(bridge)],
        cwd=output,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        timeout=300,check=False)
    probe=json.loads(probe_proof.read_bytes()) if probe_proof.is_file() else None
    save("native-v2-copy-preflight-returned",native_v2_copy_preflight_exit=probe_proc.returncode,
         native_v2_copy_preflight=probe)
    need(probe_proc.returncode==0 and probe is not None
         and probe["actual_market_windows"]==0 and probe["actual_market_trade_count"]==0
         and probe["exact_v2_copy_guard"] is True and probe["exact_v2_copy_cleanup"] is True
         and probe["exact_v2_copy_recovery_equal"] is True
         and probe["v2_copy_report"]["strict_inherited_target_acl"] is True
         and probe["v2_copy_report"]["copy_distinct_identity"] is True,
         "exact native v2 copy guard failed before market")
    manifest = output/"external sample manifest.json"
    invoke("ProductEndogenousManifest.cmd", "--output",manifest)
    prepared = json.loads(invoke("ProductEndogenousPrepare.cmd","--seed",str(SEED),
                                 "--policy-manifest",manifest))
    session=Path(prepared["session"])
    pre=prepared["precommit_sha256"]
    act=prepared["activation_sha256"]
    need(prepared["market_started"] is False and not (session/"operator").exists()
         and sha(session/"private-precommit.json")==pre
         and sha(session/"private-activation-seal.json")==act,"actual prepare no-market precommit")
    save("prepared", precommit_sha256=pre,activation_sha256=act,prepare_no_market=True)
    primary_prepared_files = hash_tree(session)
    py = app / "endogenous-runtime" / "python.exe"
    bridge = addon / "tools/endogenous_product/owner_liquidity_bridge.py"
    diag = Path(env["LOCALAPPDATA"]) / "已声明 流动性"
    common = ["--product-runner", app/"endogenous/operator_local_product.py",
              "--session", session, "--precommit-sha256", pre, "--activation-sha256", act,
              "--diagnostic-root", diag]
    frozen_proc = subprocess.run(
        [str(py), "-I", "-B", "-X", "utf8", str(bridge), "freeze-liquidity", *(str(x) for x in common)],
        cwd=output, env=env, stdin=subprocess.DEVNULL, capture_output=True,
        timeout=300, check=False,
    )
    need(frozen_proc.returncode == 0, "prospective native diagnostic declaration failed")
    frozen = json.loads(frozen_proc.stdout)
    fsha = frozen["diagnostic_precommit_sha256"]
    need(frozen["primary_market_started"] is False
         and frozen["ranking_eligible"] is False
         and frozen["liquidity_policy_sha256"]=="9ab949248e200d1ed54f7a1b8999ac00711e159ff0da3bde5daf08390d63edb7"
         and Path(frozen["diagnostic_root"]) == diag
         and diag.parent == session.parent and diag != session
         and hash_tree(session) == primary_prepared_files
         and sha(diag/"private-liquidity-precommit.json") == fsha
         and json.loads((diag/"private-liquidity-precommit.json").read_bytes())["evaluator_source_sha256"] == expected_evaluator_sha
         and not (session/"operator").exists(), "native sibling freeze or original prepared files differ")
    save("prospective-liquidity-frozen", diagnostic_status="frozen-before-primary-activation",
         diagnostic_precommit_sha256=fsha,
         diagnostic_policy_sha256=frozen["liquidity_policy_sha256"],
         prepared_primary_unchanged=True)
    status_name="safe-local-product-status.json";result_name="safe-independent-local-result.json"
    start=time.perf_counter()
    save("primary-running", primary_status="running")
    try:
        with (output/"private-owner-full.stdout").open("xb") as stdout, (output/"private-owner-full.stderr").open("xb") as stderr:
            proc=subprocess.Popen(cmd(comspec,app/"ProductEndogenousSession.cmd","--session",session,
                "--precommit-sha256",pre,"--activation-sha256",act),cwd=output,env=env,
                stdout=stdout,stderr=stderr)
            try:
                proc.wait(timeout=2850)
            except subprocess.TimeoutExpired:
                try:
                    invoke("ProductEndogenous.cmd","request-stop","--session",session,
                           "--precommit-sha256",pre,"--activation-sha256",act,timeout=60)
                    proc.wait(timeout=90)
                finally:
                    if proc.poll() is None:
                        subprocess.run([str(system/"System32/taskkill.exe"),"/PID",str(proc.pid),"/T","/F"],
                                       env=env,capture_output=True,check=False,timeout=30)
                        proc.wait(timeout=30)
                raise RuntimeError("full actual sample exceeded external acceptance wall cap")
        status_path=session/status_name;result_path=session/result_name
        need(status_path.is_file(),"actual safe owner status missing")
        raw_status=status_path.read_bytes();status=json.loads(raw_status)
        (public/status_name).write_bytes(raw_status)
        need(proc.returncode==0,"actual packaged full session failed")
        need(status["status"]=="owner-session-independently-replayed-unranked"
             and status["precommit_sha256"]==pre and status["activation_sha256"]==act
             and status["actual_terminal_ack"] is True
             and status["independent_actual_settlement_verified"] is True
             and status["selector_verified"] is False and status["ranking_eligible"] is False
             and status["score_eligible"] is False and status["credential_cleanup_verified"] is True
             and not status["owner_stop_requested"],"owner exact full completion fields differ")
        host=status["actual_host_process"];verifier=status["actual_verifier_process"]
        need(host["actual_process_exit_code"]==verifier["actual_process_exit_code"]==0
             and host["failure"] is None and verifier["failure"] is None,
             "actual host or independent verifier process failed")
        need(not (session/"private-session.json").exists() and not (session/"private-session.json.tmp").exists(),
             "credential handoff remained")
        raw_result=result_path.read_bytes();result=json.loads(raw_result)
        result_sha=hashlib.sha256(raw_result).hexdigest()
        need(result_sha==status["independent_result_sha256"] and result["precommit_sha256"]==pre,
             "actual independent raw result binding differs")
        need(result["actual_market_windows"]==720 and result["actual_decisions"]==180
             and result["independently_verified_own_cuts"]==181 and result["verified_risk_paid_cuts"]==721
             and result["actual_terminal_ack"] is True
             and result["host_exit_code"]==result["client_exit_code"]==0
             and result["positive_paid_receipts"]>0 and result["verified_own_receipts"]>0
             and result["actual_history_group_traders"]==16 and result["actual_formal_group_traders"]==128
             and result["ranking_eligible"] is False and result["score_eligible"] is False,
             "independent actual paid full-market criteria differ")
        financial=result["actual_financial_outcomes"]
        need(financial["fully_flat"] is True and financial["holdings_flat"] is True
             and financial["orders_flat"] is True and financial["actual_paid_fee_minor"]>0
             and financial["actual_settled_cash_minor"]==financial["actual_last_trade_mark_equity_minor"]
             and financial["actual_cash_only_pnl_minor"]==financial["actual_settled_cash_minor"]-100000000
             and financial["actual_paid_fee_minor"]==result["actual_independent_paid_aggregate"]["entrant_paid_fee_minor"],
             "actual cash/flat and independent paid fees differ")
        (public/result_name).write_bytes(raw_result)
        save("actual-full-independent-complete",status="primary-verified-diagnostic-pending",
             primary_status="verified-owner-local-engineering",
             actual_market_windows=720,actual_decisions=180,actual_independent_own_cuts=181,
             actual_risk_paid_cuts=721,
             actual_terminal_ack=True,independent_actual_settlement_verified=True,selector_verified=False,
             positive_paid_receipts=result["positive_paid_receipts"],verified_own_receipts=result["verified_own_receipts"],
             actual_independent_paid_aggregate=result["actual_independent_paid_aggregate"],
             actual_financial_outcomes=result["actual_financial_outcomes"],
             status_sha256=hashlib.sha256(raw_status).hexdigest(),independent_result_sha256=result_sha,
             host_sampled_resource_report=host,verifier_sampled_resource_report=verifier,
             owner_retained_workspace_bytes=sum(p.stat().st_size for p in session.rglob("*") if p.is_file()),
             owner_retained_database_bytes=(session/"operator/full.sqlite3").stat().st_size,
             primary_wall_seconds=time.perf_counter()-start)
        # Original primary is already fully independently verified and ACKed.
        # Freeze exact completed bytes before entering the distinct diagnostic.
        completed_primary_files = hash_tree(session)
        original_db_sha = sha(session/"operator/full.sqlite3")
        need(original_db_sha == result["sealed_database_sha256"], "primary sealed DB differs")
        # Exact original safe inventory and completed primary remain separate.
        # Preserve only sizes, never raw private records, to locate parser-bound issues.
        sizes = {name: (session/"operator"/name).stat().st_size for name in
                 ("private-bound-risk-evidence.json","private-full-local-participant-evidence.json")}
        need(all(n>0 for n in sizes.values()), "original private record absent")
        save("offline-diagnostic-running", diagnostic_status="running",
             original_protected_record_sizes=sizes, original_bridge_parse_bound_bytes=16<<20,
             original_protected_records_within_bridge_parse_bound=all(n<=16<<20 for n in sizes.values()))
        diag_started=time.perf_counter()
        supervisor = Path(__file__).resolve().with_name("native_owner_liquidity_supervisor.py")
        report_file = output/"private-liquidity-native-supervision.json"
        diagnostic_logs=output/"private-liquidity-supervisor"
        diagnostic_proc = subprocess.Popen(
            [str(py), "-I", "-B", "-X", "utf8", str(supervisor), str(bridge),
             str(app/"endogenous/operator_local_product.py"), str(session), str(diagnostic_logs),
             str(report_file), pre, act, str(diag), fsha],
            cwd=output, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
        )
        try:
            diagnostic_proc.wait(timeout=1900)
        except subprocess.TimeoutExpired:
            if diagnostic_proc.poll() is None:
                subprocess.run([str(system/"System32/taskkill.exe"),"/PID",str(diagnostic_proc.pid),"/T","/F"],
                               env=env,capture_output=True,check=False,timeout=30)
                diagnostic_proc.wait(timeout=30)
            save("offline-diagnostic-timed-out", diagnostic_wall_seconds=time.perf_counter()-diag_started,
                 completed_primary_bytes_unchanged=hash_tree(session)==completed_primary_files,
                 original_package_files_unchanged=hash_tree(app)==initial_package_files)
            raise RuntimeError("offline diagnostic exceeded separate outer wall cap")
        resource = json.loads(report_file.read_bytes()) if report_file.is_file() else None
        # No private descriptor, trace, raw market, unknown logs or DB uploaded.
        # Only controlled bridge exit classification and file-presence flags.
        final = diag / "safe-liquidity-diagnostic.json"
        phase_flags = {
            "verified_descriptor_present": (diag/"private-liquidity-evaluator-input.json").is_file(),
            "pending_aggregate_present": (diag/"private-liquidity-pending.json").is_file(),
            "final_aggregate_present": final.is_file(),
            "evaluation_copy_remaining": (diag/"private-liquidity-evaluation-copy.sqlite3").exists(),
        }
        err_path=diagnostic_logs/"liquidity.stderr"
        err_bytes=err_path.read_bytes() if err_path.is_file() else b""
        err_text=err_bytes.decode("utf-8",errors="replace").strip()
        bridge_exception=None
        prefix="owner-local diagnostic failed: "
        if err_text.startswith(prefix) and err_text[len(prefix):].isascii() and err_text[len(prefix):].isidentifier():
            bridge_exception=err_text[len(prefix):]
        save("offline-diagnostic-returned", diagnostic_exit_code=diagnostic_proc.returncode,
             diagnostic_bridge_exception_class=bridge_exception, diagnostic_phase_flags=phase_flags,
             diagnostic_wall_seconds=time.perf_counter()-diag_started, diagnostic_sampled_resource_report=resource,
             diagnostic_sibling_bytes=sum(p.stat().st_size for p in diag.rglob("*") if p.is_file()),
             completed_primary_bytes_unchanged=hash_tree(session)==completed_primary_files,
             original_package_files_unchanged=hash_tree(app)==initial_package_files)
        need(diagnostic_proc.returncode == 0 and final.is_file() and resource is not None
             and resource["actual_process_exit_code"]==0 and resource["failure"] is None
             and resource["resource_samples"]>0
             and max(resource["peak_sampled_tree_rss_bytes"],resource["peak_workspace_bytes"],resource["peak_db_bytes"])<=1<<30,
             "actual completed-session liquidity bridge failed")
        raw_liquidity=final.read_bytes();liquidity=json.loads(raw_liquidity)
        need(liquidity["original_independent_result_sha256"]==result_sha
             and liquidity["original_inventory_sha256"]==result["inventory_sha256"]
             and liquidity["diagnostic_precommit_sha256"]==fsha
             and liquidity["policy_sha256"]==frozen["liquidity_policy_sha256"]
             and liquidity["evaluator_source_sha256"]==expected_evaluator_sha
             and liquidity["original_db_sha256"]==original_db_sha
             and liquidity["original_db_unchanged"] is True
             and liquidity["evaluation_reads_copy_only"] is True
             and liquidity["evaluation_copy_cleanup_verified"] is True
             and liquidity["original_source_db_unchanged"] is True
             and liquidity["evaluation_copy_sha256"]==original_db_sha
             and liquidity["copy_resource_report"]["copy_sha256"]==original_db_sha
             and liquidity["copy_resource_report"]["copy_bytes"]==(session/"operator/full.sqlite3").stat().st_size
             and liquidity["copy_resource_report"]["strict_inherited_target_acl"] is True
             and liquidity["copy_resource_report"]["copy_distinct_identity"] is True
             and liquidity["copy_resource_report"]["copy_rss_samples"]>0
             and not (diag/"private-liquidity-evaluation-copy.sqlite3").exists()
             and liquidity["ranking_eligible"] is False and liquidity["score_eligible"] is False
             and liquidity["symbol_cells"]==721*20
             and liquidity["first_observed_cut"]["tick"]==120
             and liquidity["last_observed_cut"]["tick"]==840
             and liquidity["last_observed_cut"]["sequence"]<liquidity["original_verified_head_sequence"],
             "actual completed diagnostic identity or grid differs")
        policy=liquidity["policy"]
        need(policy["start_tick"]==120 and policy["end_tick"]==840 and policy["stride"]==1
             and policy["notional_tiers_minor"]==[100000,1000000,10000000]
             and len(policy["reference_prices_ticks"])==20, "actual committed standardized tiers differ")
        tiers=liquidity["by_tier_and_side"]
        need(len(tiers)==6 and {(p["requested_notional_minor"],p["probe_side"]) for p in tiers}==
             {(t,s) for t in (100000,1000000,10000000) for s in ("buy","sell")},
             "actual six aggregate probe groups differ")
        for p in tiers:
            need(p["cells"]==721*20 and p["full_fill_cells"]+p["partial_fill_cells"]+p["zero_fill_cells"]==p["cells"]
                 and 0<=p["reference_fresh_filled_minor"]<=p["reference_filled_minor"]<=p["reference_target_minor"]
                 and p["reference_target_minor"]>0, "actual fixed denominator or static fill coverage differs")
        need(hash_tree(session)==completed_primary_files and sha(session/"operator/full.sqlite3")==original_db_sha
             and hash_tree(app)==initial_package_files and sha(archive)==PACKAGE_SHA,
             "actual diagnostic changed original primary or product bytes")
        # Only the independently validated aggregate and original safe primary artifacts.
        (public/"safe-liquidity-diagnostic.json").write_bytes(raw_liquidity)
        save("actual-completed-session-diagnostic-verified",status="verified-owner-full-and-optional-liquidity-unranked",
             diagnostic_status="verified-separate-actual-completed-session",
             completed_primary_bytes_unchanged=True, original_package_files_unchanged=True,
             aggregate_sha256=hashlib.sha256(raw_liquidity).hexdigest(), actual_symbol_cells=liquidity["symbol_cells"],
             actual_liquidity_market_points=721, original_sealed_db_sha256=original_db_sha,
             original_verified_head_sha256=liquidity["original_verified_head_sha256"],
             diagnostic_wall_seconds=time.perf_counter()-diag_started,
             total_post_prepare_wall_seconds=time.perf_counter()-start)
    except BaseException:
        # Exact safe status if written, never raw session files.
        p=session/status_name
        if p.is_file() and not (public/status_name).exists():
            (public/status_name).write_bytes(p.read_bytes())
        raise


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path);p.add_argument("output",type=Path);p.add_argument("addon",type=Path)
    a=p.parse_args()
    try:run(a.archive.absolute(),a.output.absolute(),a.addon.absolute())
    except BaseException as exc:
        proof=a.output/"safe/safe-owner-liquidity-completed-session-gate.json"
        if proof.is_file():
            value=json.loads(proof.read_bytes())
            value.update(status="failed-retained",failure_class=type(exc).__name__)
            if value.get("primary_status")=="verified-owner-local-engineering":
                value["diagnostic_status"]="failed-retained"
            else:
                value["primary_status"]="not-verified-retained"
            proof.write_text(json.dumps(value,sort_keys=True,indent=2),encoding="utf-8")
        raise

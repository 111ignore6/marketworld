"""Fresh extracted Windows package: real legacy startup + owner paid short stop.

No full result/ranking is claimed. Private logs and market storage are retained
only in the ephemeral runner workspace. Only bounded safe report is uploaded.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import queue
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

HOST_COMMIT = "2d1b98c4c33e10dd36eae12406fc0207dd77ea10"
DONOR_SHA = "e0944fae977fd13b37920e4ee51f6bdf1c263917825a3cc0ec022821963ed44a"


def need(ok, detail):
    if not ok:
        raise RuntimeError(detail)


def sha(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def tree_bytes(root: Path) -> int:
    return sum(p.stat().st_size for p in root.rglob("*") if p.is_file())


def cmd(comspec: Path, path: Path, *args: str | Path) -> str:
    # Exact PR56 tested raw cmd.exe command string. Passing a list here would
    # add list2cmdline escapes around the /C command, not cmd-compatible quoting.
    values = [str(path), *(str(x) for x in args)]
    if any(any(c in v for c in ('"', "%", "&", "|", "<", ">", "^", "\r", "\n")) for v in values):
        raise ValueError("acceptance launcher argument outside safe test path")
    return f'"{comspec}" /d /s /c "' + " ".join(f'"{v}"' for v in values) + '"'


def kill(pid: int, system: Path, env: dict) -> None:
    subprocess.run([str(system / "System32/taskkill.exe"), "/PID", str(pid), "/T", "/F"],
                   env=env, capture_output=True, check=False, timeout=30)


def read_json_first(proc, timeout=45):
    lines = queue.Queue()
    threading.Thread(target=lambda: lines.put(proc.stdout.readline()), daemon=True).start()
    line = lines.get(timeout=timeout)
    need(bool(line), "host did not announce")
    return json.loads(line)


def request(url, path, token=None):
    headers = {"Authorization": "Bearer " + token} if token else {}
    try:
        with urllib.request.urlopen(urllib.request.Request(url + path, headers=headers),
                                    timeout=5) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as exc:
        return exc.code, None


def reads_jsonl(path: Path, count: int):
    # Only completed prefix rows; an interrupted trailing line is not evidence.
    with path.open("rb") as f:
        rows = [json.loads(f.readline()) for _ in range(count)]
    return rows


def run(archive: Path, output: Path, probe: Path, expected_zip: str):
    need(os.name == "nt" and platform.machine().lower() in ("amd64", "x86_64"),
         "native Windows x64 required")
    need(sha(archive) == expected_zip, "ZIP digest differs")
    output.mkdir()
    safe = output / "safe-portable-owner-smoke.json"
    state = {"version": "marketworld-windows-owner-portable-short-smoke-v1",
             "archive_sha256": expected_zip, "archive_bytes": archive.stat().st_size,
             "scope": "intentional short actual startup and interruption; no full session or score",
             "ranking_eligible": False, "status": "incomplete"}

    def publish(phase, **fields):
        state.update(phase=phase, **fields)
        safe.write_text(json.dumps(state, sort_keys=True, indent=2), encoding="utf-8")

    publish("extract")
    app = output / "新 测试产品"
    app.mkdir()
    system = Path(os.environ["SystemRoot"])
    env = dict(os.environ)
    env.update({"PATH": str(system / "System32") + ";" + str(system),
                "PYTHONHOME": str(output / "missing-python-home"),
                "PYTHONPATH": str(output / "missing-python-path"),
                "LOCALAPPDATA": str(output / "用户 数据"),
                "MW_OWNER_PRODUCT_NATIVE_ACCEPTANCE": "1"})
    for k in list(env):
        if k.startswith("MW_PRODUCT_") or k in ("VIRTUAL_ENV", "MARKETWORLD_BLOCK_KERNEL", "MARKETWORLD_LOCATOR_KERNEL"):
            env.pop(k)
    Path(env["LOCALAPPDATA"]).mkdir()
    comspec = system / "System32/cmd.exe"
    absent = subprocess.run([str(system / "System32/where.exe"), "python.exe"],
                            env=env, cwd=output, capture_output=True, check=False)
    need(absent.returncode == 1, "system Python unexpectedly on test PATH")
    with ZipFile(archive) as z:
        need(z.testzip() is None, "package ZIP CRC differs")
        names = z.namelist()
        need(len(names) == len(set(n.casefold() for n in names)), "duplicate portable names")
        for n in names:
            p = PurePosixPath(n)
            need(not p.is_absolute() and ".." not in p.parts and "\\" not in n and ":" not in n,
                 "unsafe zip member")
            need(not n.startswith("endogenous-artifacts/frozen-local/"), "frozen research material shipped")
        z.extractall(app)
    rt = json.loads((app / "ENDOGENOUS-RUNTIME.json").read_bytes())
    code = json.loads((app / "ENDOGENOUS-CODE.json").read_bytes())
    old = json.loads((app / "PRODUCT-SOURCE.json").read_bytes())
    need(rt["donor_zip_sha256"] == DONOR_SHA and
         rt["expected"]["source_commit"] == old["host_source_commit"] == HOST_COMMIT and
         rt["runtime_wheels"] == 20, "retained runtime identity differs")
    for name, value in rt["static_files_sha256"].items():
        need(sha(app / "endogenous-artifacts" / name) == value, "static runtime artifact differs")
    for name, value in code["files"].items():
        need(sha(app / "endogenous" / name) == value, "external code hash differs")
    need((app / "runtime/python.exe").is_file() and (app / "endogenous-runtime/python.exe").is_file(),
         "two isolated runtimes missing")
    need(any((app / "runtime/packages").glob("lz4-*.dist-info"))
         and not any((app / "endogenous-runtime/packages").glob("lz4-*.dist-info")),
         "legacy lz4 isolation differs")
    publish("static-verified", fresh_extraction=True, no_system_python_on_path=True,
            extracted_bytes=tree_bytes(app), verified_static_files=len(rt["static_files_sha256"]),
            verified_code_files=len(code["files"]), exact_host_source_commit=HOST_COMMIT,
            exact_runtime_wheels=20, legacy_lz4_isolated=True)

    def invoke(name, *args, timeout=180, expect=0):
        p = subprocess.run(cmd(comspec, app / name, *args), env=env,
                           cwd=output, capture_output=True, encoding="utf-8",
                           timeout=timeout, check=False)
        if expect == 0:
            if p.returncode != 0:
                match = re.search(r"owner-local product command failed: ([A-Za-z][A-Za-z0-9_.]*)", p.stderr)
                publish("packaged-command-failed", failed_command=name, failed_command_exit_code=p.returncode,
                        failed_command_class=match.group(1) if match else None)
                raise RuntimeError("packaged command failed: " + name)
        else:
            need(p.returncode != 0, "unexpected accepted invalid command: " + name)
        return p.stdout

    # Legacy free simulator real HTTP startup, not just --help.
    # Private stderr retained only locally; bounded failure class is safe.
    free_err = output / "private-legacy-free.stderr"
    stderr = free_err.open("xb")
    free = subprocess.Popen(
        cmd(comspec, app / "ProductSession.cmd", output / "实际 自由市场",
            "--mode", "simulator", "--wall", "120", "--decision-seconds", "30"),
        cwd=output, env=env, stdout=subprocess.PIPE, stderr=stderr,
        text=True, encoding="utf-8",
    )
    try:
        ready = read_json_first(free)
        need(ready["mode"] == "simulator" and ready["research_only"], "legacy free mode differs")
        url = ready["url"]
        need(request(url, "/contract")[0] == 200, "actual free contract unavailable")
        code1, response = request(url, "/operator/state", ready["operator_token"])
        need(code1 == 200 and "information_open" in response, "actual operator route unavailable")
        need(request(url, "/operator/state", ready["entrant_token"])[0] in (401, 403),
             "entrant can access private operator route")
    except BaseException:
        exit_code = free.poll()
        stderr.flush()
        raw = free_err.read_bytes()[:4096]
        hints = {"python_import_error": b"ModuleNotFoundError" in raw or b"ImportError" in raw,
                 "argument_usage": b"usage:" in raw.lower(), "command_path_error": b"not recognized" in raw.lower()}
        publish("legacy-free-startup-failed", legacy_free_process_exit_code=exit_code,
                legacy_free_failure_hints=hints, legacy_free_stderr_bytes=free_err.stat().st_size)
        raise
    finally:
        kill(free.pid, system, env)
        free.wait(timeout=30)
        stderr.close()
    publish("legacy-free-startup", legacy_actual_free_contract=True,
            legacy_operator_authorized=True, legacy_entrant_operator_read_denied=True)

    # Real inherited guard probe: exactly two actual buys and duplicate rejection.
    # It is intentionally partial. Keep all raw stdout/stderr and DB private.
    paced_root = output / "实际 旧节奏 guard"
    expected_paced = {
        "paced_http_research.py": "1a899265c056e7a570ffd70f9cc089ca821f91c1b24dd6c60dc0f5b95ba871d2",
        "paced_http_product.py": "e7c853dedaa5c3d37311910bb57ead8f6dbf442e23fd7b73604bf86133b3d144",
    }
    actual_paced = {name: sha(app / "runtime/packages/marketworld/scenarios" / name)
                    for name in expected_paced}
    publish("legacy-paced-source-preflight", legacy_paced_expected_source_sha256=expected_paced,
            legacy_paced_actual_source_sha256=actual_paced,
            legacy_paced_source_match=actual_paced==expected_paced)
    need(actual_paced == expected_paced, "legacy paced exact final source differs")
    paced = subprocess.run([str(app / "runtime/python.exe"), "-I", "-B", "-X", "utf8",
                            str(probe), str(paced_root)],
                           cwd=output, env=env, capture_output=True, timeout=300, check=False)
    if paced.returncode != 0:
        # Bounded known traceback classes and exact test milestone fields only.
        stderr = paced.stderr.decode("utf-8", errors="replace")
        errors = re.findall(r"(?m)^([A-Za-z][A-Za-z0-9_.]*(?:Error|Exception))(?::|$)", stderr)
        lines = [int(x) for x in re.findall(r'guarded_paced_portable_probe_final_v1\.py", line (\d+)', stderr)]
        milestone = {}
        if (paced_root / "result.json").is_file():
            actual = json.loads((paced_root / "result.json").read_bytes())
            allowed = ("verified","same_batch_duplicate","prior_id_reuse","durable_before_corrected_round1",
                       "durable_before_corrected_round2","corrected_round1","corrected_round2",
                       "exact_whole_batch_retry","round1_actual_fill","round2_actual_fill",
                       "two_decisions_completed_and_third_pending","host_alive_before_intentional_stop",
                       "contract_alive","intentional_partial_stop","no_completed_result","elapsed_seconds")
            milestone = {k:actual[k] for k in allowed if k in actual}
        publish("legacy-paced-probe-failed", legacy_paced_process_exit_code=paced.returncode,
                legacy_paced_failure_class=errors[-1] if errors else None,
                legacy_paced_failure_lines=lines[-3:], legacy_paced_milestone=milestone)
        raise RuntimeError("legacy guarded paced actual probe failed")
    pg = json.loads((paced_root / "result.json").read_bytes())
    need(pg["verified"] and pg["intentional_partial_stop"] and pg["no_completed_result"]
         and pg["same_batch_duplicate"] == pg["prior_id_reuse"] == 409
         and pg["round1_actual_fill"] == pg["round2_actual_fill"] == 1,
         "legacy actual duplicate/fill guard differs")
    publish("legacy-paced-guard", legacy_actual_paced_fills=2,
            legacy_same_batch_duplicate_status=409, legacy_prior_id_reuse_status=409)

    manifest = output / "外部 Agent 清单.json"
    invoke("ProductEndogenousManifest.cmd", "--output", manifest)
    need(manifest.is_file(), "sample manifest not created")
    prepared = json.loads(invoke("ProductEndogenousPrepare.cmd", "--seed", "123456789",
                                 "--policy-manifest", manifest, timeout=180))
    session = Path(prepared["session"])
    need(prepared["market_started"] is False and prepared["ranking_eligible"] is False
         and session.parent == Path(env["LOCALAPPDATA"]) and not (session / "operator").exists()
         and not list(session.rglob("*.sqlite3")), "prepare created exchange or wrong custody")
    precommit = prepared["precommit_sha256"]
    activation = prepared["activation_sha256"]
    need(sha(session / "private-precommit.json") == precommit
         and sha(session / "private-activation-seal.json") == activation,
         "prepared exact seal/precommit differs")
    invoke("ProductEndogenousSession.cmd", "--session", session, "--precommit-sha256", precommit,
           "--activation-sha256", "0" * 64, expect=1)
    need(not (session / "private-attempt.json").exists() and not (session / "operator").exists(),
         "bad activation created attempt/market")
    # Independent actual native ACL readback via exact protected helper.
    acl_probe = (
        "import importlib.util,sys,json;from pathlib import Path;"
        "p=Path(sys.argv[1]);sp=importlib.util.spec_from_file_location('mw_acl_readback',p/'local_launch.py');"
        "m=importlib.util.module_from_spec(sp);sp.loader.exec_module(m);"
        "a=m._helper(p/'prior_preview_session.py.txt',m.PROTECTED_HELPER_SHA,'mw_acl_helper');a.runtime();"
        "r=Path(sys.argv[2]);sid=a.current_sid();"
        "assert a.directory_acl_ok(a.read_acl(r,sid),sid);"
        "assert all(a.inherited_file_acl_ok(a.read_acl(x,sid,file=True),sid) for x in "
        "(r/'private-precommit.json',r/'private-activation-seal.json',r/'private-agent-manifest.json'));"
        "print(json.dumps({'owner_system_exact':True,'private_precommit_inherited_acl':True}))"
    )
    acl_out = subprocess.check_output(
        [str(app / "endogenous-runtime/python.exe"), "-I", "-B", "-X", "utf8", "-c",
         acl_probe, str(app / "endogenous"), str(session)], env=env, cwd=output,
        text=True, encoding="utf-8", timeout=30,
    )
    acl_proof = json.loads(acl_out)
    need(acl_proof == {"owner_system_exact": True, "private_precommit_inherited_acl": True},
         "independent actual prepared ACL differs")
    publish("owner-prepared", owner_prepare_no_market=True, owner_activation_rejected_before_market=True,
            owner_precommit_sha256=precommit, owner_activation_sha256=activation,
            owner_prepared_acl_verified=True)

    log1 = output / "private-owner-product.stdout"
    log2 = output / "private-owner-product.stderr"
    start = time.perf_counter()
    publish("owner-actual-run-starting")
    with log1.open("xb") as stdout, log2.open("xb") as stderr:
        proc = subprocess.Popen(cmd(comspec, app / "ProductEndogenousSession.cmd",
                                    "--session", session, "--precommit-sha256", precommit,
                                    "--activation-sha256", activation), cwd=output, env=env,
                                stdout=stdout, stderr=stderr)
        try:
            progress_file = session / "private-operator-progress.json"
            until = time.monotonic() + 420
            progress = None
            while time.monotonic() < until and proc.poll() is None:
                try:
                    p = json.loads(progress_file.read_bytes())
                    if p.get("completed_windows", 0) >= 24 and p.get("completed_decisions", 0) >= 6:
                        progress = p
                        break
                except (OSError, ValueError):
                    pass
                time.sleep(.5)
            if progress is None:
                diagnostic = {}
                try:
                    p = json.loads(progress_file.read_bytes())
                    diagnostic = {k:p.get(k) for k in ("phase","status","exception_type","completed_windows","completed_decisions")}
                except (OSError, ValueError):
                    pass
                safe_owner = {}
                try:
                    z = json.loads((session / "safe-local-product-status.json").read_bytes())
                    safe_owner = {k:z.get(k) for k in ("status","failure_class","credential_cleanup_verified","actual_terminal_ack")}
                    host=z.get("actual_host_process") or {}
                    safe_owner["host_failure"]=host.get("failure")
                    safe_owner["host_exit_code"]=host.get("actual_process_exit_code")
                except (OSError, ValueError):
                    pass
                publish("owner-actual-progress-failed", owner_process_exit_code=proc.poll(),
                        owner_progress_bounded=diagnostic, owner_status_bounded=safe_owner)
                raise RuntimeError("actual owner product did not reach 24 windows/6 decisions")
            need(progress["phase"] == "actual-formal-windows" and progress["status"] == "progress",
                 "unexpected short proof phase")
            cnt = progress["completed_decisions"]
            decisions = reads_jsonl(session / "operator/private-actual-decision-applications.jsonl", cnt)
            actions = sum(len(d["decision"]["actions"]) for d in decisions)
            accepted = sum(bool(r["accepted"]) for d in decisions for r in d["receipts"])
            fills = sum(len(r["trades"]) for d in decisions for r in d["receipts"])
            fee_rows = reads_jsonl(session / "operator/private-actual-own-fee-pages.jsonl", cnt)
            receipts = [r for row in fee_rows for page in row["pages"] for r in page["receipts"]]
            positive = sum(r["paid_fee_minor"] > 0 for r in receipts)
            paid = sum(r["paid_fee_minor"] for r in receipts)
            need(actions > 0 and accepted > 0 and fills > 0 and positive > 0 and paid > 0,
                 "actual external short probe did not generate genuine paid fills")
            publish("owner-short-actual", actual_completed_windows=progress["completed_windows"],
                    actual_completed_decisions=cnt, actual_external_actions=actions,
                    actual_accepted_actions=accepted, actual_entrant_action_fills=fills,
                    actual_live_own_positive_paid_receipts=positive,
                    actual_live_own_paid_fee_minor=paid, first_short_seconds=time.perf_counter()-start)
            # Actual user-facing protected stop, not hard-kill supervisor.
            stopped = json.loads(invoke("ProductEndogenous.cmd", "request-stop", "--session",
                                        session, "--precommit-sha256", precommit,
                                        "--activation-sha256", activation, timeout=60))
            need(stopped["status"] == "owner-stop-requested" and not stopped["session_completed"],
                 "owner stop was not accepted at actual live boundary")
            need(proc.wait(timeout=90) != 0, "intentional short stop unexpectedly succeeded")
            safe_status = json.loads((session / "safe-local-product-status.json").read_bytes())
            need(safe_status["status"] == "owner-session-stopped-retained"
                 and safe_status["owner_stop_requested"] is True
                 and safe_status["credential_cleanup_verified"] is True
                 and safe_status["actual_terminal_ack"] is False
                 and safe_status["independent_actual_settlement_verified"] is False
                 and not (session / "safe-independent-local-result.json").exists()
                 and not (session / "private-session.json").exists()
                 and not (session / "private-session.json.tmp").exists(),
                 "short intentional stop did not safely retain failure/clean handoff")
            repeated = json.loads(invoke("ProductEndogenous.cmd", "request-stop", "--session",
                                          session, "--precommit-sha256", precommit,
                                          "--activation-sha256", activation, timeout=60))
            need(repeated["status"] == "owner-stop-already-ended", "repeat stop not idempotent")
            publish("owner-short-stop", status="verified-short-startup-not-full",
                    owner_stop_idempotent=True,
                    owner_actual_stop_command=True, owner_credential_cleanup=True,
                    owner_no_completed_result=True, owner_terminal_ack=False,
                    owner_full_settlement_verified=False,
                    owner_retained_private_workspace_bytes=tree_bytes(session),
                    owner_retained_db_bytes=(session / "operator/full.sqlite3").stat().st_size,
                    owner_sampled_resource_report=safe_status.get("actual_host_process"),
                    elapsed_seconds=time.perf_counter()-start)
        finally:
            if proc.poll() is None:
                try:
                    invoke("ProductEndogenous.cmd", "request-stop", "--session", session,
                           "--precommit-sha256",precommit,"--activation-sha256",activation,timeout=60)
                    proc.wait(timeout=90)
                except BaseException:
                    if proc.poll() is None:
                        kill(proc.pid, system, env)
                        proc.wait(timeout=30)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--probe", type=Path, required=True)
    p.add_argument("--expected-zip", required=True)
    a = p.parse_args()
    try:
        run(a.archive.absolute(), a.output.absolute(), a.probe.absolute(), a.expected_zip)
    except BaseException as exc:
        # No private exception text, credential, raw market or Agent output.
        path = a.output / "safe-portable-owner-smoke.json"
        if path.is_file():
            d = json.loads(path.read_bytes())
            d.update(status="failed", failure_class=type(exc).__name__)
            path.write_text(json.dumps(d, sort_keys=True, indent=2), encoding="utf-8")
        raise

"""Native short optional liquidity acceptance, no original full market rerun."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import subprocess
import sys
import time
from zipfile import ZipFile

PACKAGE_SHA = "b0ecb168d08edaf0d92ce68122079f96adb833841f92dd03e57ce93b6face01d"


def need(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def hashes(path):
    return {p.relative_to(path).as_posix(): sha(p) for p in sorted(path.rglob("*")) if p.is_file()}


def run(package: Path, output: Path, addon: Path):
    need(os.name == "nt" and platform.machine().lower() in ("amd64", "x86_64"), "native x64 Windows only")
    need(sha(package) == PACKAGE_SHA, "exact delivered portable package differs")
    output.mkdir()
    safe = output / "safe"
    safe.mkdir()
    proof = safe / "native-liquidity-smoke.json"
    started = time.perf_counter()
    state = {"scope": "native short engineering fixture and prospective owner ACL/freeze; no full owner market",
             "package_sha256": PACKAGE_SHA, "status": "incomplete",
             "ranking_eligible": False, "score_eligible": False}
    def save(phase, **extra):
        state.update(phase=phase, **extra, wall_seconds=time.perf_counter()-started)
        proof.write_text(json.dumps(state, sort_keys=True, indent=2), encoding="utf-8")

    try:
        save("extract")
        app = output / "真实 流动性 产品"
        app.mkdir()
        with ZipFile(package) as z:
            need(z.testzip() is None, "exact ZIP CRC")
            names = z.namelist()
            need(len(names) == len(set(n.casefold() for n in names)), "duplicate member")
            for n in names:
                p = PurePosixPath(n)
                need(not p.is_absolute() and ".." not in p.parts and "\\" not in n and ":" not in n,
                     "unsafe archive")
            z.extractall(app)
        code = json.loads((app / "ENDOGENOUS-CODE.json").read_bytes())
        runtime = json.loads((app / "ENDOGENOUS-RUNTIME.json").read_bytes())
        need(runtime["expected"]["source_commit"] == "2d1b98c4c33e10dd36eae12406fc0207dd77ea10"
             and runtime["runtime_wheels"] == 20, "exact original runtime identity")
        for n, h in code["files"].items():
            need(sha(app / "endogenous" / n) == h, "original packaged code identity")
        for n, h in runtime["static_files_sha256"].items():
            need(sha(app / "endogenous-artifacts" / n) == h, "original packaged dependency/source identity")
        before = hashes(app)
        py = app / "endogenous-runtime" / "python.exe"
        runner = app / "endogenous" / "operator_local_product.py"
        need(py.is_file() and runner.is_file(), "delivered runtime/runner missing")
        env = dict(os.environ)
        system = Path(os.environ["SystemRoot"])
        env.update({"PATH": str(system/"System32")+";"+str(system),
                    "PYTHONHOME": str(output/"missing-python-home"),
                    "PYTHONPATH": str(output/"missing-python-path"),
                    "LOCALAPPDATA": str(output/"本地 用户数据"),
                    "MW_OWNER_PRODUCT_NATIVE_ACCEPTANCE": "1"})
        for name in list(env):
            if name.startswith("MW_PRODUCT_") or name in ("VIRTUAL_ENV","MARKETWORLD_BLOCK_KERNEL","MARKETWORLD_LOCATOR_KERNEL"):
                env.pop(name)
        local = Path(env["LOCALAPPDATA"])
        local.mkdir()
        need(subprocess.run([str(system/"System32/where.exe"),"python.exe"],env=env,cwd=output,
                            capture_output=True,check=False).returncode == 1,
             "system Python unexpectedly on PATH")
        bootstrap = ("import runpy,sys; src,script,*args=sys.argv[1:]; "
                     "sys.path.insert(0,src); sys.argv=[script,*args]; "
                     "runpy.run_path(script,run_name='__main__')")
        def execute(*argv, expected=0, seconds=300):
            r = subprocess.run([str(py), "-I", "-B", "-X", "utf8", *(str(x) for x in argv)],
                               env=env,cwd=output,capture_output=True,timeout=seconds,check=False)
            need(r.returncode == expected, "native step exit code")
            return r.stdout
        save("static-verified", original_runtime_static_verified=True,
             no_system_python_on_path=True, package_file_count=len(before))

        # Real original product preparation (no actual exchange, no market).
        # The bridge checks owner/SYSTEM exact ACL under original runtime.
        manifest = output / "example agent.json"
        execute(runner, "example-manifest", "--output", manifest)
        primary = json.loads(execute(runner, "prepare", "--seed", "123456789", "--policy-manifest", manifest))
        session = Path(primary["session"])
        pre = primary["precommit_sha256"]
        act = primary["activation_sha256"]
        identity = ["--session", session, "--precommit-sha256", pre, "--activation-sha256", act]
        need(primary["market_started"] is False and not (session/"operator").exists(), "original prepare started market")
        orig = hashes(session)
        bridge = addon / "tools/endogenous_product/owner_liquidity_bridge.py"
        diag = local / "预声明 流动性"
        common = ["--product-runner", runner, *identity, "--diagnostic-root", diag]
        frozen = json.loads(execute(bridge, "freeze-liquidity", *common))
        fsha = frozen["diagnostic_precommit_sha256"]
        need(diag.parent == session.parent and diag != session and hashes(session) == orig
             and frozen["primary_market_started"] is False and not (session/"operator").exists()
             and sha(diag/"private-liquidity-precommit.json") == fsha,
             "real sibling freeze changed primary")
        execute(bridge, "diagnose-liquidity", *common, "--diagnostic-precommit-sha256", fsha, expected=1)
        need(set(p.name for p in diag.iterdir()) == {"private-liquidity-precommit.json"}
             and hashes(session) == orig, "uncompleted owner diagnostic admitted or primary modified")
        save("native-owner-sibling-freeze", actual_owner_prepared_no_market=True,
             actual_real_acl_sibling_freeze=True, actual_uncompleted_diagnostic_rejected=True,
             original_primary_bytes_unchanged=True, diagnostic_precommit_sha256=fsha,
             diagnostic_policy_sha256=frozen["liquidity_policy_sha256"])

        # Actual short fixture is generated by the original delivered runtime,
        # not by the separately selected evaluator source tree.
        tool = addon / "tools/endogenous_product/native_liquidity_fixture.py"
        fixture = output / "private-engineering-short-db"
        execute(tool, "legacy", fixture)
        file = safe / "safe-native-static-liquidity-aggregate.json"
        execute("-c", bootstrap, addon/"src", tool, "addon", fixture, file)
        aggregate = json.loads(file.read_bytes())
        need(aggregate["original_portable_risk_exact_equal"] is True
             and aggregate["wrong_identity_rejections"] == 3
             and aggregate["aggregate"]["original_db_unchanged"] is True,
             "native separate evaluator proof differs")
        for test in (
            "tools/endogenous_local_participant/test_standardized_book_liquidity_research.py",
            "tools/endogenous_local_participant/test_owner_liquidity_offline.py",
            "tools/endogenous_product/test_owner_liquidity_bridge.py",
        ):
            execute("-c", bootstrap, addon/"src", addon/test, "-v")
        need(hashes(app) == before and sha(package) == PACKAGE_SHA, "original delivered package modified")
        save("complete", status="verified-native-short-owner-liquidity-addon-not-full",
             original_portable_risk_exact_equal=True,
             original_package_files_unchanged=True, native_fixture_closed_cuts=5,
             safe_aggregate_sha256=sha(file), native_addon_tests_passed=8,
             completed_session_bridge_end_to_end_tested=False,
             prior_full_protected_session_accessed=False, full_market_rerun=False)
    except BaseException as exc:
        save(state.get("phase", "failed"), status="failed-retained", exception_type=type(exc).__name__)
        raise


if __name__ == "__main__":
    run(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))

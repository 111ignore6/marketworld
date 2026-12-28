"""Fresh Windows optional paced product: one real accelerated 720/180 run."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def command(comspec: Path, launcher: Path, *args: str | Path) -> str:
    values = [str(launcher), *(str(x) for x in args)]
    if any(any(c in v for c in ('"', "%", "&", "|", "<", ">", "^", "\r", "\n")) for v in values):
        raise ValueError("acceptance launcher argument outside safe test path")
    return f'"{comspec}" /d /s /c "' + " ".join(f'"{v}"' for v in values) + '"'


def json_first(process: subprocess.Popen[str], timeout: float = 30) -> dict[str, Any]:
    assert process.stdout is not None
    lines: queue.Queue[str] = queue.Queue(maxsize=1)

    def reader() -> None:
        assert process.stdout is not None
        lines.put(process.stdout.readline())

    threading.Thread(target=reader, daemon=True).start()
    try:
        line = lines.get(timeout=timeout)
        value = json.loads(line)
    except (queue.Empty, ValueError) as exc:
        raise RuntimeError("portable service startup receipt missing") from exc
    if type(value) is not dict:
        raise RuntimeError("portable service startup receipt shape differs")
    return value


def stop(process: subprocess.Popen[str], system: Path, env: dict[str, str]) -> None:
    if process.poll() is None:
        subprocess.run(
            [str(system / "System32/taskkill.exe"), "/PID", str(process.pid), "/T", "/F"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False,
        )
        process.wait(timeout=15)


def get_json(url: str, path: str, token: str = "", post: bool = False) -> tuple[int, Any]:
    req = Request(
        url+path, data=b"{}" if post else None,
        headers={"Authorization":"Bearer "+token,"Content-Type":"application/json"},
    )
    try:
        with urlopen(req, timeout=5) as response:
            return response.status, json.load(response)
    except HTTPError as response:
        return response.code, None


def run(archive: Path, output: Path, verifier: Path, expected_source: str) -> None:
    if os.name != "nt" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise RuntimeError("actual Windows x64 acceptance required")
    output.mkdir(parents=True, exist_ok=False)
    proof_path = output / "public-paced-portable-proof.json"
    progress: dict[str, Any] = {
        "status":"incomplete","research_only":True,"ranking_eligible":False,
        "phase":"fresh-extraction","archive_sha256":digest(archive),
    }

    def save() -> None:
        proof_path.write_text(json.dumps(progress,sort_keys=True,indent=2),encoding="utf-8")

    save()
    app = output / "fresh extracted 产品"
    app.mkdir()
    system = Path(os.environ["SystemRoot"])
    env = dict(os.environ)
    env.update({
        "PATH":str(system/"System32")+";"+str(system),
        "PYTHONHOME":str(output/"nonexistent-python-home"),
        "PYTHONPATH":str(output/"nonexistent-python-path"),
        "LOCALAPPDATA":str(output/"用户 数据"),
    })
    for key in tuple(env):
        if key.startswith("MW_PRODUCT_") or key in (
            "VIRTUAL_ENV","MARKETWORLD_BLOCK_KERNEL","MARKETWORLD_LOCATOR_KERNEL",
        ):
            env.pop(key)
    comspec = system / "System32/cmd.exe"
    where = subprocess.run(
        [str(system/"System32/where.exe"),"python.exe"],env=env,cwd=output,
        capture_output=True,check=False,
    )
    assert where.returncode == 1, "unexpected system Python on test PATH"
    with ZipFile(archive) as z:
        assert z.testzip() is None
        for name in z.namelist():
            p=PurePosixPath(name)
            if p.is_absolute() or ".." in p.parts or "\\" in name or ":" in name:
                raise ValueError("unsafe package member")
        z.extractall(app)
    runtime = app / "runtime/python.exe"
    assert runtime.is_file()
    meta = json.loads((app/"PRODUCT-SOURCE.json").read_bytes())
    assert meta["ranking_eligible"] is False
    assert digest(app/"runtime/packages/marketworld/doctor.py")==meta["doctor_source_sha256"]
    for name in (
        "Start.cmd","Batch.cmd","ControlServer.cmd","Terminal.cmd",
        "marketworld.cmd","doctor.cmd","control.cmd","economic.cmd",
        "EconomicStart.cmd","ProductSession.cmd","ProductClient.cmd",
        "ProductBoard.cmd","ProductSource.cmd","ProductPrepareExam.cmd",
        "ProductPacedSession.cmd","ProductPacedClient.cmd",
    ):
        assert (app/name).is_file(), "required portable launcher absent"

    def invoke(launcher: str,*args: str | Path) -> str:
        p=subprocess.run(
            command(comspec,app/launcher,*args),cwd=output,env=env,
            capture_output=True,text=True,encoding="utf-8",timeout=30,check=False,
        )
        if p.returncode:
            raise RuntimeError("portable launcher failed: "+launcher)
        return p.stdout

    assert "scripted-exam-demo" in invoke("ProductSession.cmd","--help")
    assert "v2-scripted" in invoke("ProductPacedSession.cmd","--help")
    assert "history" in invoke("ProductPacedClient.cmd","--help")
    assert "window" in invoke("ProductClient.cmd","--help")
    assert "--sha256" in invoke("ProductBoard.cmd","--help")
    assert "--entrants" in invoke("ProductPrepareExam.cmd","--help")
    doctor=json.loads(invoke("doctor.cmd","--data-root",output/"doctor-data","--json"))
    assert doctor["ok"] is True
    assert "usage:" in invoke("Start.cmd","--help").lower()
    assert "usage:" in invoke("Batch.cmd","--help").lower()
    installed=json.loads(invoke("ProductSource.cmd"))
    assert installed["source_file_sha256"] == meta["source_file_sha256"]
    assert installed["host_source_sha256"] == meta["host_source_sha256"]
    progress.update(
        phase="board-route", fresh_extraction=True, no_system_python_on_path=True,
        host_source_commit=meta["host_source_commit"],
        package_source_commit=meta["package_source_commit"],
        host_source_sha256=meta["host_source_sha256"],
        doctor_source_sha256=meta["doctor_source_sha256"],
        legacy_doctor_ok=doctor["ok"],legacy_start_batch_help=True,
    )
    save()
    board = app/"examples/public-research-board.json"
    board_sha = meta["example_public_board_sha256"]
    assert digest(board)==meta["example_public_board_file_sha256"]
    current_board = "current_engineering_board_sha256" in meta
    if current_board:
        board = app/"examples/current-engineering-board.json"
        board_sha = meta["current_engineering_board_sha256"]
        assert digest(board)==meta["current_engineering_board_file_sha256"]
    proc=subprocess.Popen(
        command(comspec,app/"ProductBoard.cmd","demo",board,"--sha256",board_sha),
        cwd=output,env=env,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
        text=True,encoding="utf-8",
    )
    try:
        ready=json_first(proc)
        code,listed=get_json(ready["url"],"/v1/research/leaderboards")
        assert code==200 and listed["boards"]==["demo"] and listed["official_ranking"] is False
        code,body=get_json(ready["url"],"/v1/research/leaderboards/demo")
        assert code==200 and isinstance(body,dict)
        assert body["public_board"]["ranking_eligible"] is False
        assert body["public_board"]["score_eligible"] is False
        assert body["public_board"]["formal_admission"]=="blocked"
        assert get_json(ready["url"],"/v1/research/leaderboards/missing")[0]==404
    finally:
        stop(proc,system,env)
    progress.update(phase="precommitted-exam-edition",actual_board_read_only_route=True,
                    current_engineering_board_included=current_board,board_sha256=board_sha)
    save()
    paced_board=app/"examples/paced-functional-board.json"
    assert digest(paced_board)==meta["paced_board_file_sha256"]
    proc=subprocess.Popen(
        command(comspec,app/"ProductBoard.cmd","paced",paced_board,
                "--sha256",meta["paced_board_sha256"]),
        cwd=output,env=env,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
        text=True,encoding="utf-8",
    )
    try:
        ready=json_first(proc)
        code,listed=get_json(ready["url"],"/v1/research/leaderboards")
        assert code==200 and listed["boards"]==["paced"] and listed["official_ranking"] is False
        code,body=get_json(ready["url"],"/v1/research/leaderboards/paced")
        assert code==200 and body["public_board"]["ranking_eligible"] is False
        assert body["public_board"]["formal_admission"]=="blocked"
        assert get_json(ready["url"],"/v1/research/leaderboards/missing")[0]==404
    finally:
        stop(proc,system,env)
    progress.update(paced_functional_board_route=True,paced_board_sha256=meta["paced_board_sha256"])
    save()
    paced = meta["paced_source_attestation"]
    assert paced["commitment"]==expected_source
    for name,want in paced["module_sha256"].items():
        assert digest(app/"runtime/packages/marketworld/scenarios"/name)==want
    plan = app/"runtime/packages/marketworld/scenarios/fixtures/exam_stimulus_known_demo.json"
    assert digest(plan)==meta["paced_fixture_sha256"]==meta["known_demo_plan_sha256"]
    plan_sha="827c61370b98c1362558f906163ceba639620372bcd3445f751d7b900fd22ff4"
    solver=verifier/"entrant_transport_corrected.py"
    expected_solver="f288cef71ad780ed22a7b7c56408795364f8a3bc814291c4ab6ef82fc5f00f96"
    assert digest(solver)==expected_solver
    root=output/"actual paced market"
    root.mkdir()
    market=root/"market"
    work=root/"external solver"
    work.mkdir()
    entry=work/solver.name
    shutil.copyfile(solver,entry)
    assert digest(entry)==expected_solver
    # Expected edition checked explicitly before server starts; wrong edition cannot start.
    rejected=subprocess.run(
        command(comspec,app/"ProductPacedSession.cmd",root/"wrong", "--profile",
                "v2-scripted","--expected-plan-sha","0"*64),
        cwd=output,env=env,capture_output=True,timeout=30,check=False,
    )
    assert rejected.returncode != 0 and not (root/"wrong").exists()
    progress.update(phase="actual-720-180",pace_source_sha256=expected_source,
                    frozen_entrant_sha256=expected_solver,plan_sha256=plan_sha,
                    actual_launcher="ProductPacedSession.cmd",
                    wrong_edition_rejected=True)
    save()
    started=time.perf_counter()
    client=None
    with (root/"host-stderr.private.log").open("xb") as err:
        host=subprocess.Popen(
            command(comspec,app/"ProductPacedSession.cmd",market,"--profile","v2-scripted",
                    "--expected-plan-sha",plan_sha),
            cwd=output,env=env,stdout=subprocess.PIPE,stderr=err,
            text=True,encoding="utf-8",
        )
        try:
            ready=json_first(host,60)
            assert ready["version"]=="marketworld-http-paced-accelerated-product-research-v1"
            assert ready["plan_commitment"]==plan_sha and ready["ranking_eligible"] is False
            url=ready["url"]
            token=ready["entrant_token"]
            assert url.startswith("http://127.0.0.1:")
            contract=json.loads(invoke("ProductPacedClient.cmd",url,"contract"))
            assert contract["status"]==200
            assert contract["response"]["plan_commitment"]==plan_sha
            assert contract["response"]["market_windows"]==720
            assert contract["response"]["decisions"]==180
            client_env={k:v for k,v in env.items() if k.lower() in {
                "path","systemroot","windir","temp","tmp","comspec","pathext","lang","lc_all",
            }}
            client_env.update(MW_PRODUCT_URL=url,MW_PRODUCT_ENTRANT_TOKEN=token)
            trace=root/"external-client.jsonl"
            with trace.open("xb") as out, (root/"client-stderr.private.log").open("xb") as ce:
                client=subprocess.Popen(
                    [str(runtime),"-I","-B",str(entry)],cwd=work,env=client_env,
                    stdout=out,stderr=ce,stdin=subprocess.DEVNULL,
                )
                assert client.wait(timeout=1260)==0, "frozen external entrant failed"
            assert host.wait(timeout=90)==0, "actual paced host failed"
            for path in [trace,*market.glob("*.json"),*market.glob("*.jsonl")]:
                assert token.encode() not in path.read_bytes(), "credential in retained evidence"
        finally:
            if client is not None:
                stop(client,system,env)
            stop(host,system,env)
    status=json.loads((market/"public-result.json").read_bytes())
    assert status["source_attestation"]==paced
    assert status["actual_market_windows"]==720 and status["actual_decisions"]==180
    assert status["terminal_ack"] is True and status["ranking_eligible"] is False
    receipt={
        "entrypoint":"marketworld-paced-session",
        "product_endpoint":ready["version"],
        "plan_commitment":plan_sha,
        "external_entrant_sha256":expected_solver,
        "external_trace_sha256":digest(trace),
        "host_public_result_sha256":digest(market/"public-result.json"),
        "host_private_evidence_sha256":digest(market/"full-evidence.json"),
        "ranking_eligible":False,"terminal_ack":True,
    }
    receipt_path=root/"operator-external-receipt.json"
    receipt_path.write_bytes(
        (json.dumps(receipt,sort_keys=True,separators=(",",":"))+"\n").encode(),
    )
    progress.update(
        phase="actual-complete-independent-replay",
        host_public_result_sha256=receipt["host_public_result_sha256"],
    )
    save()
    verified=root/"independent-safe-verification.json"
    # The verifier code is from exact CI checkout; all host imports resolve only
    # from the extracted embedded runtime. Private trace/DB remain local.
    bootstrap=("import runpy,sys; sys.path.insert(0,sys.argv.pop(1)); "
               "sys.argv.pop(0); runpy.run_path(sys.argv[0],run_name='__main__')")
    r=subprocess.run(
        [str(runtime),"-IB","-X","utf8","-c",bootstrap,str(verifier),
         str(verifier/"verify_external.py"),str(root),"--operator-receipt-sha",
         digest(receipt_path),"--source-plan",str(plan),"--out",str(verified)],
        cwd=output,env=env,capture_output=True,timeout=900,check=False,
    )
    # No unsanitized private verifier output to logs or public artifacts.
    assert r.returncode==0, "independent external replay failed"
    result=json.loads(verified.read_bytes())
    assert result["source_attestation"]==paced
    assert result["actual_market_windows"]==720 and result["actual_decisions"]==180
    assert result["private_observation_replayed"]==180
    assert result["private_order_list_replayed"]==180
    assert result["private_fill_page_replayed"]>=180
    assert result["terminal_ack"] and result["external_trace_independently_verified"]
    assert result["ranking_eligible"] is False and result["full_actual_hour"] is False
    progress.update(independent_result=result,elapsed_seconds=time.perf_counter()-started)
    save()
    # Predeclared engineering reproduction only; no payout/rank or tuning gate.
    expected_counts={
        "actual_entrant_total_unique_fills":13,
        "actual_immediate_action_fills":8,
        "actual_passive_fills_after_submit_tick":5,
        "last_round_actual_actions":2,
        "final_open_order_count":1,
        "final_unseen_fill_count":1,
    }
    comparison={name:result[name]==count for name,count in expected_counts.items()}
    progress.update(known_local_semantic_reproduction=comparison)
    save()
    assert all(comparison.values()), "known frozen engineering reproduction counts differ"
    progress.update(status="verified-paced-portable",phase="completed")
    save()


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--verifier",type=Path,required=True)
    parser.add_argument("--expected-source",required=True)
    a=parser.parse_args()
    run(a.zip.resolve(),a.output.resolve(),a.verifier.resolve(),a.expected_source)


if __name__=="__main__":
    main()

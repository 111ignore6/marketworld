"""Fresh Windows portable research product acceptance; one actual scripted packaging run."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import queue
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


def run(archive: Path, output: Path) -> None:
    if os.name != "nt" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise RuntimeError("actual Windows x64 acceptance required")
    output.mkdir(parents=True, exist_ok=False)
    proof_path = output / "public-product-portable-proof.json"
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
    plan=app/"operator-only/known-exam-plan.json"
    assert digest(plan)==meta["known_demo_plan_sha256"]
    launch=output/"precommitted-launch.json"
    prepared=json.loads(invoke(
        "ProductPrepareExam.cmd",launch,"--entrants",app/"operator-only/demo-entrants.json",
    ))
    assert prepared["launch_edition_sha256"]==digest(launch)
    assert prepared["plan_sha256"]==digest(plan)
    assert prepared["host_source_commit"]==meta["host_source_commit"]
    assert prepared["host_source_sha256"]==meta["host_source_sha256"]
    progress.update(phase="actual-scripted-market",launch_edition_sha256=digest(launch),
                    plan_sha256=digest(plan))
    save()
    world=output/"actual scripted market"
    host=subprocess.Popen(
        command(comspec,app/"ProductSession.cmd",world,"--mode","scripted-exam-demo",
                "--exam-manifest",plan,"--exam-sha",digest(plan),
                "--exam-launch-edition",launch,"--exam-edition-sha",digest(launch),
                "--solver-id","portable-one-buy"),
        cwd=output,env=env,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
        text=True,encoding="utf-8",
    )
    started=time.perf_counter()
    try:
        ready=json_first(host)
        assert ready["mode"]=="scripted-exam-demo" and ready["research_only"] is True
        url=ready["url"]
        entrant=ready["entrant_token"]
        operator=ready["operator_token"]
        assert entrant!=operator and url.startswith("http://127.0.0.1:")
        assert get_json(url,"/operator/events",operator,True)[0]==403
        assert get_json(url,"/operator/physical",operator,True)[0]==403
        cli_contract = json.loads(invoke("ProductClient.cmd", url, "contract"))
        assert cli_contract["status"]==200
        contract=cli_contract["response"]
        assert contract["exam_commitment"]["plan_sha256"]==digest(plan)
        assert contract["exam_commitment"]["launch_edition_sha256"]==digest(launch)
        client_env={**env,"MW_PRODUCT_ENTRANT_TOKEN":entrant}
        wrong=subprocess.run(
            [str(runtime),"-IB","-X","utf8",str(app/"clients/reference_agent.py"),url,
             "--policy","one-buy","--expected-plan-sha","0"*64,
             "--expected-launch-sha",digest(launch)],
            env=client_env,cwd=output,capture_output=True,text=True,encoding="utf-8",
            timeout=15,check=False,
        )
        assert wrong.returncode != 0
        assert get_json(url,"/status",entrant)[1]["phase"] == "waiting"
        proc=subprocess.run(
            [str(runtime),"-IB","-X","utf8",str(app/"clients/reference_agent.py"),url,
             "--policy","one-buy","--expected-plan-sha",digest(plan),
             "--expected-launch-sha",digest(launch)],
            env=client_env,cwd=output,capture_output=True,text=True,encoding="utf-8",
            timeout=620,check=False,
        )
        if proc.returncode:
            raise RuntimeError("embedded external reference client failed")
        client=json.loads(proc.stdout)
        host.communicate(timeout=30)
        assert host.returncode==0
    finally:
        stop(host,system,env)
    assert client["status"]=="completed" and client["decisions"]==180
    assert client["submitted"]==client["accepted_receipts"]==1
    assert client["actual_own_fills"] >= 1 and client["actual_filled_quantity"] > 0
    assert client["terminal_acknowledged"] is True
    assert len(client["private_fact_receipts"])==1
    assert client["private_fact_receipts"][0]["round"]==37
    assert {"round":3,"event_id":"director-rumor"} in client["public_event_receipts"]
    assert {"round":5,"event_id":"director-correction"} in client["public_event_receipts"]
    assert {"round":61,"event_id":"physical-director-materials"} in client["public_event_receipts"]
    report=json.loads((world/"product-research-report.json").read_bytes())
    assert report["status"]=="research-completed" and report["ranking_eligible"] is False
    assert report["score_eligible"] is False and report["decision_windows"]==180
    assert report["http_terminal_acknowledged"] is True
    assert report["exam_commitment"]["plan_sha256"]==digest(plan)
    assert report["exam_commitment"]["launch_edition_sha256"]==digest(launch)
    assert report["exam_invocation"]["host_source_sha256"]==meta["host_source_sha256"]
    assert report["exam_invocation"]["source_file_sha256"]==meta["source_file_sha256"]
    assert report["private_physical_fact_evidence"]["packet_sha256"] == (
        client["private_fact_receipts"][0]["packet_sha256"]
    )
    assert report["product_proof"]["journal"]["verified_physical_fact_round"]==37
    assert report["product_proof"]["market"]["ledger_and_tape_replayed"] is True
    assert report["network_accounting"]["independent_recovery_verified"] is True
    assert not (world/"report.json").exists()
    db=world/"market.sqlite3"
    progress.update(phase="independent-chain-replay",client=client,
                    market=report["product_proof"]["market"],database_bytes=db.stat().st_size)
    save()
    before=digest(db)
    replay=(
        "import json,sys; from pathlib import Path; from contextlib import closing; "
        "from marketworld.storage.hybrid_recovery import _HybridReadStore; "
        "from marketworld.scenarios.economic_trial import RUN_ID; "
        "runtime=Path(sys.executable).resolve().parent; "
        "assert all(Path(p).resolve().is_relative_to(runtime) for p in sys.path); "
        "store=_HybridReadStore(Path(sys.argv[1])); "
        "assert store.verify_hash_chain(RUN_ID); store.close(); "
        "print(json.dumps({'embedded_runtime':True,'chain_verified':True}))"
    )
    independent=subprocess.run(
        [str(runtime),"-IB","-X","utf8","-c",replay,str(db)],cwd=output,env=env,
        capture_output=True,text=True,encoding="utf-8",timeout=180,check=False,
    )
    assert independent.returncode==0 and digest(db)==before
    assert json.loads(independent.stdout)=={"embedded_runtime":True,"chain_verified":True}
    evidence={
        "status":"verified-research-portable","research_only":True,"ranking_eligible":False,
        "scope":"one known scripted extracted real-buy arm, not a paired cohort qualification",
        "archive_sha256":digest(archive),"host_source_commit":meta["host_source_commit"],
        "package_source_commit":meta["package_source_commit"],
        "host_source_sha256":meta["host_source_sha256"],
        "no_system_python_on_path":True,"fresh_extraction":True,
        "actual_board_read_only_route":True,"independent_chain_replay":True,
        "wrong_exam_commitment_rejected_before_ready":True,
        "current_engineering_board_included":current_board,"board_sha256":board_sha,
        "launch_edition_sha256":digest(launch),"plan_sha256":digest(plan),
        "client":client,"market":report["product_proof"]["market"],
        "database_bytes":db.stat().st_size,"elapsed_seconds":time.perf_counter()-started,
        "other_predeclared_hold_solver_not_run_in_this_packaging_check":True,
    }
    progress.update(evidence,phase="completed")
    save()


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("output",type=Path)
    a=p.parse_args()
    out=a.output.resolve()
    try:
        run(a.archive.resolve(),out)
    except Exception as exc:
        proof=out/"public-product-portable-proof.json"
        if proof.is_file():
            failure=json.loads(proof.read_bytes())
            failure.update(status="failed",error_type=type(exc).__name__)
            proof.write_text(json.dumps(failure,sort_keys=True,indent=2),encoding="utf-8")
        raise

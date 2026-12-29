"""Fresh Windows guarded paced product: actual two-decision rejection proof only."""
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


def run(archive: Path, output: Path, probe: Path, expected_source: str) -> None:
    if os.name != "nt" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise RuntimeError("actual Windows x64 acceptance required")
    output.mkdir(parents=True, exist_ok=False)
    proof_path = output / "public-guarded-paced-portable-proof.json"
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
    assert digest(probe)=="5490b375be3459f092e2b66b5434c5bf85dc6e5fe6f798c87ee0eddfef90e9bf"
    progress.update(
        phase="short-actual-duplicate-admission",pace_source_sha256=expected_source,
        full_720_180_rerun=False,prior_full_source_commitment=
        "e307917e37747cecfc3f84a317fcc64c0ce64cea1200f936eef37bb93ef5f476",
        prior_full_native_run=52296689918,additional_formal_samples=0,
    )
    save()
    started=time.perf_counter()
    root=output/"guarded actual partial"
    result=subprocess.run(
        [str(runtime),"-IB","-X","utf8",str(probe),str(root)],cwd=output,env=env,
        capture_output=True,timeout=300,check=False,
    )
    # Independent script output and raw DB stay private. Only validated result below is public.
    assert result.returncode==0, "actual guarded duplicate admission probe failed"
    summary=json.loads((root/"result.json").read_bytes())
    assert summary["verified"] and summary["intentional_partial_stop"]
    assert summary["no_completed_result"]
    assert summary["same_batch_duplicate"]==409 and summary["prior_id_reuse"]==409
    assert summary["durable_before_corrected_round1"]==0
    assert summary["durable_before_corrected_round2"]==1
    assert summary["corrected_round1"]==summary["corrected_round2"]==[202,"received"]
    assert summary["exact_whole_batch_retry"]==[202,"already_received"]
    assert summary["round1_actual_fill"]==summary["round2_actual_fill"]==1
    assert summary["two_decisions_completed_and_third_pending"]
    assert summary["contract_alive"]==200 and summary["host_alive_before_intentional_stop"]
    assert summary["durable_entrant_actions"]==[
        {"action_id":"paced-http-full:1:0","accepted":True,"tick":121},
        {"action_id":"paced-http-full:2:0","accepted":True,"tick":125},
    ]
    assert summary["modified_source_sha256"]=={
        name:paced["module_sha256"][name]
        for name in ("paced_http_research.py","paced_http_product.py")
    }
    progress.update(status="verified-guarded-paced-portable",phase="completed",
                    actual_guard_proof=summary,elapsed_seconds=time.perf_counter()-started)
    save()


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--probe",type=Path,required=True)
    parser.add_argument("--expected-source",required=True)
    a=parser.parse_args()
    run(a.zip.resolve(),a.output.resolve(),a.probe.resolve(),a.expected_source)


if __name__=="__main__":
    main()

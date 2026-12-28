"""Diagnostic only: exact immutable portable ZIP, no market and no rebuild."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path, PurePosixPath
from typing import Any
from zipfile import ZipFile

EXPECTED = "37ef179d3332ef9b875656cd3618a5803204dd85e43ef3b9831f081aa2f0c3c6"


def digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def redact(value: str, output: Path, app: Path) -> str:
    for path, label in ((str(app), "<extracted-runtime>"), (str(output), "<proof-root>")):
        value = value.replace(path,label).replace(path.replace("\\","/"),label)
    return value[-600:]


def run(archive: Path, output: Path) -> None:
    if os.name != "nt" or digest(archive) != EXPECTED:
        raise ValueError("exact original Windows portable ZIP required")
    output.mkdir(parents=True, exist_ok=False)
    app = output/"fresh extracted 产品"
    app.mkdir()
    with ZipFile(archive) as z:
        assert z.testzip() is None
        for name in z.namelist():
            p=PurePosixPath(name)
            if p.is_absolute() or ".." in p.parts or "\\" in name or ":" in name:
                raise ValueError("unsafe ZIP member")
        z.extractall(app)
    system=Path(os.environ["SystemRoot"])
    env=dict(os.environ)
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
    where=subprocess.run(
        [str(system/"System32/where.exe"),"python.exe"],env=env,cwd=output,
        capture_output=True,check=False,
    )
    assert where.returncode==1
    runtime=app/"runtime/python.exe"
    comspec=system/"System32/cmd.exe"
    target=output/"doctor-data"
    argv=f'"{comspec}" /d /s /c ""{app/"doctor.cmd"}" --data-root "{target}" --json"'

    def capture(command: Any) -> dict[str, Any]:
        p=subprocess.run(
            command,cwd=output,env=env,capture_output=True,timeout=120,check=False,
        )
        stdout=p.stdout.decode("utf-8",errors="replace")
        stderr=p.stderr.decode("utf-8",errors="replace")
        value={"returncode":p.returncode,"stdout_bytes":len(p.stdout),
               "stderr_tail":redact(stderr,output,app)}
        try:
            raw=json.loads(stdout)
            if type(raw) is dict and "checks" in raw:
                value["doctor"]={
                    "ok":raw["ok"],"failures":raw["failures"],"warnings":raw["warnings"],
                    "checks":[{"name":r["name"],"status":r["status"],
                               "detail":redact(r["detail"],output,app)} for r in raw["checks"]],
                }
            elif type(raw) is dict:
                value["json"]=raw
        except (ValueError,TypeError,KeyError):
            value["stdout_tail"]=redact(stdout,output,app)
        return value

    observed=capture(argv)
    direct=capture([str(runtime),"-IB","-X","utf8","-m","marketworld.doctor",
                    "--data-root",str(output/"doctor-direct"),"--json"])
    probe="import marketworld; print(marketworld.__file__)"
    child=capture([str(runtime),"-c",probe])
    alternative=capture([str(runtime),"-X","utf8","-c",probe])
    encoding=capture([str(runtime),"-c",
                      "import sys,json; print(json.dumps({'encoding':sys.stdout.encoding,"
                      "'utf8_mode':sys.flags.utf8_mode,'isolated':sys.flags.isolated}))"])
    result={
        "status":"diagnostic-completed","original_package_sha256":EXPECTED,
        "original_package_bytes":archive.stat().st_size,"original_package_crc_verified":True,
        "no_system_python_on_path":True,"unicode_extraction_path":True,
        "original_doctor_cmd":observed,"same_runtime_direct_doctor":direct,
        "original_doctor_worker_probe":child,"utf8_alternative_probe_diagnostic_only":alternative,
        "default_worker_encoding":encoding,"no_market_launched":True,
        "no_rebuild":True,"research_only":True,"ranking_eligible":False,
    }
    (output/"public-doctor-diagnostic.json").write_text(
        json.dumps(result,sort_keys=True,indent=2),encoding="utf-8",
    )


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("archive",type=Path)
    p.add_argument("output",type=Path)
    a=p.parse_args()
    run(a.archive.resolve(),a.output.resolve())

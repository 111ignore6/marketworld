"""Preflight only: compare source archive, wheel and installed bytes before one gate."""
import ast, hashlib, importlib.metadata, json, pathlib, platform, sys, zipfile
from marketworld.scenarios import paced_http_full_plan as plan
import marketworld
root=pathlib.Path(sys.argv[1]);wheel=pathlib.Path(sys.argv[2]);driver=pathlib.Path(sys.argv[3]);out=pathlib.Path(sys.argv[4])
def sha(raw): return hashlib.sha256(raw).hexdigest()
assert platform.system()=="Windows" and platform.machine().lower() in ("amd64","x86_64")
raw=driver.read_bytes();assert sha(raw)=="e45910ab12a1b915112e686117e0303267afba2de1fd2d298adc0e601bf794cf"
ast.parse(raw)
source=root/"src/marketworld";installed=pathlib.Path(marketworld.__file__).parent
expected=dict(plan.ACTOR_REFRESH_SOURCES)
assert len(expected)==19
assert (installed/"scenarios/paced_http_full_plan.py").resolve()==pathlib.Path(plan.__file__).resolve()
checks={}
with zipfile.ZipFile(wheel) as z:
    assert z.testzip() is None
    files=sorted(p.relative_to(source).as_posix() for p in source.rglob("*.py"))
    files.append("scenarios/fixtures/exam_stimulus_known_demo.json")
    for name in files:
        original=(source/name).read_bytes();packed=z.read("marketworld/"+name);live=(installed/name).read_bytes()
        assert original==packed==live,"raw archive/wheel/installed bytes differ: "+name
        if name in expected: assert sha(original)==expected[name],name
        checks[name]=sha(original)
assert set(expected)<=set(checks)
assert checks["scenarios/fixtures/exam_stimulus_known_demo.json"]=="2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"
assert sha((source/"scenarios/background_market_role_sizing_research.py").read_bytes())==plan.ROLE_SIZING_SOURCE_SHA
assert sha((source/"scenarios/background_market_momentum_anchor_research.py").read_bytes())==plan.MOMENTUM_SOURCE_SHA
assert sha((source/"scenarios/paced_momentum_anchor_evidence.py").read_bytes())==plan.MOMENTUM_EVIDENCE_SHA
result={"scope":"provenance only; no market executed yet","native_platform":platform.platform(),"python":sys.version,"driver_sha256":sha(raw),"wheel_sha256":sha(wheel.read_bytes()),"source_package_files_checked":len(checks),"source_package_sha256":sha(json.dumps(checks,sort_keys=True,separators=(",",":")).encode()),"required_actor_sources":expected,"required_distribution_versions":{n:importlib.metadata.version(n) for n in ("marketworld","fastapi","pydantic","uvicorn","zstandard","starlette","h11")},"all_raw_bytes_equal":True}
out.write_text(json.dumps(result,sort_keys=True,indent=2)+"\n",encoding="utf8")
print(json.dumps(result,sort_keys=True))

"""Portable product builder tests; no native market or executable wheel here."""
from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import subprocess
from pathlib import Path
from zipfile import ZipFile

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "tools/build_windows.py"
spec = importlib.util.spec_from_file_location("build_windows", SCRIPT)
assert spec is not None and spec.loader is not None
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


def test_optin_pair_required(tmp_path):
    with pytest.raises(ValueError, match="product-host-source"):
        builder.build(tmp_path/"unused.zip",False,include_product=True)
    with pytest.raises(ValueError, match="product-host-source"):
        builder.build(tmp_path/"unused.zip",False,product_host_source="0"*40)


def test_launchers_use_only_embedded_runtime():
    for name,module in builder.PRODUCT_MODULES.items():
        launcher=builder.product_launcher(module).decode("ascii")
        assert name.startswith("Product")
        assert '"%~dp0runtime\\python.exe" -IB -X utf8 -m marketworld.scenarios.' in launcher
        assert launcher.endswith("exit /b %errorlevel%\r\n")
    session=builder.product_script_launcher("portable_product_session.py",pause_default=True)
    assert b'if "%~1"=="" pause\r\n' in session
    assert b'"%~dp0runtime\\python.exe"' in session


def test_demo_commits_two_distinct_invocations():
    entries,descriptors=builder.product_demo_commitments("a"*64,"b"*64)
    solvers=json.loads(entries)
    invocations=json.loads(descriptors)
    assert [x["solver_id"] for x in solvers]==["portable-hold","portable-one-buy"]
    for row,item in zip(solvers,invocations,strict=True):
        invocation=item["invocation"]
        raw=json.dumps(invocation,sort_keys=True,separators=(",",":")).encode()
        assert row["invocation_sha256"]==hashlib.sha256(raw).hexdigest()
        assert row["artifact_sha256"]==invocation["artifact_sha256"]=="a"*64
        assert invocation["credential_environment"]=="MW_PRODUCT_ENTRANT_TOKEN"
        assert "<APPROVED_LAUNCH_SHA>" in invocation["argv"]
    assert solvers[0]["invocation_sha256"]!=solvers[1]["invocation_sha256"]


def test_only_additional_product_zip_members(tmp_path):
    root=tmp_path/"root"
    vendor=tmp_path/"vendor"
    relative=(
        "tools/portable_product_session.py","tools/portable_product_prepare_exam.py",
        "tools/portable_product_reference_agent.py","docs/windows-portable-product.md",
        builder.PRODUCT_PLAN,builder.PRODUCT_BOARD,
    )
    for name in relative:
        p=root/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(name.encode())
    client=vendor/"marketworld/scenarios/product_client.py"
    client.parent.mkdir(parents=True)
    client.write_bytes(b"stdlib fixture")
    manifest={"reference_agent_sha256":"a"*64,"known_demo_plan_sha256":"b"*64}
    buf=io.BytesIO()
    legacy={"Start.cmd":b"original start","Batch.cmd":b"original batch",
            "ControlServer.cmd":b"original control"}
    with ZipFile(buf,"w") as z:
        for name,value in legacy.items():
            z.writestr(name,value)
        builder.write_product_bundle(z,root,vendor,manifest)
    with ZipFile(buf) as z:
        assert z.testzip() is None
        for name,value in legacy.items():
            assert z.read(name)==value
        assert set(z.namelist())==set(legacy)|{
            "ProductClient.cmd","ProductBoard.cmd","ProductSource.cmd","ProductSession.cmd",
            "ProductPrepareExam.cmd","PRODUCT-SOURCE.json","portable_product_session.py",
            "portable_product_prepare_exam.py","PRODUCT.md","clients/product_client.py",
            "clients/reference_agent.py","operator-only/known-exam-plan.json",
            "operator-only/demo-entrants.json","operator-only/demo-invocations.json",
            "examples/public-research-board.json",
        }
        assert z.read("clients/product_client.py")==client.read_bytes()
        assert json.loads(z.read("PRODUCT-SOURCE.json"))==manifest


def test_frozen_host_subtree_and_package_child_distinct(tmp_path):
    root=tmp_path/"repo"
    root.mkdir()

    def git(*args):
        return subprocess.check_output(
            ["git","-c","user.name=Tester","-c","user.email=test@example.invalid",
             *args],cwd=root,
        ).decode().strip()

    git("init")
    src=root/"src/marketworld/module.py"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"value = 1\n")
    (root/"pyproject.toml").write_text("[project]\nname=\"fixture\"\n",encoding="utf-8")
    git("add",".")
    git("commit","-m","host")
    host=git("rev-parse","HEAD")
    (root/"package.txt").write_text("delivery",encoding="utf-8")
    git("add",".")
    git("commit","-m","packaging only")
    identity=builder.product_checkout(root,host)
    assert identity["host_source_commit"]==host
    assert identity["package_source_commit"]==git("rev-parse","HEAD")!=host
    assert identity["host_package_tree"]==git("rev-parse","HEAD:src/marketworld")
    assert builder._exact_checkout_bytes(root,host,"src/marketworld/module.py")==b"value = 1\n"
    src.write_bytes(b"value = 1\r\n")
    with pytest.raises(ValueError,match="source bytes differ"):
        builder._exact_checkout_bytes(root,host,"src/marketworld/module.py")
    src.write_bytes(b"value = 2\n")
    git("add",".")
    git("commit","-m","changed host")
    with pytest.raises(ValueError,match="changed the frozen host"):
        builder.product_checkout(root,host)


def test_paced_launchers_are_additive(tmp_path):
    root=tmp_path/"root"
    vendor=tmp_path/"vendor"
    relative=(
        "tools/portable_product_session.py","tools/portable_product_prepare_exam.py",
        "tools/portable_product_reference_agent.py","docs/windows-portable-product.md",
        "docs/research/paced-installed-product.md",builder.PRODUCT_PLAN,builder.PRODUCT_BOARD,
    )
    for name in relative:
        p=root/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_bytes(name.encode())
    client=vendor/"marketworld/scenarios/product_client.py"
    client.parent.mkdir(parents=True)
    client.write_bytes(b"stdlib fixture")
    manifest={"reference_agent_sha256":"a"*64,"known_demo_plan_sha256":"b"*64}
    old=io.BytesIO()
    new=io.BytesIO()
    with ZipFile(old,"w") as z:
        builder.write_product_bundle(z,root,vendor,manifest)
    with ZipFile(new,"w") as z:
        builder.write_product_bundle(
            z,root,vendor,{**manifest,"paced_source_attestation":{"commitment":"c"*64}},
        )
    with ZipFile(old) as a, ZipFile(new) as b:
        assert set(b.namelist())-set(a.namelist())=={
            "ProductPacedSession.cmd","ProductPacedClient.cmd","PACED-PRODUCT.md",
        }
        for name in a.namelist():
            if name!="PRODUCT-SOURCE.json":
                assert a.read(name)==b.read(name)
        for name,module in builder.PACED_PRODUCT_MODULES.items():
            assert b.read(name+".cmd")==builder.product_launcher(module)

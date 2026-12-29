"""Build the separate exact, offline trusted-owner endogenous Windows runtime.

This deliberately packages retained source/wheel/dependency artifacts only,
never the prospective frozen experiment inputs or any host evidence.
Legacy portable runtime remains separate so its optional lz4/native features
cannot pollute the exact 20-distribution admission.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any
from zipfile import ZipFile

FINAL_HOST_COMMIT = "2d1b98c4c33e10dd36eae12406fc0207dd77ea10"
FINAL_HOST_TREE = "45ca96ce07317fed2455ac56f73234b463af8368"
RUNTIME_LOCK_SHA256 = "e71afbb5bab082075688fc431eed842754dd49a8b94c2ce3146357d0fa2ad0af"
RUNTIME_WHEEL_COUNT = 20
MAX_BUNDLE_BYTES = 128 * 1024**2
MAX_EXPANDED_BYTES = 256 * 1024**2


def need(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def file_sha(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def exact_runtime_artifacts(bundle: Path, expected_zip_sha256: str, root: Path) -> dict[str, Any]:
    """Verify the complete donor manifest, copy only static exact runtime inputs.

    The input is a successfully independently read-back native source freeze,
    not user-supplied executable market artifacts. No private frozen-local
    record, policy, bearer, database, or evidence is copied.
    """
    need(re.fullmatch(r"[0-9a-f]{64}", expected_zip_sha256), "exact donor ZIP SHA required")
    need(bundle.is_file() and not bundle.is_symlink() and bundle.stat().st_size <= MAX_BUNDLE_BYTES,
         "donor bundle absent or exceeds bound")
    need(file_sha(bundle) == expected_zip_sha256, "donor ZIP SHA differs")
    root.mkdir()
    with ZipFile(bundle) as z:
        need(sum(i.file_size for i in z.infolist()) <= MAX_EXPANDED_BYTES,
             "donor ZIP expansion exceeds bound")
        names: set[str] = set()
        folded: set[str] = set()
        for info in z.infolist():
            name = info.filename.rstrip("/")
            p = PurePosixPath(name)
            need(bool(name) and not p.is_absolute() and ".." not in p.parts and
                 p.as_posix() == name and "\\" not in info.orig_filename and
                 ":" not in name and info.orig_filename == info.filename and
                 not stat.S_ISLNK(info.external_attr >> 16) and
                 name.casefold() not in folded and
                 all(not part.endswith((" ", ".")) for part in p.parts),
                 "unsafe donor ZIP member")
            folded.add(name.casefold())
            if not info.is_dir():
                names.add(name)
        need(z.testzip() is None, "donor ZIP CRC differs")
        manifest_raw = z.read("freeze-manifest.json")
        manifest = json.loads(manifest_raw)
        need(type(manifest) is dict and type(manifest.get("files")) is dict,
             "donor manifest invalid")
        records = manifest["files"]
        need(names == set(records) | {"freeze-manifest.json"}, "donor manifest file set differs")
        for name, item in records.items():
            raw = z.read(name)
            need(type(item) is dict and set(item) == {"bytes", "sha256"}
                 and len(raw) == item["bytes"] and sha(raw) == item["sha256"],
                 "donor manifest bytes differ")
        expected = json.loads(z.read("expected-artifacts.json"))
        need(set(expected) == {"source_commit", "source_tree", "source_zip_sha256",
                               "host_wheel_sha256", "runtime_hash_lock_sha256"}
             and expected["source_commit"] == FINAL_HOST_COMMIT
             and expected["source_tree"] == FINAL_HOST_TREE
             and expected["runtime_hash_lock_sha256"] == RUNTIME_LOCK_SHA256,
             "donor source is not the exact validated final host")
        host = sorted(n for n in names if n.startswith("host/") and n.endswith(".whl"))
        deps = sorted(n for n in names if n.startswith("wheelhouse/") and n.endswith(".whl"))
        need(len(host) == 1 and len(deps) == RUNTIME_WHEEL_COUNT and
             all(len(PurePosixPath(n).parts) == 2 for n in host + deps),
             "donor host/runtime wheel count differs")
        static = ["expected-artifacts.json", "source.zip", "runtime-win-cp312-hashes.txt", *host, *deps]
        for name in static:
            dst = root / Path(name)
            dst.parent.mkdir(parents=True, exist_ok=True)
            with dst.open("xb") as stream:
                stream.write(z.read(name))
        need(file_sha(root / "source.zip") == expected["source_zip_sha256"]
             and file_sha(root / host[0]) == expected["host_wheel_sha256"]
             and file_sha(root / "runtime-win-cp312-hashes.txt") == RUNTIME_LOCK_SHA256,
             "copied static runtime bytes differ")
        pre = json.loads(z.read("safe-preimport.json"))
        closure = json.loads(z.read("safe-dependency-closure.json"))
        need(pre["all_raw_package_files_equal"] is True and pre["package_files_checked"] == 309
             and closure["runtime_dependency_count"] == RUNTIME_WHEEL_COUNT
             and closure["all_active_requirements_satisfied"] is True,
             "donor native static source/dependency proof differs")
    need(file_sha(bundle) == expected_zip_sha256, "donor changed during staging")
    return {
        "donor_zip_sha256": expected_zip_sha256,
        "donor_manifest_sha256": sha(manifest_raw),
        "expected": expected,
        "host_wheel": host[0],
        "runtime_wheels": RUNTIME_WHEEL_COUNT,
        "static_files_sha256": {n: file_sha(root / n) for n in static},
    }


def install_exact_runtime(artifacts: Path, runtime: Path) -> dict[str, Any]:
    """Install at build time only; embedded user executable never invokes pip."""
    need(os.name == "nt" and sys.version_info[:3] == (3, 12, 10)
         and sys.implementation.name == "cpython"
         and platform.machine().lower() in ("amd64", "x86_64"),
         "exact runtime build requires native Windows x64 CPython3.12.10")
    runtime.mkdir()
    vendor = runtime / "packages"
    host, = (artifacts / "host").glob("*.whl")
    subprocess.run([
        sys.executable, "-m", "pip", "install", "--require-hashes", "--no-deps", "--no-index",
        "--no-compile", "--target", str(vendor), "--find-links", str(artifacts / "wheelhouse"),
        "-r", str(artifacts / "runtime-win-cp312-hashes.txt"),
    ], check=True)
    subprocess.run([
        sys.executable, "-m", "pip", "install", "--no-index", "--no-deps",
        "--no-compile", "--target", str(vendor), str(host),
    ], check=True)
    base = Path(sys.base_prefix)
    for name in ("python.exe", "python3.dll", "python312.dll", "LICENSE.txt"):
        shutil.copy2(base / name, runtime / name)
    for path in base.glob("vcruntime*.dll"):
        shutil.copy2(path, runtime / path.name)
    for name in ("DLLs", "Lib"):
        source = base / name
        for path in source.rglob("*"):
            relative = path.relative_to(source)
            if relative.parts[0] in {"site-packages", "bin", "test", "idlelib", "tkinter"}:
                continue
            if "__pycache__" in relative.parts or not path.is_file():
                continue
            if path.suffix in {".pyc", ".pdb"} or (name == "DLLs" and path.name.startswith("_test")):
                continue
            dst = runtime / name / relative
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dst)
    # Exact isolated interpreter: no system site-packages or legacy lz4 extras.
    (runtime / "python312._pth").write_bytes(b".\nDLLs\nLib\npackages\n")
    probe = (
        "import sys,json,dataclasses,hashlib;from pathlib import Path;"
        "from marketworld.scenarios.runtime_source_lock_v1 import "
        "ExpectedRuntimeArtifactsV1,RuntimeArtifactsV1,build_runtime_source_lock_v1,"
        "verify_runtime_source_lock_v1;"
        "a=Path(sys.argv[1]);e=ExpectedRuntimeArtifactsV1(**json.loads((a/'expected-artifacts.json').read_bytes()));"
        "w,=(a/'host').glob('*.whl');r=RuntimeArtifactsV1(a/'source.zip',w,a/'wheelhouse',a/'runtime-win-cp312-hashes.txt');"
        "lock=build_runtime_source_lock_v1(r,e,tooling_metadata_only=());"
        "v=verify_runtime_source_lock_v1(lock,hashlib.sha256(lock).hexdigest(),artifacts=r,expected_artifacts=e);"
        "print(json.dumps(dataclasses.asdict(v)))"
    )
    out = subprocess.check_output([
        str(runtime / "python.exe"), "-I", "-B", "-X", "utf8", "-c", probe, str(artifacts),
    ], text=True, encoding="utf-8")
    report = json.loads(out)
    need(report["runtime_wheels_checked"] == RUNTIME_WHEEL_COUNT
         and report["source_commit"] == FINAL_HOST_COMMIT
         and report["source_tree"] == FINAL_HOST_TREE,
         "embedded runtime self-verification differs")
    return report


def add_runtime_members(archive: ZipFile, runtime: Path, artifacts: Path,
                        static: dict[str, Any], report: dict[str, Any]) -> None:
    """Write exact embedded runtime and static retained files, no private session."""
    for source, prefix in ((runtime, "endogenous-runtime"), (artifacts, "endogenous-artifacts")):
        for path in sorted(source.rglob("*")):
            if path.is_file():
                relative = path.relative_to(source)
                need(not path.is_symlink() and "__pycache__" not in relative.parts
                     and path.suffix != ".pyc", "unapproved runtime file")
                archive.write(path, f"{prefix}/{relative.as_posix()}")
    archive.writestr("ENDOGENOUS-RUNTIME.json", canonical({
        "schema": "marketworld-windows-endogenous-runtime-v1",
        **static, "embedded_runtime_verification": report,
        "trusted_owner_local_only": True, "ranking_eligible": False, "score_eligible": False,
    }) + b"\n")

# Only explicit audited code files are distributable (never recursive arbitrary
# project files). New owner-local runner and gateway remain outside host wheel.
OPERATOR_CODE_FILES = (
    "operator_local_product.py", "owner_agent_gateway.py", "owner_agent_example.py",
    "local_launch.py", "participant_client.py", "prior_preview_session.py.txt",
    "prior_native_driver.py", "endogenous_local_participant_sdk_v1.py",
    "base_bound_admission_sdk.py.txt", "verify_local_selector_parity_v1.py",
    "template-stimulus.json", "policy-HOLD.py", "policy-A.py", "policy-B.py",
    "policy-RANDOM.py", "external-verifier/verify_endogenous_local_external_v1.py",
    "external-verifier/endogenous_participant_actor_replay_v1.py",
    "external-verifier/endogenous_actor_replay_v1.py",
    "external-verifier/verify_bound_external_v3.py",
)


def endogenous_launcher(command: str = "") -> bytes:
    need(command in ("", "prepare", "run", "example-manifest"), "unknown owner-local launcher command")
    suffix = f" {command}" if command else ""
    return (
        '@echo off\r\nsetlocal DisableDelayedExpansion\r\n'
        '"%~dp0endogenous-runtime\\python.exe" -I -B -X utf8 '
        '"%~dp0endogenous\\operator_local_product.py"' + suffix + ' %*\r\n'
        'exit /b %errorlevel%\r\n'
    ).encode("ascii")


def add_operator_members(archive: ZipFile, root: Path) -> None:
    """Hash exact packaging checkout code and expose separate Windows commands."""
    code = root / "tools" / "endogenous_product"
    entries = {}
    for name in OPERATOR_CODE_FILES:
        path = code / name
        need(path.is_file() and not path.is_symlink(), "required owner-local code missing")
        raw = path.read_bytes()
        exact = subprocess.check_output(
            ["git", "show", "HEAD:tools/endogenous_product/" + name], cwd=root,
        )
        need(raw == exact, "owner-local code differs from committed bytes")
        entries[name] = sha(raw)
        archive.writestr("endogenous/" + name, raw)
    need(entries["endogenous_local_participant_sdk_v1.py"] ==
         "f01cb96dc85588888260f3b7820bf23480ec46870e0f362e19b483f94bb1a9c8",
         "validated participant SDK differs")
    primary = {name.split("/", 1)[1]: value for name, value in entries.items()
               if name.startswith("external-verifier/")}
    need(sha(canonical(primary)) ==
         "6765c364ebae6dfe4c8155383431f174394b9c5d32590522fa2bedced118c19e",
         "validated primary verifier bundle differs")
    need(entries["verify_local_selector_parity_v1.py"] ==
         "40dfbd75577737485e908927992a467eadee6b1b2ca14378decf7d5d3d674296",
         "validated selector verifier differs")
    archive.writestr("ENDOGENOUS-CODE.json", canonical({
        "schema": "marketworld-windows-endogenous-operator-code-v1",
        "files": entries,
        "source_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=root, text=True,
        ).strip(),
        "trusted_owner_local_only": True, "ranking_eligible": False,
        "score_eligible": False,
    }) + b"\n")
    archive.writestr("ProductEndogenous.cmd", endogenous_launcher())
    archive.writestr("ProductEndogenousPrepare.cmd", endogenous_launcher("prepare"))
    archive.writestr("ProductEndogenousSession.cmd", endogenous_launcher("run"))
    archive.writestr("ProductEndogenousManifest.cmd", endogenous_launcher("example-manifest"))
    doc = root / "docs" / "windows-endogenous-product.md"
    need(doc.is_file(), "owner-local product instructions missing")
    archive.write(doc, "ENDOGENOUS-PRODUCT.md")

"""Build an isolated Windows ZIP from a clean CPython installation and project wheel."""

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from email.parser import BytesParser
from pathlib import Path, PurePosixPath
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


NATIVE_WHEEL_NAME = "marketworld_block_kernel-0.4.1-cp312-abi3-win_amd64.whl"
NATIVE_DIST_INFO = "marketworld_block_kernel-0.4.1.dist-info"
NATIVE_ABI = {
    "WIRE_VERSION": 1,
    "BLOCK_API": 2,
    "COMPACT_HEX_API": 1,
    "COMPACT_HEX_ENCODE_API": 1,
}


def stage_native_wheel(
    source: Path, expected_sha256: str, directory: Path,
) -> tuple[Path, dict[str, Any]]:
    """Copy and verify exact ABI3 wheel before any installer can execute it."""
    if source.name != NATIVE_WHEEL_NAME or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha256):
        raise ValueError("expected exact x64 CPython 3.12 abi3 wheel and SHA256")
    directory.mkdir()
    copied = directory / NATIVE_WHEEL_NAME
    if not source.is_file() or source.stat().st_size > 64 * 1024**2:
        raise ValueError("native wheel is missing or too large")
    shutil.copyfile(source, copied)
    with copied.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if digest != expected_sha256.lower():
        raise ValueError("native wheel SHA256 mismatch")
    extensions: dict[str, str] = {}
    with ZipFile(copied) as wheel:
        if sum(member.file_size for member in wheel.infolist()) > 128 * 1024**2:
            raise ValueError("native wheel expands beyond supported bound")
        files = set()
        for member in wheel.infolist():
            path = PurePosixPath(member.filename)
            if (
                member.orig_filename != member.filename
                or path.is_absolute() or ".." in path.parts or "\\" in member.orig_filename
                or ":" in member.filename or not path.parts
                or stat.S_ISLNK(member.external_attr >> 16)
                or path.as_posix().casefold() in files
                or member.filename.rstrip("/") != path.as_posix()
                or any(part.endswith((" ", ".")) for part in path.parts)
            ):
                raise ValueError("unsafe native wheel member")
            files.add(path.as_posix().casefold())
            if (
                path.parts[0] not in {"marketworld_block_kernel", NATIVE_DIST_INFO}
                and path.as_posix() not in {
                    "marketworld_block_kernel.pyd", "marketworld_block_kernel.abi3.pyd",
                }
            ):
                raise ValueError("unexpected native wheel top-level member")
            if not member.is_dir() and path.suffix == ".pyd":
                if path.parts[0] == NATIVE_DIST_INFO:
                    raise ValueError("unexpected native wheel extension path")
                extensions[path.as_posix()] = hashlib.sha256(wheel.read(member)).hexdigest()
        metadata = BytesParser().parsebytes(wheel.read(f"{NATIVE_DIST_INFO}/METADATA"))
        wheel_metadata = BytesParser().parsebytes(wheel.read(f"{NATIVE_DIST_INFO}/WHEEL"))
        if (
            metadata["Name"] != "marketworld-block-kernel" or metadata["Version"] != "0.4.1"
            or wheel_metadata.get_all("Tag") != ["cp312-abi3-win_amd64"]
            or len(extensions) != 1
            or f"{NATIVE_DIST_INFO}/record" not in files
        ):
            raise ValueError("native wheel metadata or extension differs")
    return copied, {
        "filename": copied.name, "sha256": digest, "distribution": "marketworld-block-kernel",
        "version": "0.4.1", "tag": "cp312-abi3-win_amd64", "abi": NATIVE_ABI,
        "extensions": extensions, "block_backend": "rust", "locator_backend": "python",
    }



PRODUCT_SCHEMA = "marketworld-portable-product-source-v1"
PRODUCT_MODULES = {
    "ProductClient": "product_client",
    "ProductBoard": "run_product_board",
    "ProductSource": "exam_launch",
}
PACED_PRODUCT_MODULES = {
    "ProductPacedSession": "paced_http_full_runtime",
    "ProductPacedClient": "paced_http_client",
}
PACED_PRODUCT_SOURCE = (
    "paced_http_full_runtime.py",
    "paced_http_full_plan.py",
    "paced_http_full_research.py",
    "paced_http_product.py",
    "paced_http_client.py",
    "paced_http_research.py",
    "fixtures/exam_stimulus_known_demo.json",
)
PRODUCT_PLAN = "tools/exam_stimulus_known_demo.json"
PRODUCT_BOARD = "docs/research/exam-cohort-demo-linux-board.json"
PACED_BOARD = "docs/research/paced-functional-windows-board.json"
PACED_BOARD_SHA = "56ce71d00e603908f87b311de093341f6c79eddbf61e556c18418aa8fe27b86b"


def _git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=root)


def product_checkout(root: Path, host_commit: str) -> dict[str, str]:
    """Packaging revision is distinct from the frozen, unmodified host source."""
    commit = _git(root, "rev-parse", "HEAD").decode().strip()
    tree = _git(root, "rev-parse", "HEAD^{tree}").decode().strip()
    if (
        not re.fullmatch(r"[0-9a-f]{40}", commit)
        or not re.fullmatch(r"[0-9a-f]{40}", tree)
        or not re.fullmatch(r"[0-9a-f]{40}", host_commit)
        or _git(root, "status", "--porcelain", "--untracked-files=all")
    ):
        raise ValueError("product portable build requires clean exact Git source")
    subprocess.run(
        ["git", "merge-base", "--is-ancestor", host_commit, commit], cwd=root, check=True,
    )
    host_tree = _git(root, "rev-parse", f"{host_commit}^{{tree}}").decode().strip()
    host_package = _git(root, "rev-parse", f"{host_commit}:src/marketworld").decode().strip()
    packaged = _git(root, "rev-parse", "HEAD:src/marketworld").decode().strip()
    host_pyproject = _git(root, "rev-parse", f"{host_commit}:pyproject.toml").decode().strip()
    packaged_pyproject = _git(root, "rev-parse", "HEAD:pyproject.toml").decode().strip()
    if (
        host_package != packaged or not re.fullmatch(r"[0-9a-f]{40}", host_package)
        or host_pyproject != packaged_pyproject
    ):
        raise ValueError("packaging child changed the frozen host package source tree")
    return {
        "host_source_commit": host_commit, "host_source_tree": host_tree,
        "host_package_tree": host_package, "host_pyproject_blob": host_pyproject,
        "package_source_commit": commit, "package_source_tree": tree,
    }


def _exact_checkout_bytes(root: Path, commit: str, relative: str) -> bytes:
    data = (root / relative).read_bytes()
    if _git(root, "show", f"{commit}:{relative}") != data:
        raise ValueError(f"product source bytes differ from exact Git object: {relative}")
    return data



def product_demo_commitments(
    agent_sha: str, plan_sha: str,
) -> tuple[bytes, bytes]:
    """Two known demo policies; runtime URL/token and approved launch SHA are placeholders."""
    entries = []
    descriptors = []
    for policy in ("hold", "one-buy"):
        invocation = {
            "schema": "marketworld-portable-reference-invocation-v1",
            "program": "clients/reference_agent.py",
            "artifact_sha256": agent_sha,
            "argv": [
                "<LOOPBACK_URL>", "--policy", policy, "--expected-plan-sha", plan_sha,
                "--expected-launch-sha", "<APPROVED_LAUNCH_SHA>",
            ],
            "credential_environment": "MW_PRODUCT_ENTRANT_TOKEN",
        }
        canonical_invocation = json.dumps(
            invocation, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode()
        entries.append({
            "solver_id": "portable-" + policy,
            "artifact_sha256": agent_sha,
            "invocation_sha256": hashlib.sha256(canonical_invocation).hexdigest(),
        })
        descriptors.append({"solver_id": "portable-" + policy, "invocation": invocation})
    return (
        (json.dumps(entries, sort_keys=True, separators=(",", ":")) + "\n").encode(),
        (json.dumps(descriptors, sort_keys=True, separators=(",", ":")) + "\n").encode(),
    )


def product_source_manifest(
    root: Path, vendor: Path, wheel: Path, identity: dict[str, str],
) -> dict[str, Any]:
    """Attest actual installed source map, not a nominal package version."""
    if product_checkout(root, identity["host_source_commit"]) != identity:
        raise ValueError("product source revision changed during build")
    probe = (
        "import json,sys; sys.path.insert(0,sys.argv[1]); "
        "from marketworld.scenarios.exam_launch import host_source_files,digest; "
        "s=host_source_files(); "
        "print(json.dumps({'source_file_sha256':s,'host_source_sha256':digest(s)}))"
    )
    reported = json.loads(subprocess.check_output(
        [sys.executable, "-IB", "-X", "utf8", "-c", probe, str(vendor)],
    ))
    files = reported["source_file_sha256"]
    if not isinstance(files, dict) or not files:
        raise ValueError("product installed source map missing")
    commit = identity["host_source_commit"]
    for name, digest in files.items():
        p = PurePosixPath(name)
        if (
            not p.parts or p.is_absolute() or ".." in p.parts
            or "\\" in name or ":" in name or p.as_posix() != name
            or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)
        ):
            raise ValueError("invalid product installed source map entry")
        relative = f"src/marketworld/{name}"
        data = _exact_checkout_bytes(root, commit, relative)
        installed = (vendor / "marketworld" / name).read_bytes()
        if installed != data or hashlib.sha256(installed).hexdigest() != digest:
            raise ValueError(f"product installed source mismatch: {name}")
    raw = json.dumps(files, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    if hashlib.sha256(raw).hexdigest() != reported["host_source_sha256"]:
        raise ValueError("product source map digest differs")
    for name in ("scenarios/run_product_board.py", "scenarios/product_client.py", "doctor.py"):
        expected = _exact_checkout_bytes(root, commit, f"src/marketworld/{name}")
        if (vendor / "marketworld" / name).read_bytes() != expected:
            raise ValueError(f"product auxiliary source mismatch: {name}")
    with wheel.open("rb") as stream:
        wheel_sha = hashlib.file_digest(stream, "sha256").hexdigest()
    package_commit = identity["package_source_commit"]
    plan_sha = hashlib.sha256(
        _exact_checkout_bytes(root, package_commit, PRODUCT_PLAN),
    ).hexdigest()
    reference_sha = hashlib.sha256(
        _exact_checkout_bytes(root, package_commit, "tools/portable_product_reference_agent.py"),
    ).hexdigest()
    demo_entrants, demo_invocations = product_demo_commitments(reference_sha, plan_sha)
    board_raw = _exact_checkout_bytes(root, package_commit, PRODUCT_BOARD)
    board_canonical = json.dumps(
        json.loads(board_raw), sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()
    result = {
        "schema": PRODUCT_SCHEMA,
        **identity,
        "host_source_sha256": reported["host_source_sha256"],
        "source_file_sha256": files,
        "project_wheel_sha256": wheel_sha,
        "doctor_source_sha256": hashlib.sha256(
            _exact_checkout_bytes(root, commit, "src/marketworld/doctor.py"),
        ).hexdigest(),
        "known_demo_plan_sha256": plan_sha,
        "reference_agent_sha256": reference_sha,
        "demo_entrants_sha256": hashlib.sha256(demo_entrants).hexdigest(),
        "demo_invocations_sha256": hashlib.sha256(demo_invocations).hexdigest(),
        "example_public_board_sha256": hashlib.sha256(board_canonical).hexdigest(),
        "example_public_board_file_sha256": hashlib.sha256(board_raw).hexdigest(),
        "ranking_eligible": False,
    }
    if (vendor / "marketworld/scenarios/paced_http_full_runtime.py").is_file():
        paced_files = {}
        for name in PACED_PRODUCT_SOURCE:
            installed = (vendor / "marketworld/scenarios" / name).read_bytes()
            expected = _exact_checkout_bytes(root, commit, f"src/marketworld/scenarios/{name}")
            if installed != expected:
                raise ValueError(f"paced installed source mismatch: {name}")
            paced_files[name] = hashlib.sha256(installed).hexdigest()
        result["paced_source_attestation"] = {
            "module_sha256": paced_files,
            "commitment": hashlib.sha256(json.dumps(
                paced_files, sort_keys=True, separators=(",", ":"), allow_nan=False,
            ).encode()).hexdigest(),
        }
        result["paced_fixture_sha256"] = paced_files["fixtures/exam_stimulus_known_demo.json"]
        paced_raw = _exact_checkout_bytes(root, package_commit, PACED_BOARD)
        verified, board_meta = approved_product_board(vendor, root / PACED_BOARD, PACED_BOARD_SHA)
        if verified != paced_raw:
            raise ValueError("paced board raw publication differs")
        result["paced_board_sha256"] = board_meta["current_engineering_board_sha256"]
        result["paced_board_file_sha256"] = board_meta["current_engineering_board_file_sha256"]
    return result


def approved_product_board(
    vendor: Path, path: Path, expected: str,
) -> tuple[bytes, dict[str, str]]:
    """An explicitly approved public publication only; never package raw run storage."""
    if not re.fullmatch(r"[0-9a-f]{64}", expected) or not path.is_file() or path.is_symlink():
        raise ValueError("exact approved regular public-board publication required")
    with path.open("rb") as f:
        raw = f.read(2 * 1024**2 + 1)
    if len(raw) > 2 * 1024**2:
        raise ValueError("public board publication too large")
    probe = (
        "import json,sys; from pathlib import Path; sys.path.insert(0,sys.argv[1]); "
        "from marketworld.evaluation.exam_registry_research import open_public_board; "
        "print(json.dumps(open_public_board(Path(sys.argv[2]),sys.argv[3])))"
    )
    validated = json.loads(subprocess.check_output(
        [sys.executable, "-IB", "-X", "utf8", "-c", probe, str(vendor), str(path), expected],
    ))
    canonical_board = json.dumps(
        validated, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode()
    with path.open("rb") as f:
        unchanged = f.read(2 * 1024**2 + 1) == raw
    if (
        json.loads(raw) != validated
        or hashlib.sha256(canonical_board).hexdigest() != expected
        or not unchanged
    ):
        raise ValueError("approved public board changed during verification")
    return raw, {
        "current_engineering_board_sha256": expected,
        "current_engineering_board_file_sha256": hashlib.sha256(raw).hexdigest(),
    }


def product_launcher(module: str) -> bytes:
    return (
        '@echo off\r\nsetlocal DisableDelayedExpansion\r\n'
        f'"%~dp0runtime\\python.exe" -IB -X utf8 -m marketworld.scenarios.{module} %*\r\n'
        'exit /b %errorlevel%\r\n'
    ).encode("ascii")


def product_script_launcher(script: str, *, pause_default: bool = False) -> bytes:
    return (
        '@echo off\r\nsetlocal DisableDelayedExpansion\r\n'
        f'"%~dp0runtime\\python.exe" -IB -X utf8 "%~dp0{script}" %*\r\n'
        'set "rc=%errorlevel%"\r\n'
        + ('if "%~1"=="" pause\r\n' if pause_default else "")
        + 'exit /b %rc%\r\n'
    ).encode("ascii")


def write_product_bundle(
    archive: ZipFile, root: Path, vendor: Path, manifest: dict[str, Any],
    current_board: bytes | None = None,
) -> None:
    """Only additional product members; old launchers remain unchanged."""
    for name, module in PRODUCT_MODULES.items():
        archive.writestr(name + ".cmd", product_launcher(module))
    archive.writestr(
        "ProductSession.cmd",
        product_script_launcher("portable_product_session.py", pause_default=True),
    )
    archive.writestr(
        "ProductPrepareExam.cmd", product_script_launcher("portable_product_prepare_exam.py"),
    )
    archive.writestr(
        "PRODUCT-SOURCE.json",
        json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n",
    )
    archive.write(root / "tools/portable_product_session.py", "portable_product_session.py")
    archive.write(
        root / "tools/portable_product_prepare_exam.py", "portable_product_prepare_exam.py",
    )
    archive.write(root / "docs/windows-portable-product.md", "PRODUCT.md")
    archive.write(vendor / "marketworld/scenarios/product_client.py", "clients/product_client.py")
    archive.write(root / "tools/portable_product_reference_agent.py", "clients/reference_agent.py")
    archive.write(root / PRODUCT_PLAN, "operator-only/known-exam-plan.json")
    entrants, invocations = product_demo_commitments(
        manifest["reference_agent_sha256"], manifest["known_demo_plan_sha256"],
    )
    archive.writestr("operator-only/demo-entrants.json", entrants)
    archive.writestr("operator-only/demo-invocations.json", invocations)
    archive.write(root / PRODUCT_BOARD, "examples/public-research-board.json")
    if "paced_source_attestation" in manifest:
        for name, module in PACED_PRODUCT_MODULES.items():
            archive.writestr(name + ".cmd", product_launcher(module))
        archive.writestr(
            "PACED-PRODUCT.md",
            (root / "docs/research/paced-installed-product.md").read_bytes() +
            b"\n## Portable Windows entry points\n\n"
            b"From the extracted folder, use PowerShell:\n\n"
            b"```powershell\n"
            b".\\ProductPacedSession.cmd .\\paced-run --profile v2-scripted\n"
            b".\\ProductPacedClient.cmd $base contract\n"
            b"```\n\n"
            b"The existing ProductSession.cmd, Start.cmd, Batch.cmd and ControlServer.cmd "
            b"remain available. The paced session uses the embedded runtime and requires "
            b"a new output directory; it does not require system Python. Share only the "
            b"scoped URL/token with the independent agent. Operator logs and raw DB "
            b"are private. The packaged current engineering board is the prior 180-window "
            b"scripted S cohort, not a paced leaderboard. The separate "
            b"examples/paced-functional-board.json is the verified functional V1/V2 board, "
            b"not a comparative rank.\n",
        )
    if "paced_board_sha256" in manifest:
        data = (root / PACED_BOARD).read_bytes()
        if hashlib.sha256(data).hexdigest() != manifest["paced_board_file_sha256"]:
            raise ValueError("paced board raw publication differs")
        archive.writestr("examples/paced-functional-board.json", data)
    if current_board is not None:
        if (
            hashlib.sha256(current_board).hexdigest()
            != manifest["current_engineering_board_file_sha256"]
        ):
            raise ValueError("approved board bytes differ")
        archive.writestr("examples/current-engineering-board.json", current_board)


def build(
    output: Path, offline: bool, *,
    native_wheel: Path | None = None, native_wheel_sha256: str | None = None,
    include_product: bool = False, product_host_source: str | None = None,
    product_board: Path | None = None, product_board_sha256: str | None = None,
    exact_endogenous_bundle: Path | None = None, exact_endogenous_bundle_sha256: str | None = None,
) -> None:
    if (native_wheel is None) != (native_wheel_sha256 is None):
        raise ValueError("--native-wheel and --native-wheel-sha256 must be supplied together")
    if include_product != (product_host_source is not None):
        raise ValueError("--include-product requires exact --product-host-source SHA")
    if (product_board is None) != (product_board_sha256 is None) or (
        product_board is not None and not include_product
    ):
        raise ValueError("approved product board path and canonical SHA require product option")
    if (exact_endogenous_bundle is None) != (exact_endogenous_bundle_sha256 is None) or (
        exact_endogenous_bundle is not None and not include_product
    ):
        raise ValueError("exact endogenous runtime requires --include-product and donor ZIP/SHA")
    if os.name != "nt" or sys.implementation.name != "cpython":
        raise RuntimeError("build on Windows with a clean CPython installation")
    if include_product and (
        sys.version_info[:2] != (3, 12) or platform.machine().lower() not in ("amd64", "x86_64")
    ):
        raise RuntimeError("product portable package requires Windows x64 Python 3.12")
    product_identity = (
        product_checkout(ROOT, product_host_source) if product_host_source is not None else None
    )
    base = Path(sys.base_prefix)
    version = f"python{sys.version_info.major}{sys.version_info.minor}"
    uv = ["uv"] + (["--offline"] if offline else [])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        native_input = None
        native_manifest = None
        if native_wheel is not None:
            assert native_wheel_sha256 is not None
            if version != "python312" or platform.machine().lower() not in ("amd64", "x86_64"):
                raise RuntimeError("native portable package requires Windows x64 Python 3.12")
            native_input, native_manifest = stage_native_wheel(
                native_wheel, native_wheel_sha256, temp / "native-wheel",
            )
        exact_static = exact_report = None
        exact_artifacts = exact_runtime = None
        vendor = temp / "vendor"
        if exact_endogenous_bundle is not None:
            # Only the exact source/wheel/dependency artifacts from an independently
            # verified native freeze are copied, never its market/entrant material.
            from endogenous_portable_bundle import (
                FINAL_HOST_COMMIT, exact_runtime_artifacts, install_exact_runtime,
            )
            if product_host_source != FINAL_HOST_COMMIT or sys.version_info[:3] != (3, 12, 10):
                raise ValueError("exact final host and CPython3.12.10 required")
            assert exact_endogenous_bundle_sha256 is not None
            exact_artifacts = temp / "endogenous-artifacts"
            exact_runtime = temp / "endogenous-runtime"
            exact_static = exact_runtime_artifacts(
                exact_endogenous_bundle, exact_endogenous_bundle_sha256, exact_artifacts,
            )
            exact_report = install_exact_runtime(exact_artifacts, exact_runtime)
            wheel = exact_artifacts / exact_static["host_wheel"]
            # Keep PR56 legacy storage-next optional capability separate from
            # the exact distribution set. Both use the same host wheel bytes.
            shutil.copytree(exact_runtime / "packages", vendor)
            subprocess.run([
                *uv, "pip", "install", "--target", str(vendor), "--link-mode", "copy",
                "--only-binary", ":all:", "--no-deps", "--python", sys.executable,
                "lz4==4.4.5",
            ], check=True)
        else:
            wheel_dir = temp / "wheel"
            subprocess.run(
                [*uv, "build", "--wheel", "--out-dir", str(wheel_dir)], cwd=ROOT, check=True,
            )
            wheel, = wheel_dir.glob("marketworld-*.whl")
            subprocess.run([
                *uv, "pip", "install", "--target", str(vendor), "--link-mode", "copy",
                "--only-binary", ":all:", "--python", sys.executable, f"{wheel}[storage-next]",
            ], check=True)
        if native_input is not None:
            # No index, no dependency substitution, no build of native source.
            subprocess.run([
                *uv, "pip", "install", "--target", str(vendor), "--link-mode", "copy",
                "--no-index", "--no-deps", "--only-binary", ":all:",
                "--python", sys.executable, str(native_input),
            ], check=True)
            assert native_manifest is not None
            for name, digest in native_manifest["extensions"].items():
                with (vendor / name).open("rb") as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                        raise RuntimeError("installed native extension does not match exact wheel")
        product_manifest = (
            product_source_manifest(ROOT, vendor, wheel, product_identity)
            if product_identity is not None else None
        )
        current_board = None
        if product_board is not None:
            assert product_manifest is not None and product_board_sha256 is not None
            current_board, board_manifest = approved_product_board(
                vendor, product_board, product_board_sha256,
            )
            product_manifest.update(board_manifest)
        with ZipFile(output, "x", compression=ZIP_DEFLATED, compresslevel=3) as archive:
            for name in ("python.exe", "python3.dll", version + ".dll", "LICENSE.txt"):
                archive.write(base / name, "runtime/" + name)
            for dll in base.glob("vcruntime*.dll"):
                archive.write(dll, "runtime/" + dll.name)
            for source, target in (
                (base / "DLLs", "DLLs"), (base / "Lib", "Lib"), (vendor, "packages"),
            ):
                for path in sorted(source.rglob("*")):
                    relative = path.relative_to(source)
                    if relative.parts[0] in {"site-packages", "bin", "test", "idlelib", "tkinter"}:
                        continue
                    if "__pycache__" in relative.parts or not path.is_file():
                        continue
                    if path.name in {"direct_url.json", "uv_cache.json", ".lock"}:
                        continue
                    if path.suffix in {".pyc", ".pdb"} or (
                        target == "DLLs" and path.name.startswith("_test")
                    ):
                        continue
                    archive.write(path, f"runtime/{target}/{relative.as_posix()}")
            archive.writestr(f"runtime/{version}._pth", ".\nDLLs\nLib\npackages\n")
            for name, module in (
                ("marketworld", "cli"), ("doctor", "doctor"), ("control", "control.cli"),
                ("economic", "scenarios.economic_trial"),
            ):
                archive.writestr(
                    name + ".cmd",
                    '@echo off\r\n'
                    f'"%~dp0runtime\\python.exe" -IB -X utf8 -m marketworld.{module} %*\r\n'
                    "exit /b %errorlevel%\r\n",
                )
            archive.writestr(
                "ControlServer.cmd",
                '@echo off\r\nsetlocal DisableDelayedExpansion\r\n'
                '"%~dp0runtime\\python.exe" -IB -X utf8 -m marketworld.control.cli '
                '--root "%LOCALAPPDATA%\\MarketWorld\\Control" serve --supervise '
                '--generate-token %*\r\n'
                "exit /b %errorlevel%\r\n",
            )
            archive.writestr(
                "Terminal.cmd",
                '@echo off\r\nsetlocal DisableDelayedExpansion\r\n'
                'call "%~dp0ControlServer.cmd" --open-terminal %*\r\n'
                "exit /b %errorlevel%\r\n",
            )
            archive.write(ROOT / "tools" / "portable_demo.py", "portable_demo.py")
            archive.writestr(
                "Start.cmd",
                '@echo off\r\nsetlocal DisableDelayedExpansion\r\n'
                '"%~dp0runtime\\python.exe" -IB -X utf8 "%~dp0portable_demo.py" %*\r\n'
                'set "rc=%errorlevel%"\r\n'
                'if "%~1"=="" if not "%rc%"=="0" pause\r\nexit /b %rc%\r\n',
            )
            scenario = "thirty-sessions-15m-v1.json"
            archive.write(ROOT / "scenarios" / scenario, scenario)
            archive.write(ROOT / "examples/decision_client.py", "decision_client.py")
            archive.write(ROOT / "tools/portable_economic.py", "portable_economic.py")
            archive.writestr(
                "EconomicStart.cmd",
                '@echo off\r\nsetlocal DisableDelayedExpansion\r\n'
                '"%~dp0runtime\\python.exe" -IB -X utf8 "%~dp0portable_economic.py" %*\r\n'
                'set "rc=%errorlevel%"\r\n'
                'if "%~1"=="" pause\r\nexit /b %rc%\r\n',
            )
            archive.write(ROOT / "tools/portable_batch.py", "portable_batch.py")
            archive.writestr(
                "Batch.cmd",
                '@echo off\r\nsetlocal DisableDelayedExpansion\r\n'
                '"%~dp0runtime\\python.exe" -IB -X utf8 "%~dp0portable_batch.py" %*\r\n'
                'set "rc=%errorlevel%"\r\n'
                'if "%~1"=="" pause\r\nexit /b %rc%\r\n',
            )
            for scenario_name in ("reference-liquidity-halt-v1.json", "information-shock-v1.json"):
                archive.write(ROOT / "scenarios" / scenario_name, f"scenarios/{scenario_name}")
            for name in (
                "entrant_a.py", "entrant_b.py", "economic_value.py", "economic_execution_probe.py",
                "economic_baseline.py",
                "independent_agent_one.py", "independent_agent_two.py",
                "economic_information_probe.py",
                "economic_intraday_probe.py",
                "economic_http_entrant.py",
            ):
                archive.write(ROOT / "examples/entrants" / name, f"entrants/{name}")
            archive.write(ROOT / "docs/windows-portable.md", "START.md")
            if product_manifest is not None:
                write_product_bundle(archive, ROOT, vendor, product_manifest, current_board)
            if exact_runtime is not None:
                from endogenous_portable_bundle import add_runtime_members, add_operator_members
                assert exact_artifacts is not None and exact_static is not None and exact_report is not None
                add_runtime_members(
                    archive, exact_runtime, exact_artifacts, exact_static, exact_report,
                )
                add_operator_members(archive, ROOT)
            if native_input is not None:
                archive.write(native_input, f"native-wheel/{native_input.name}")
                archive.writestr("NATIVE-WHEEL.json", json.dumps(native_manifest, indent=2))
                archive.write(ROOT / "tools/portable_native.py", "portable_native.py")
                archive.write(ROOT / "docs/windows-native-portable.md", "NATIVE.md")
                archive.writestr(
                    "economic-native.cmd",
                    '@echo off\r\nsetlocal DisableDelayedExpansion\r\n'
                    'set "MARKETWORLD_BLOCK_KERNEL=rust"\r\n'
                    'set "MARKETWORLD_LOCATOR_KERNEL=python"\r\n'
                    '"%~dp0runtime\\python.exe" -IB -X utf8 "%~dp0portable_native.py" %*\r\n'
                    "exit /b %errorlevel%\r\n",
                )
    with output.open("rb") as stream:
        print(hashlib.file_digest(stream, "sha256").hexdigest(), output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--offline", action="store_true", help="use only cached build inputs")
    parser.add_argument("--native-wheel", type=Path, help="optional exact Windows abi3 wheel")
    parser.add_argument("--include-product", action="store_true", help="add research HTTP product")
    parser.add_argument("--product-host-source", help="exact qualified unchanged host Git SHA")
    parser.add_argument(
        "--product-board", type=Path, help="approved current public engineering board",
    )
    parser.add_argument("--product-board-sha256", help="approved canonical public board SHA256")
    parser.add_argument("--native-wheel-sha256", help="required native wheel SHA256")
    parser.add_argument("--exact-endogenous-runtime-bundle", type=Path, help="verified native source freeze donor; copies only static runtime artifacts")
    parser.add_argument("--exact-endogenous-runtime-bundle-sha256", help="raw exact donor ZIP SHA256")
    args = parser.parse_args()
    if (args.native_wheel is None) != (args.native_wheel_sha256 is None):
        parser.error("--native-wheel and --native-wheel-sha256 must be supplied together")
    build(
        args.output.resolve(), args.offline, native_wheel=args.native_wheel,
        native_wheel_sha256=args.native_wheel_sha256, include_product=args.include_product,
        product_host_source=args.product_host_source,
        product_board=args.product_board, product_board_sha256=args.product_board_sha256,
        exact_endogenous_bundle=args.exact_endogenous_runtime_bundle,
        exact_endogenous_bundle_sha256=args.exact_endogenous_runtime_bundle_sha256,
    )

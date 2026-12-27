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


def build(
    output: Path, offline: bool, *,
    native_wheel: Path | None = None, native_wheel_sha256: str | None = None,
) -> None:
    if (native_wheel is None) != (native_wheel_sha256 is None):
        raise ValueError("--native-wheel and --native-wheel-sha256 must be supplied together")
    if os.name != "nt" or sys.implementation.name != "cpython":
        raise RuntimeError("build on Windows with a clean CPython installation")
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
        wheel_dir = temp / "wheel"
        subprocess.run(
            [*uv, "build", "--wheel", "--out-dir", str(wheel_dir)], cwd=ROOT, check=True,
        )
        wheel, = wheel_dir.glob("marketworld-*.whl")
        vendor = temp / "vendor"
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
    parser.add_argument("--native-wheel-sha256", help="required native wheel SHA256")
    args = parser.parse_args()
    if (args.native_wheel is None) != (args.native_wheel_sha256 is None):
        parser.error("--native-wheel and --native-wheel-sha256 must be supplied together")
    build(
        args.output.resolve(), args.offline, native_wheel=args.native_wheel,
        native_wheel_sha256=args.native_wheel_sha256,
    )

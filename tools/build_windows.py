"""Build an isolated Windows ZIP from a clean CPython installation and project wheel."""

import argparse
import hashlib
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def build(output: Path, offline: bool) -> None:
    if os.name != "nt" or sys.implementation.name != "cpython":
        raise RuntimeError("build on Windows with a clean CPython installation")
    base = Path(sys.base_prefix)
    version = f"python{sys.version_info.major}{sys.version_info.minor}"
    uv = ["uv"] + (["--offline"] if offline else [])
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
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
                "economic_information_probe.py",
                "economic_intraday_probe.py",
                "economic_http_entrant.py",
            ):
                archive.write(ROOT / "examples/entrants" / name, f"entrants/{name}")
            archive.write(ROOT / "docs/windows-portable.md", "START.md")
    with output.open("rb") as stream:
        print(hashlib.file_digest(stream, "sha256").hexdigest(), output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--offline", action="store_true", help="use only cached build inputs")
    args = parser.parse_args()
    build(args.output.resolve(), args.offline)

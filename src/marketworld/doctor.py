"""Report whether this machine can actually run MarketWorld.

`marketworld-doctor` answers one question before anything else does: is this
installation usable? It checks the interpreter, the required packages, the
optional storage codecs, the SQLite build, a writable data directory with enough
free space, and - when a control root is given - the control-plane registry and
its audit chain.

Exit codes are the contract: 0 when every required check passes (warnings are
allowed), 1 when a required check fails, 2 when the doctor itself cannot run.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Literal

MINIMUM_PYTHON: Final = (3, 12)
MINIMUM_SQLITE: Final = (3, 35)
DEFAULT_MIN_FREE_BYTES: Final = 2 * 1024 * 1024 * 1024
REQUIRED_PACKAGES: Final = ("fastapi", "pydantic", "uvicorn", "zstandard")
OPTIONAL_PACKAGES: Final = ("lz4",)

CheckStatus = Literal["ok", "warn", "fail"]


@dataclass(frozen=True, slots=True)
class CheckResult:
    """One evaluated precondition."""

    name: str
    status: CheckStatus
    detail: str

    def as_dict(self) -> dict[str, str]:
        return {"name": self.name, "status": self.status, "detail": self.detail}


def _version_tuple(text: str) -> tuple[int, ...]:
    parts: list[int] = []
    for chunk in text.split("."):
        digits = "".join(character for character in chunk if character.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def check_python() -> CheckResult:
    current = sys.version_info[:3]
    ok = current >= MINIMUM_PYTHON
    return CheckResult(
        "python",
        "ok" if ok else "fail",
        f"{current[0]}.{current[1]}.{current[2]} (requires >= "
        f"{MINIMUM_PYTHON[0]}.{MINIMUM_PYTHON[1]})",
    )


def _package_version(name: str) -> str | None:
    try:
        module = importlib.import_module(name)
    except ImportError:
        return None
    return str(getattr(module, "__version__", "installed"))


def check_required_packages() -> CheckResult:
    missing = [name for name in REQUIRED_PACKAGES if _package_version(name) is None]
    if missing:
        return CheckResult("packages", "fail", "missing required: " + ", ".join(missing))
    return CheckResult("packages", "ok", "required packages import cleanly")


def check_optional_packages() -> CheckResult:
    missing = [name for name in OPTIONAL_PACKAGES if _package_version(name) is None]
    if missing:
        return CheckResult(
            "codecs",
            "warn",
            "missing optional: " + ", ".join(missing)
            + " (optional storage comparison codec)",
        )
    return CheckResult("codecs", "ok", "optional storage codecs available")


def check_sqlite() -> CheckResult:
    current = _version_tuple(sqlite3.sqlite_version)
    ok = current >= MINIMUM_SQLITE
    return CheckResult(
        "sqlite",
        "ok" if ok else "fail",
        f"{sqlite3.sqlite_version} (requires >= {MINIMUM_SQLITE[0]}.{MINIMUM_SQLITE[1]})",
    )


def check_worker_interpreter(executable: str) -> CheckResult:
    """A worker runs in a child process; that interpreter must import marketworld.

    The supervisor inherits PATH and runs the command it is given, so a machine
    with several Pythons can hand a run to one that never installed the package.
    Running the import in a subprocess is the only way to see what the worker
    will see.
    """
    # Worker admission is importability, not printing its installation path.
    # A real import may succeed on a Chinese Windows path while stdout uses a
    # narrow code page; printing __file__ previously made that a false failure.
    probe = "import marketworld"
    try:
        completed = subprocess.run(
            [executable, "-c", probe], capture_output=True, text=True,
            errors="replace", timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return CheckResult("worker", "fail", f"cannot run {executable}: {exc}")
    if completed.returncode != 0:
        lines = [line for line in (completed.stderr or "").strip().splitlines() if line]
        detail = lines[-1] if lines else f"exit code {completed.returncode}"
        return CheckResult("worker", "fail", f"{executable} cannot import marketworld: {detail}")
    return CheckResult("worker", "ok", f"{executable} imports marketworld")


def check_writable_directory(data_root: Path) -> CheckResult:
    try:
        data_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return CheckResult("data", "fail", f"cannot create {data_root}: {exc.strerror}")
    try:
        handle, probe = tempfile.mkstemp(prefix=".doctor-", dir=data_root)
        try:
            os.write(handle, b"marketworld")
            os.fsync(handle)
        finally:
            os.close(handle)
        os.unlink(probe)
    except OSError as exc:
        return CheckResult("data", "fail", f"cannot write in {data_root}: {exc.strerror}")
    return CheckResult("data", "ok", f"{data_root} is writable")


def check_free_space(data_root: Path, *, minimum: int) -> CheckResult:
    try:
        free = shutil.disk_usage(data_root).free
    except OSError as exc:
        return CheckResult("space", "fail", f"cannot read free space: {exc.strerror}")
    if free < minimum:
        return CheckResult(
            "space",
            "fail",
            f"{free // (1024 * 1024)} MiB free, {minimum // (1024 * 1024)} MiB required",
        )
    return CheckResult(
        "space", "ok", f"{free // (1024 * 1024)} MiB free in {data_root}",
    )


def check_control_root(control_root: Path) -> CheckResult:
    from marketworld.control.registry import ControlError, RunRegistry

    try:
        registry = RunRegistry(control_root)
    except Exception as exc:  # noqa: BLE001 - the doctor must report, never crash
        return CheckResult("control", "fail", f"cannot open {control_root}: {exc}")
    try:
        counts = registry.counts()
        try:
            registry.audit_summary()
        except ControlError as exc:
            return CheckResult("control", "fail", f"audit chain is broken: {exc}")
        return CheckResult("control", "ok", f"{control_root}: {counts}")
    finally:
        registry.close()


def run_checks(
    *, data_root: Path, min_free_bytes: int = DEFAULT_MIN_FREE_BYTES,
    control_root: Path | None = None, worker_python: str | None = None,
) -> list[CheckResult]:
    """Evaluate every precondition in a stable order."""
    results = [
        check_python(),
        check_required_packages(),
        check_optional_packages(),
        check_worker_interpreter(worker_python or sys.executable),
        check_sqlite(),
        check_writable_directory(data_root),
    ]
    if results[-1].status == "ok":
        results.append(check_free_space(data_root, minimum=min_free_bytes))
    else:
        results.append(CheckResult("space", "fail", "skipped: data directory is unusable"))
    if control_root is not None:
        results.append(check_control_root(control_root))
    return results


def summarise(results: Sequence[CheckResult]) -> dict[str, Any]:
    failures = [result for result in results if result.status == "fail"]
    warnings = [result for result in results if result.status == "warn"]
    return {
        "ok": not failures,
        "failures": len(failures),
        "warnings": len(warnings),
        "checks": [result.as_dict() for result in results],
    }


SYMBOLS: Final = {"ok": "ok  ", "warn": "warn", "fail": "FAIL"}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="marketworld-doctor",
        description="Check whether this installation can run MarketWorld.",
    )
    parser.add_argument(
        "--data-root", type=Path, default=Path("data"),
        help="directory the operator will use for run data (default: ./data)",
    )
    parser.add_argument(
        "--min-free-mib", type=int, default=DEFAULT_MIN_FREE_BYTES // (1024 * 1024),
        help="required free space in MiB (default: 2048)",
    )
    parser.add_argument(
        "--control-root", type=Path, default=None,
        help="also open this control-plane root and verify its audit chain",
    )
    parser.add_argument(
        "--worker-python", default=None,
        help="interpreter that will run experiments (default: the one running the doctor)",
    )
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    if arguments.min_free_mib <= 0:
        print("--min-free-mib must be positive", file=sys.stderr)
        return 2
    try:
        results = run_checks(
            data_root=arguments.data_root,
            min_free_bytes=arguments.min_free_mib * 1024 * 1024,
            control_root=arguments.control_root,
            worker_python=arguments.worker_python,
        )
    except Exception as exc:  # noqa: BLE001 - a doctor that crashes is useless
        print(f"doctor failed to run: {exc}", file=sys.stderr)
        return 2
    summary = summarise(results)
    if arguments.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        for result in results:
            print(f"[{SYMBOLS[result.status]}] {result.name}: {result.detail}")
        verdict = "usable" if summary["ok"] else "NOT usable"
        print(f"\n{verdict} ({summary['failures']} failures, {summary['warnings']} warnings)")
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

"""Actual Windows extracted native portable package with external continuous entrant."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path
from typing import Any
from zipfile import ZipFile


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(app: Path, default_archive: Path, output: Path) -> None:
    if os.name != "nt":
        raise RuntimeError("native portable acceptance requires Windows")
    app = app.resolve(strict=True)
    output.mkdir(parents=True, exist_ok=False)
    result_path = output / "public-evidence.json"
    evidence: dict[str, Any] = {"status": "not_completed", "phase": "packaging"}
    phase = "packaging"

    def save() -> None:
        result_path.write_text(json.dumps(evidence, indent=2, allow_nan=False), encoding="utf-8")

    save()
    try:
        # The ordinary ZIP is still dependency-free and every old launcher is byte-identical.
        old_launchers = (
            "marketworld.cmd", "doctor.cmd", "control.cmd", "economic.cmd",
            "ControlServer.cmd", "Start.cmd", "Batch.cmd",
        )
        with ZipFile(default_archive.resolve(strict=True)) as baseline:
            names = baseline.namelist()
            assert not any(
                name.startswith(("native-wheel/", "runtime/packages/marketworld_block_kernel"))
                or name in ("economic-native.cmd", "portable_native.py", "NATIVE-WHEEL.json")
                for name in names
            )
            for name in old_launchers:
                assert baseline.read(name) == (app / name).read_bytes()
        manifest = json.loads((app / "NATIVE-WHEEL.json").read_text(encoding="utf-8"))
        wheel = app / "native-wheel" / manifest["filename"]
        assert digest(wheel) == manifest["sha256"]
        with ZipFile(wheel) as package:
            for member, expected in manifest["extensions"].items():
                assert hashlib.sha256(package.read(member)).hexdigest() == expected
                assert digest(app / "runtime" / "packages" / member) == expected
        evidence.update(
            old_launchers_byte_exact=True, default_native_free=True,
            native_wheel_sha256=manifest["sha256"], native_wheel_tag=manifest["tag"],
            native_extension_sha256=manifest["extensions"],
        )
        phase = "isolated_launcher"
        system = os.environ["SystemRoot"]
        env = dict(os.environ)
        env.update({
            "PATH": str(Path(system) / "System32") + ";" + system,
            "PYTHONHOME": str(output / "nonexistent-python-home"),
            "PYTHONPATH": str(output / "nonexistent-python-path"),
            "RUSTUP_HOME": str(output / "nonexistent-rustup"),
            "CARGO_HOME": str(output / "nonexistent-cargo"),
            "LOCALAPPDATA": str(output / "用户 数据"),
        })
        for name in ("MARKETWORLD_BLOCK_KERNEL", "MARKETWORLD_LOCATOR_KERNEL"):
            env.pop(name, None)
        for executable in ("python.exe", "rustc.exe", "cargo.exe"):
            found = subprocess.run(
                [str(Path(system) / "System32" / "where.exe"), executable],
                env=env, cwd=output, capture_output=True, check=False,
            )
            if found.returncode != 1:
                raise RuntimeError("unexpected system runtime or toolchain on isolated PATH")
        evidence["no_system_python_rust_cargo_on_path"] = True
        # Exercise the actual .cmd, not a direct module invocation. All arguments
        # are CI-owned literals; paths may contain spaces/Unicode and are quoted.
        comspec = Path(system) / "System32" / "cmd.exe"
        native_launcher = app / "economic-native.cmd"
        help_result = subprocess.run(
            f'{comspec} /d /s /c ""{native_launcher}" --help"',
            cwd=output, env=env, capture_output=True,
            text=True, encoding="utf-8", timeout=30, check=False,
        )
        if help_result.returncode or "--profile" not in help_result.stdout:
            try:
                failure = json.loads(help_result.stderr)
                if (
                    failure.get("stage") == "native_preflight"
                    and isinstance(failure.get("error_type"), str)
                    and isinstance(failure.get("error_code"), str)
                    and len(failure["error_type"]) <= 64 and len(failure["error_code"]) <= 64
                    and failure["error_type"].replace("_", "").isalnum()
                    and failure["error_code"].replace("_", "").isalnum()
                ):
                    evidence["native_preflight_failure"] = {
                        key: failure[key] for key in ("stage", "error_type", "error_code")
                    }
            except (ValueError, AttributeError, TypeError, KeyError):
                pass  # never include arbitrary subprocess output
            raise RuntimeError("actual native launcher help failed")
        # Even the optional package must use Python if old launcher environment is unconfigured.
        embedded = app / "runtime" / "python.exe"
        prior = subprocess.run(
            [str(embedded), "-IB", "-X", "utf8", "-c",
             "from marketworld.storage.block_kernel import native_column_kernel; "
             "from marketworld.storage.locator_kernel import native_locator_kernel; "
             "assert native_column_kernel() is None and native_locator_kernel() is None"],
            cwd=output, env=env, capture_output=True, timeout=30, check=False,
        )
        if prior.returncode:
            raise RuntimeError("optional native package no longer defaults to Python")
        evidence["optional_package_default_python"] = True
        phase = "actual_continuous_market"
        world = output / "连续 市场"
        native_proof = output / "native-proof.json"
        command = (
            f'{comspec} /d /s /c ""{native_launcher}" --output "{world}" '
            f'--native-proof "{native_proof}" --bundled-execution-probe '
            '--profile standard --scenario information_noise --seed 42 '
            '--background-group-traders 64 --maker-depth-multiplier 1 '
            '--maker-policy inventory-v1 --liquidity-profile notional-v1 '
            '--history-mode continuous-v1 --range-codec zstd-9 --max-wall-seconds 600 '
            '--max-rss-mib 1024 --max-workspace-mib 1024"'
        )
        completed = subprocess.run(
            command, cwd=output, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=660, check=False,
        )
        evidence["child_returncode"] = completed.returncode
        if native_proof.is_file():
            evidence["native_proof"] = json.loads(native_proof.read_text(encoding="utf-8"))
        if completed.returncode:
            raise RuntimeError("native continuous trial failed")
        report = json.loads((world / "report.json").read_text(encoding="utf-8"))
        proof = evidence["native_proof"]
        storage = report["storage_profile"]
        history = report["traded_prehistory"]
        acceptance = {
            "native_runtime": (
                proof["status"] == "completed" and proof["embedded_runtime"] is True
                and proof["isolated_sys_path"] is True and proof["version"] == "0.4.1"
                and proof["abi"] == manifest["abi"]
                and proof["wheel_sha256"] == manifest["sha256"]
                and proof["block_backend"] == "rust" and proof["locator_backend"] == "python"
            ),
            "actual_compact_codec": (
                proof["compact_encode_calls"] > 0 and proof["compact_encode_rows"] > 0
                and proof["compact_decode_calls"] > 0
            ),
            "continuous_market": (
                report["status"] == "completed" and report["companies"] == 20
                and report["background_traders"] == 100 and report["decision_windows"] == 180
                and report["formal_tick_offset"] == 120
                and report["history_mode"] == "continuous-v1"
                and history["history_days"] == 120 and history["recovery_verified"] is True
                and history["continuous_with_formal_exchange"] is True
            ),
            "external_participant": (
                report["timing"]["transport"] == "process"
                and report["entrant_actions"] > 0 and report["entrant_fills_on_actions"] > 0
            ),
            "recovered": (
                report["recovery_verified"] is True and report["checkpoint_skipped"] is False
                and report["terminal_compaction"]["fully_reclaimed"] is True
                and storage["sqlite_freelist_pages"] == 0
            ),
            "durable_actions": storage["durable_submit_cancel_actions"] == (
                report["background_submitted"] + report["background_cancelled"]
                + report["entrant_actions"] + history["actions"]
            ),
            "resource_limits": (
                report["wall_seconds"] <= 600 and storage["sampled_peak_rss_bytes"] <= 1024**3
                and storage["sampled_peak_workspace_bytes"] <= 1024**3
            ),
        }
        db = world / "market.sqlite3"
        before = digest(db)
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as sql:
            assert sql.execute("PRAGMA user_version").fetchone()[0] == 14
            acceptance["sealed_native_blocks"] = (
                sql.execute("SELECT COUNT(*) FROM sealed_blocks").fetchone()[0] > 0
                and sql.execute("SELECT COUNT(*) FROM timeline").fetchone()[0] == 0
                and sql.execute("SELECT COUNT(*) FROM participants").fetchone()[0] == 101
            )
        assert digest(db) == before
        evidence["database_sha256"] = before
        evidence["acceptance_checks"] = acceptance
        evidence["completed_report"] = {key: report[key] for key in (
            "decision_windows", "wall_seconds", "state_fingerprint", "recovery_verified",
            "checkpoint_skipped", "terminal_compaction", "storage_profile", "history_mode",
            "background_submitted", "background_cancelled", "background_fills_on_actions",
            "entrant_actions", "entrant_fills_on_actions", "resource_samples", "timing",
        )}
        if not all(acceptance.values()):
            raise RuntimeError("portable independent acceptance gates differ")
        evidence["status"] = "verified_native_portable"
    except Exception as exc:
        evidence.update(status="failed", phase=phase, error_type=type(exc).__name__)
        failure = output / "连续 市场" / "failure.json"
        if failure.is_file():
            detail = json.loads(failure.read_text(encoding="utf-8"))
            evidence["operator_failure"] = {key: detail[key] for key in (
                "status", "error_type", "completed_windows", "wall_seconds", "budget_exceeded",
                "resource_samples", "totals", "timing_failure",
            ) if key in detail}
        raise
    finally:
        save()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--default-archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run(args.app, args.default_archive, args.output.resolve())

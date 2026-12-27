"""Bounded real V14 economic pair and exact same-row compact codec benchmark."""
from __future__ import annotations

import argparse
import base64
import json
import runpy
import sqlite3
import time
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from marketworld.scenarios import economic_trial
from marketworld.scenarios.economic_trial import TrialBudget, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.storage.block_kernel import use_kernel
from marketworld.storage.event_blocks import decode_rows, encode_rows
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.locator_kernel import use_locator_kernel
from marketworld.storage.sealed_range import RangeBlock, decode_range
from marketworld.storage.v10_init import initialize_v10


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _fixed_init(output, manifest, **kwargs):
    # Only this isolated experiment has deterministic fixture credentials.
    tokens = {
        item.participant_id: base64.urlsafe_b64encode(
            sha256(("native-codec-fixture:" + item.participant_id).encode()).digest()
        ).decode().rstrip("=") for item in manifest.participants
    }
    return initialize_v10(output, manifest, participant_tokens=tokens, **kwargs)


def _action_digest(db: Path) -> tuple[int, str]:
    count, digest = 0, sha256()
    with closing(_HybridReadStore(db)) as store:
        if not store.verify_hash_chain("economic-trial"):
            raise ValueError("actual chain verification failed")
        for row in store.iter_timeline("economic-trial", include_trades=True):
            if row["event_type"] in ("submit_order", "cancel_order"):
                value = {key: row[key] for key in (
                    "tick", "event_type", "participant_id", "action_id", "payload",
                    "accepted", "response", "trades",
                )}
                digest.update(_canonical(value) + b"\n")
                count += 1
    return count, digest.hexdigest()


def _run_arm(root: Path, backend: str, native: Any) -> dict[str, Any]:
    result: dict[str, Any] = {"backend": backend, "status": "failed"}
    root.mkdir()
    counters = {"calls": 0, "bytes": 0, "wall_seconds": 0.0, "cpu_seconds": 0.0}
    original = native.encode_columns

    def measured(rows, columns, compact_hex_identifiers=False):
        if not compact_hex_identifiers:
            return original(rows, columns)
        wall, cpu = time.perf_counter(), time.process_time()
        value = original(rows, columns, True)
        counters["calls"] += 1
        counters["bytes"] += len(value)
        counters["wall_seconds"] += time.perf_counter() - wall
        counters["cpu_seconds"] += time.process_time() - cpu
        return value

    entry = Path(__file__).resolve().parents[1] / "examples/entrants/economic_execution_probe.py"
    decide = runpy.run_path(str(entry))["decide"]

    def deterministic_decide(request):
        return json.dumps(decide(request), allow_nan=False)

    config = WorldConfig(42, "information_noise", firms=20, background_traders=100)
    world = root / "world"
    phase = "filesystem_preflight"
    try:
        with closing(sqlite3.connect(root / "sqlite-probe.db")) as database:
            database.execute("PRAGMA journal_mode=DELETE")
            database.execute("PRAGMA synchronous=FULL")
            database.execute("CREATE TABLE probe (n INTEGER)")
            database.execute("INSERT INTO probe VALUES (1)")
            database.commit()
        (root / "sqlite-probe.db").unlink()
        phase = "actual_economic_trial"
        with (
            patch.object(economic_trial, "initialize_v10", _fixed_init),
            patch.object(native, "encode_columns", measured),
            use_kernel(backend), use_locator_kernel("python"),
        ):
            report = run_economic_trial(
                config, world, deterministic_decide, background_group_traders=64,
                maker_policy="inventory-v1", liquidity_profile="notional-v1",
                history_mode="continuous-v1", range_codec="zstd-9",
                budget=TrialBudget(wall_seconds=300),
            )
        phase = "independent_action_digest"
        keys = (
            "state_fingerprint", "independent_metrics", "terminal_liquidation",
            "public_projection_sha256", "decision_windows", "entrant_accepted",
            "entrant_fills_on_actions", "background_submitted", "background_cancelled",
            "background_fills_on_actions", "database_bytes", "wall_seconds",
            "storage_profile", "resource_samples", "timing", "recovery_verified",
        )
        result.update({key: report[key] for key in keys})
        count, digest = _action_digest(world / "market.sqlite3")
        result["actual_action_count"] = count
        result["business_action_sha256"] = digest
        result["status"] = "completed_verified"
    except Exception as exc:
        result["error_type"] = type(exc).__name__
        result["phase"] = phase
        for field in ("errno", "winerror", "sqlite_errorcode", "sqlite_errorname"):
            value = getattr(exc, field, None)
            if type(value) in (int, str) and len(str(value)) <= 100:
                result[field] = value
        failure = world / "failure.json"
        if failure.is_file():
            detail = json.loads(failure.read_text(encoding="utf-8"))
            result["failure"] = {key: detail[key] for key in (
                "status", "error_type", "completed_windows", "wall_seconds",
                "budget_exceeded", "resource_samples", "totals",
            ) if key in detail}
    result["actual_native_compact_encoder"] = counters
    return result


def _same_rows(db: Path) -> dict[str, Any]:
    query = """
        SELECT version,run_id,first_sequence,last_sequence,previous_hash,head_hash,codec,
          timeline_count,trade_count,timeline_raw_bytes,trades_raw_bytes,timeline,trades,digest
        FROM sealed_blocks ORDER BY first_sequence
    """
    counts = {"blocks": 0, "rows": 0, "columns": 0, "wire_bytes": 0}
    times = {k: 0.0 for k in ("python_wall", "rust_wall", "python_cpu", "rust_cpu")}
    digest = sha256()
    with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        n = connection.execute("SELECT COUNT(*) FROM sealed_blocks").fetchone()[0]
        selected = set(round(i * (n - 1) / 23) for i in range(24)) if n > 24 else set(range(n))
        for index, row in enumerate(connection.execute(query)):
            if index not in selected:
                continue
            with use_kernel("python"):
                timeline, trades = decode_range(RangeBlock(*row))
            counts["blocks"] += 1
            for rows in (timeline, trades):
                if not rows:
                    continue
                counts["rows"] += len(rows)
                columns = len(rows[0])
                counts["columns"] += columns
                encoded = {}
                for backend in ("python", "rust") if index % 2 else ("rust", "python"):
                    with use_kernel(backend):
                        wall, cpu = time.perf_counter(), time.process_time()
                        encoded[backend] = encode_rows(
                            rows, "column", columns, compact_hex_identifiers=True,
                        )
                        times[backend + "_wall"] += time.perf_counter() - wall
                        times[backend + "_cpu"] += time.process_time() - cpu
                if encoded["python"] != encoded["rust"]:
                    raise ValueError("native compact encoding changed exact wire bytes")
                with use_kernel("rust"):
                    if decode_rows(encoded["rust"], len(rows), columns, "column",
                                   compact_hex_identifiers=True) != rows:
                        raise ValueError("native compact decoding differs")
                counts["wire_bytes"] += len(encoded["rust"])
                digest.update(encoded["rust"])
    return {**counts, **times, "wire_sha256": digest.hexdigest(), "exact_bytes": True}


def main(output: Path) -> int:
    import marketworld_block_kernel as native

    if getattr(native, "COMPACT_HEX_ENCODE_API", None) != 1:
        raise RuntimeError("new native compact encode capability required")
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    result: dict[str, Any] = {"status": "incomplete", "scope": (
        "20/100 continuous v1, 180 real market decisions from the same deterministic in-process "
        "execution policy; native encode/decode vs Python; same actual rows separately encoded; "
        "locator stays Python and FULL durability unchanged. "
        "This does not measure entrant transport."
    ), "arms": {}}
    # Keep private workspaces short and independent of artifact output, and
    # attempt both bounded arms even if the first fails.
    with TemporaryDirectory(prefix="mwc-") as directory:
        private = Path(directory).resolve()
        for backend in ("python", "rust"):
            result["arms"][backend] = _run_arm(private / backend, backend, native)
        a, b = result["arms"]["python"], result["arms"]["rust"]
        if a["status"] == b["status"] == "completed_verified":
            keys = (
                "state_fingerprint", "independent_metrics", "terminal_liquidation",
                "public_projection_sha256", "decision_windows", "entrant_accepted",
                "entrant_fills_on_actions", "background_submitted", "background_cancelled",
                "background_fills_on_actions", "actual_action_count", "business_action_sha256",
            )
            result["parity"] = {key: a[key] == b[key] for key in keys}
            result["actual_native_path_used"] = (
                a["actual_native_compact_encoder"]["calls"] == 0
                and b["actual_native_compact_encoder"]["calls"] > 0
            )
        if a["status"] == "completed_verified":
            try:
                result["same_actual_rows"] = _same_rows(private / "python/world/market.sqlite3")
                if (result.get("parity") and all(result["parity"].values())
                        and result.get("actual_native_path_used")):
                    result["status"] = "verified_pair"
            except Exception as exc:
                result["component_error_type"] = type(exc).__name__
    (output / "summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({"status": result["status"], "parity": result.get("parity")}))
    return 0 if result["status"] == "verified_pair" else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    raise SystemExit(main(parser.parse_args().output))

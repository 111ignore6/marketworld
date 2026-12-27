"""Shared provenance gates for the native joint qualification harness."""

import hashlib
import json
import math
import platform
import re
import struct
import subprocess
from pathlib import Path

SOURCE_MODULES = (
    "research_joint.py",
    "research_schedule.py",
    "stochastic_schedule.py",
    "economic_trial.py",
    "economic_world.py",
    "network_world.py",
    "background_market.py",
    "continuous_history.py",
    "randomness.py",
)
ROOT = Path(__file__).resolve().parents[1]
MODULE_ROOT = ROOT / "src" / "marketworld" / "scenarios"
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
GIT_SHA = re.compile(r"[0-9a-f]{40}\Z")
EVIDENCE_FILES = {
    "market-manifest.json",
    "market.sqlite3",
    "private-research-joint.json",
    "private-research-schedule.json",
    "research-report.json",
    "world-config.json",
}
SCHEDULE_DIGESTS = {
    "schedule_parameters_sha256",
    "world_config_sha256",
    "private_events_sha256",
    "public_projection_sha256",
    "private_truth_sha256",
}


def read_json(path: Path):
    def pairs_hook(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    def bad_constant(value):
        raise ValueError(f"nonfinite JSON constant: {value}")

    return json.loads(
        path.read_text(encoding="utf-8"),
        object_pairs_hook=pairs_hook,
        parse_constant=bad_constant,
    )


def source_hashes(*, verify_committed: bool = True) -> dict[str, str]:
    result = {}
    for name in SOURCE_MODULES:
        file = MODULE_ROOT / name
        raw = file.read_bytes()
        if verify_committed:
            relative = file.relative_to(ROOT).as_posix()
            expected = subprocess.check_output(["git", "-C", str(ROOT), "show", f"HEAD:{relative}"])
            if raw != expected:
                raise ValueError(f"checkout source bytes differ from committed blob: {name}")
        result[name] = hashlib.sha256(raw).hexdigest()
    return result


def verify_native_checkout(source: str) -> dict:
    if not __debug__:
        raise ValueError("native qualification must run with assertions enabled")
    if not isinstance(source, str) or GIT_SHA.fullmatch(source) is None:
        raise ValueError("source must be an exact lowercase Git commit SHA")
    actual = subprocess.check_output(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True
    ).strip()
    if source != actual:
        raise ValueError("checkout HEAD differs from expected source")
    system, machine, bits = platform.system(), platform.machine(), struct.calcsize("P") * 8
    if system != "Windows" or machine.lower() not in ("amd64", "x86_64") or bits != 64:
        raise ValueError("native Windows x64 Python required")
    return {"platform": system, "machine": machine, "pointer_bits": bits}


def valid_digest(value):
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def positive_int(value):
    return type(value) is int and value > 0


def positive_number(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def validate_cell_provenance(row: dict, separate_input: dict, source: str, modules: dict) -> None:
    inp = row["input"]
    if inp != separate_input:
        raise ValueError("separate input.json differs from result.input")
    if inp["source"] != source or inp["platform"] != "Windows":
        raise ValueError("cell source or platform differs")
    if inp.get("pointer_bits") != 64 or inp.get("machine", "").lower() not in ("amd64", "x86_64"):
        raise ValueError("cell is not native Windows x64")
    if set(modules) != set(SOURCE_MODULES) or not all(valid_digest(v) for v in modules.values()):
        raise ValueError("invalid expected checkout source module hashes")
    joint = row["joint_manifest"]
    actual = joint["source_module_sha256"]
    if set(actual) != set(SOURCE_MODULES) or actual != modules:
        raise ValueError("cell module hashes differ from exact checkout files")
    if not valid_digest(joint["market_genesis_manifest_sha256"]):
        raise ValueError("invalid market genesis digest")
    schedule = inp["schedule_commitment"]
    if not SCHEDULE_DIGESTS <= set(schedule) or any(
        not valid_digest(schedule[k]) for k in SCHEDULE_DIGESTS
    ):
        raise ValueError("invalid schedule commitment digests")
    if not valid_digest(row["observations"]["world_projection_sha256"]) or not valid_digest(
        row["state_fingerprint"]
    ):
        raise ValueError("invalid participant projection or state fingerprint")
    files = EVIDENCE_FILES | (
        {"private-network-ledger.jsonl"}
        if inp["model"] == "economic-network-accounting-v2"
        else set()
    )
    evidence = row["evidence_sha256"]
    if set(evidence) != files or not all(valid_digest(v) for v in evidence.values()):
        raise ValueError("invalid retained evidence digest set")
    for key in (
        "database_bytes",
        "durable_actions",
        "sampled_peak_rss_bytes",
        "sampled_peak_workspace_bytes",
    ):
        if not positive_int(row[key]):
            raise ValueError(f"nonpositive or invalid counter: {key}")
    if not positive_int(row["observations"]["actions"]) or not positive_number(row["wall_seconds"]):
        raise ValueError("invalid participant actions or wall time")
    if (
        row["durable_actions"] < row["observations"]["actions"]
        or row["sampled_peak_workspace_bytes"] < row["database_bytes"]
    ):
        raise ValueError("inconsistent action or workspace counters")

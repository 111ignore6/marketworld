"""Inert native Windows four-slot public study. No execution on import.

Stage A requires external, previously published design + exact approval for
all four public seed slots; builds nominal/fee commitments, never an exchange.
Stage B requires separate one-cohort activation and exact frozen bundle;
one slot H0 then H, never reroll. Only safe aggregate outputs leave the job.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import os
import platform
import re
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

SLOTS = (1, 2, 3, 4)
ARMS = ("H0", "H")
PRIOR_RUNTIME_ZIP_SHA = "28283a2cf8e4794644bbd335c1b908c98da4d6b7dd7cf714bfe465ad57e8f41d"
PRIOR_MANIFEST_SHA = "f3621d58d392dd39ed14d160e4dc5aa6a8050ed27ca76abe9ffb5b6a00e410f0"
RUNTIME_LOCK_SHA = "e71afbb5bab082075688fc431eed842754dd49a8b94c2ce3146357d0fa2ad0af"
PRIOR_HELPER_SHA = "30d1b703cb388b6766f1f2516db0370c027d8544403c4a7c9fdae9b3096f466f"
# Frozen external aggregate source binds through this driver's raw pre-seed SHA.
AGGREGATOR_COMMIT = "9e3d6750eed251af2153c79fc61c4aaaafbcb6d6"
AGGREGATOR_TREE = "5a478a8052b63e0ef592467af8b2b847b6310637"
AGGREGATOR_SHA = "29ab418a30472400c14c47cc72656b08b8b3e1c6ceb4b66974a9d8884dd4c12d"
AGGREGATOR_NAME = "aggregate_endogenous_public_study_v2.py"
STAGE_A_VERSION = "endogenous-public-study-native-stage-a-approval-v2"
STAGE_B_VERSION = "endogenous-public-study-native-stage-b-activation-v2"
PRECOMMIT_VERSION = "endogenous-public-study-native-external-precommit-v2"
INVENTORY_VERSION = "endogenous-public-study-native-slot-inventory-v2"
STATUS_VERSION = "endogenous-public-study-native-slot-status-v2"
HOST_TIMEOUT = 1800
VERIFIER_TIMEOUT = 1800
LIMIT_BYTES = 1 << 30
MAX_RECORD_BYTES = 16 << 20
VERIFIER_BOOTSTRAP = (
    "import runpy,sys;"
    "d=sys.argv.pop(1);p=sys.argv.pop(1);"
    "sys.path.insert(0,d);sys.argv[0]=p;runpy.run_path(p,run_name='__main__')"
)
SCRIPT_NAMES = (
    "native_driver.py", "native_stage_a.ps1", "native_stage_b.ps1",
    "native_stage_a_workflow_inert.yml.txt", "native_stage_b_workflow_inert.yml.txt",
    "prior_native_driver.py",
)
WORKFLOW_NAMES = SCRIPT_NAMES[1:5]  # both bootstraps and inert workflow templates
VERIFIER_NAMES = {
    "verify_endogenous_public_study_v2.py", "endogenous_actor_replay_v1.py",
    "verify_public_known_hold_pair_v1.py",
}
METRIC_NAME = "public_known_hold_pair_metrics_v1.py"
VERIFIER_ARGUMENTS = (
    "slot-root", "slot", "design", "design-sha256", "cohort", "cohort-sha256",
    "inventory", "inventory-sha256", "template", "source-lock", "source-zip",
    "host-wheel", "wheelhouse", "runtime-hash-lock", "output",
)


def require(ok: object, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def file_sha(path: Path) -> str:
    result = hashlib.sha256()
    require(path.is_file() and not path.is_symlink() and not path.is_junction(), "input is not a regular file")
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def is_sha(value: object, length: int = 64) -> bool:
    return type(value) is str and len(value) == length and all(ch in "0123456789abcdef" for ch in value)


def check(path: Path, expected: str) -> bytes:
    require(is_sha(expected) and file_sha(path) == expected, "exact input raw hash differs")
    return path.read_bytes()


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate canonical record key")
        result[key] = value
    return result


def _nonfinite(_: str) -> Any:
    raise ValueError("nonfinite canonical value")


def read_record(path: Path, expected: str, *, lf: bool = False) -> dict[str, Any]:
    require(path.stat().st_size <= MAX_RECORD_BYTES, "record exceeds bound")
    raw = check(path, expected)
    value = json.loads(raw, object_pairs_hook=_unique, parse_constant=_nonfinite)
    require(type(value) is dict and canonical(value) + (b"\n" if lf else b"") == raw, "noncanonical record")
    return value


def write(path: Path, raw: bytes) -> None:
    with path.open("xb") as handle:
        handle.write(raw)
        handle.flush()
        os.fsync(handle.fileno())


def record(path: Path, value: object) -> None:
    write(path, canonical(value))


def _regular_tree(root: Path) -> dict[str, dict[str, Any]]:
    require(root.is_dir() and not root.is_symlink() and not root.is_junction(), "invalid exact directory")
    rows = {}
    for parent, directories, files in os.walk(root, followlinks=False):
        for name in directories:
            path = Path(parent) / name
            require(not path.is_symlink() and not path.is_junction(), "directory reparse point")
        for name in files:
            path = Path(parent) / name
            relative = path.relative_to(root).as_posix()
            require(relative not in rows and path.is_file() and not path.is_symlink()
                    and not path.is_junction(), "file reparse point or duplicate")
            rows[relative] = {"bytes": path.stat().st_size, "sha256": file_sha(path)}
    return dict(sorted(rows.items()))


def _hash_map(root: Path) -> dict[str, str]:
    return {name: row["sha256"] for name, row in _regular_tree(root).items()}


def _exact_code(bundle: Path, owner: dict[str, Any], design: dict[str, Any]) -> None:
    scripts = bundle / "external-runner"
    verifiers = bundle / "external-verifier"
    script_map = _hash_map(scripts)
    verifier_map = _hash_map(verifiers)
    aggregator_map = _hash_map(bundle / "external-aggregate")
    require(set(script_map) == set(SCRIPT_NAMES) and script_map == owner["runner_files_sha256"]
            and verifier_map == owner["verifier_files_sha256"], "exact external code differs")
    require(script_map["native_driver.py"] == file_sha(Path(__file__))
            == design["driver_sha256"] and script_map["prior_native_driver.py"] == PRIOR_HELPER_SHA,
            "driver and proven lifecycle helper identity differs")
    require(sha(canonical({name: script_map[name] for name in WORKFLOW_NAMES}))
            == design["workflow_sha256"], "workflow template commitment differs")
    verifier = owner["verifier_entrypoint"]
    metric = owner["metric_entrypoint"]
    require(verifier == "verify_endogenous_public_study_v2.py" and metric == METRIC_NAME
            and set(verifier_map) == VERIFIER_NAMES | {METRIC_NAME}
            and sha(canonical({name: h for name, h in verifier_map.items() if name != metric}))
            == design["independent_verifier_sha256"]
            and verifier != metric and verifier_map[metric] == design["metric_sha256"],
            "verifier-bundle/metric identity differs")
    require(aggregator_map == {AGGREGATOR_NAME: AGGREGATOR_SHA},
            "exact independent four-slot aggregate reducer differs")
    # The whole directory, including all dependencies, is frozen; no unapproved modules.
    require(all(name.endswith(".py") and "/" not in name for name in verifier_map),
            "unsupported verifier bundle member")


def _native() -> None:
    require(sys.version_info[:3] == (3, 12, 10) and platform.system() == "Windows"
            and platform.machine().lower() in ("amd64", "x86_64")
            and sys.flags.isolated and sys.dont_write_bytecode, "exact native runtime required")


def _artifacts(bundle: Path):
    from marketworld.scenarios.runtime_source_lock_v1 import RuntimeArtifactsV1
    wheels = list((bundle / "host").glob("*.whl"))
    require(len(wheels) == 1 and len(list((bundle / "wheelhouse").iterdir())) == 20,
            "exact host and twenty runtime wheels required")
    return RuntimeArtifactsV1(bundle / "source.zip", wheels[0], bundle / "wheelhouse",
                              bundle / "runtime-win-cp312-hashes.txt")


def _expected(bundle: Path, spec_sha: str, design: dict[str, Any]):
    from marketworld.scenarios.runtime_source_lock_v1 import ExpectedRuntimeArtifactsV1
    raw = read_record(bundle / "expected-artifacts.json", spec_sha)
    require(set(raw) == {"source_commit", "source_tree", "source_zip_sha256", "host_wheel_sha256",
                         "runtime_hash_lock_sha256"}, "source artifact schema")
    result = ExpectedRuntimeArtifactsV1(**raw)
    require((result.source_commit, result.source_tree, result.runtime_hash_lock_sha256)
            == (design["source_commit"], design["source_tree"], RUNTIME_LOCK_SHA),
            "source/runtime identity differs")
    return result


def _design(path: Path, expected: str):
    from marketworld.scenarios.public_study_cohort_v2 import PublicStudyDesignV2
    from marketworld.scenarios.bound_policy_core import fixed_policy_record
    value = PublicStudyDesignV2(check(path, expected), expected)
    require(value.record()["profile_policy_sha256"]
            == sha(canonical(fixed_policy_record(profile="endogenous-public-value-v1"))),
            "installed fixed actor/profile identity differs")
    return value


def _stage_a_common(owner: dict[str, Any], design_sha: str, design: dict[str, Any]) -> None:
    require(set(owner) == {
        "version", "scope", "design_commit", "design_sha256", "source_commit", "source_tree",
        "prior_runtime_zip_sha256", "prior_runtime_manifest_sha256", "runtime_hash_lock_sha256",
        "runner_files_sha256", "verifier_files_sha256", "verifier_entrypoint", "metric_entrypoint",
        "approved_seed_slots", "aggregate_reducer_commit", "aggregate_reducer_tree",
        "aggregate_reducer_sha256", "no_exchange_no_DB", "stage_b_authorized", "no_reroll",
    }, "Stage A exact approval schema")
    require(owner["version"] == STAGE_A_VERSION
            and owner["scope"] == "four-public-slots-nominal-fee-source-no-exchange"
            and owner["design_sha256"] == design_sha and is_sha(owner["design_commit"], 40)
            and (owner["source_commit"], owner["source_tree"])
            == (design["source_commit"], design["source_tree"])
            and (owner["prior_runtime_zip_sha256"], owner["prior_runtime_manifest_sha256"],
                 owner["runtime_hash_lock_sha256"])
            == (PRIOR_RUNTIME_ZIP_SHA, PRIOR_MANIFEST_SHA, RUNTIME_LOCK_SHA)
            and (owner["aggregate_reducer_commit"], owner["aggregate_reducer_tree"],
                 owner["aggregate_reducer_sha256"]) == (AGGREGATOR_COMMIT, AGGREGATOR_TREE, AGGREGATOR_SHA)
            and owner["no_exchange_no_DB"] is True and owner["stage_b_authorized"] is False
            and owner["no_reroll"] is True, "separate no-exchange four-slot approval differs")
    seeds = owner["approved_seed_slots"]
    require(type(seeds) is list and len(seeds) == 4 and all(type(x) is dict for x in seeds)
            and [x.get("slot") for x in seeds] == list(SLOTS), "all four ordered approved slots required")


def _freeze(a: argparse.Namespace) -> None:
    _native()
    from marketworld.scenarios import public_study_cohort_v2 as c
    from marketworld.scenarios.bound_policy_core import fixed_world_config
    from marketworld.scenarios.network_world import generate_nominal_physical_world
    from marketworld.scenarios.runtime_source_lock_v1 import (
        build_runtime_source_lock_v1, verify_runtime_source_lock_v1,
    )

    design = _design(a.design, a.design_sha256)
    d = design.record()
    owner = read_record(a.approval, a.approval_sha256)
    _stage_a_common(owner, a.design_sha256, d)
    _exact_code(a.bundle, owner, d)
    expected = _expected(a.bundle, a.spec_sha256, d)
    artifacts = _artifacts(a.bundle)
    lock = build_runtime_source_lock_v1(artifacts, expected, tooling_metadata_only=())
    admitted = verify_runtime_source_lock_v1(
        lock, sha(lock), artifacts=artifacts, expected_artifacts=expected,
    )
    require(admitted.runtime_wheels_checked == 20, "incomplete actual source/runtime lock")
    template = check(a.template, c.TEMPLATE_SHA256)
    verifier_dir = a.bundle / "external-verifier"
    # Actual isolated verifier command-line admission before any seed/nominal work.
    verifier_help = subprocess.run(
        [sys.executable, "-I", "-B", "-c", VERIFIER_BOOTSTRAP, str(verifier_dir),
         str(verifier_dir / owner["verifier_entrypoint"]), "--help"],
        capture_output=True, check=False, timeout=30,
    )
    require(verifier_help.returncode == 0 and all(
        ("--" + name).encode() in verifier_help.stdout for name in VERIFIER_ARGUMENTS
    ), "actual isolated independent verifier CLI differs")
    # This is the first seed derivation; every source and owner gate above passed.
    materials = c.derive_seed_slots(design=design)
    require([asdict(x) for x in materials] == owner["approved_seed_slots"],
            "derived slots differ from four externally approved deterministic slots")
    frozen = []
    files: dict[str, bytes] = {
        "design.json": design.raw, "public-template.json": template,
        "source-lock.json": lock, "stage-a-approval.json": canonical(owner),
    }
    for material in materials:
        plan = c.exact_stimulus(template, material)
        cfg = fixed_world_config(material.seed)
        require(plan.physical_command is not None, "missing exact typed H command")
        baseline = generate_nominal_physical_world(cfg)
        shocked = generate_nominal_physical_world(cfg, physical_shock=plan.physical_command)
        contrast = c.compute_nominal_contrast(baseline, shocked)
        nominal = c.NominalSlotV2(material, plan.commitment, baseline.ledger_sha256,
                                  shocked.ledger_sha256, contrast)
        arm0 = c.StudyArmV2(design, template, sha(lock), expected, nominal, "H0")
        arm1 = c.StudyArmV2(design, template, sha(lock), expected, nominal, "H")
        common0, ed0 = c.regenerate_study_fee_bytes(arm0)
        common1, ed1 = c.regenerate_study_fee_bytes(arm1)
        require(common0 == common1 and sha(ed0) != sha(ed1), "paired common genesis/edition differs")
        frozen.append(c.FrozenSlotV2(nominal, sha(common0), sha(ed0), sha(ed1)))
        prefix = f"slot-{material.slot:02}"
        files[f"{prefix}-manifest.json"] = common0
        files[f"{prefix}-H0-edition.json"] = ed0
        files[f"{prefix}-H-edition.json"] = ed1
        # No raw economic ledger, future public frames, participant tokens or grants
        # written outside memory; cohort contains only engineering-public commitments.
    cohort_raw = c.build_cohort_bytes(
        design=design, template=template, source_lock_sha256=sha(lock),
        artifacts=expected, slots=tuple(frozen),
    )
    cohort = c.PublicStudyCohortV2.from_bytes(
        cohort_raw, sha(cohort_raw), design=design, template=template,
    )
    files["cohort.json"] = cohort_raw
    precommit = {
        "version": PRECOMMIT_VERSION, "design_sha256": a.design_sha256,
        "source_lock_sha256": sha(lock), "source_artifacts": asdict(expected),
        "stage_a_approval_sha256": a.approval_sha256,
        "cohort_sha256": sha(cohort_raw), "arm_order": list(ARMS),
        "slots": [{
            "slot": slot, "H0_arm_sha256": cohort.arm(slot, "H0").commitment,
            "H_arm_sha256": cohort.arm(slot, "H").commitment,
        } for slot in SLOTS], "frozen_inputs_sha256": {k: sha(v) for k, v in sorted(files.items())},
        "ranking_eligible": False, "score_eligible": False, "stage_b_authorized": False,
    }
    root = a.bundle / "frozen-plan"
    root.mkdir(mode=0o700)
    for name, raw in files.items():
        write(root / name, raw)
    record(root / "external-precommit.json", precommit)
    record(root / "safe-freeze-summary.json", {
        "version": "endogenous-public-study-native-stage-a-safe-v2",
        "source_admission": asdict(admitted), "actual_stage_a_approval_sha256": a.approval_sha256,
        "design_sha256": a.design_sha256, "cohort_sha256": sha(cohort_raw),
        "precommit_sha256": sha(canonical(precommit)), "slots": [asdict(x) for x in frozen],
        "no_exchange_no_DB": True, "stage_b_authorized": False,
        "raw_private_nominal_ledgers_retained": False,
        "actual_verifier_help_exit_code": verifier_help.returncode,
        "actual_verifier_help_stdout_sha256": sha(verifier_help.stdout),
    })


def _activation(owner: dict[str, Any], p: dict[str, Any], precommit_sha: str,
                bundle_sha: str, manifest_sha: str) -> None:
    require(set(owner) == {
        "version", "scope", "external_precommit_sha256", "freeze_bundle_sha256",
        "freeze_bundle_manifest_sha256", "design_sha256", "cohort_sha256",
        "slots", "arm_order", "max_parallel_slots", "no_reroll", "no_replacement",
        "preserve_all_outcomes", "no_HTTP", "no_LLM", "ranking_eligible", "score_eligible",
    }, "Stage B activation exact schema")
    require(owner["version"] == STAGE_B_VERSION and owner["scope"] == "four-fixed-public-pairs"
            and owner["external_precommit_sha256"] == precommit_sha
            and owner["freeze_bundle_sha256"] == bundle_sha
            and owner["freeze_bundle_manifest_sha256"] == manifest_sha
            and owner["design_sha256"] == p["design_sha256"]
            and owner["cohort_sha256"] == p["cohort_sha256"]
            and owner["slots"] == p["slots"] and owner["arm_order"] == list(ARMS)
            and type(owner["max_parallel_slots"]) is int and owner["max_parallel_slots"] == 2
            and all(owner[k] is True for k in (
                "no_reroll", "no_replacement", "preserve_all_outcomes", "no_HTTP", "no_LLM"))
            and owner["ranking_eligible"] is False and owner["score_eligible"] is False,
            "exact separate four-pair activation differs")


def _load_frozen(a: argparse.Namespace):
    _native()
    from marketworld.scenarios import public_study_cohort_v2 as c
    from marketworld.scenarios.runtime_source_lock_v1 import verify_runtime_source_lock_v1
    root = a.bundle / "frozen-plan"
    p = read_record(root / "external-precommit.json", a.precommit_sha256)
    require(set(p) == {"version", "design_sha256", "source_lock_sha256", "source_artifacts",
                       "stage_a_approval_sha256", "cohort_sha256", "arm_order", "slots",
                       "frozen_inputs_sha256", "ranking_eligible", "score_eligible", "stage_b_authorized"}
            and p["version"] == PRECOMMIT_VERSION and p["arm_order"] == list(ARMS)
            and [x["slot"] for x in p["slots"]] == list(SLOTS)
            and p["ranking_eligible"] is p["score_eligible"] is p["stage_b_authorized"] is False,
            "precommit schema/slot order differs")
    expected_names = {"design.json", "public-template.json", "source-lock.json",
                      "stage-a-approval.json", "cohort.json"}
    for slot in SLOTS:
        expected_names.update({f"slot-{slot:02}-manifest.json",
                               f"slot-{slot:02}-H0-edition.json", f"slot-{slot:02}-H-edition.json"})
    require(set(p["frozen_inputs_sha256"]) == expected_names, "unexpected frozen private artifact")
    for name, expected_sha in p["frozen_inputs_sha256"].items():
        check(root / name, expected_sha)
    design = _design(root / "design.json", p["design_sha256"])
    owner = read_record(root / "stage-a-approval.json", p["stage_a_approval_sha256"])
    _stage_a_common(owner, p["design_sha256"], design.record())
    _exact_code(a.bundle, owner, design.record())
    artifacts = _artifacts(a.bundle)
    expected = _expected(a.bundle, file_sha(a.bundle / "expected-artifacts.json"), design.record())
    require(asdict(expected) == p["source_artifacts"], "frozen runtime artifacts differ")
    lock = check(root / "source-lock.json", p["source_lock_sha256"])
    admission = verify_runtime_source_lock_v1(
        lock, p["source_lock_sha256"], artifacts=artifacts, expected_artifacts=expected,
    )
    require(admission.runtime_wheels_checked == 20, "actual installed source verification incomplete")
    cohort = c.PublicStudyCohortV2.from_bytes(
        check(root / "cohort.json", p["cohort_sha256"]), p["cohort_sha256"], design=design,
        template=check(root / "public-template.json", c.TEMPLATE_SHA256),
    )
    require(p["slots"] == [{"slot": slot, "H0_arm_sha256": cohort.arm(slot, "H0").commitment,
                            "H_arm_sha256": cohort.arm(slot, "H").commitment} for slot in SLOTS],
            "exact four slot arm commitments differ")
    require(a.slot in SLOTS and file_sha(a.freeze_bundle) == a.freeze_bundle_sha256,
            "frozen bundle/slot identity differs")
    activation = read_record(a.activation, a.activation_sha256)
    _activation(activation, p, a.precommit_sha256, a.freeze_bundle_sha256, a.bundle_manifest_sha256)
    return p, owner, cohort, artifacts, lock


def _host(a: argparse.Namespace) -> None:
    p, _, cohort, artifacts, lock = _load_frozen(a)
    from marketworld.scenarios.endogenous_public_study_runtime_v2 import run_endogenous_public_study_slot
    root = a.bundle / "frozen-plan"
    prefix = f"slot-{a.slot:02}"
    slot = p["slots"][a.slot - 1]
    run_endogenous_public_study_slot(
        a.output_root, cohort, a.slot, expected_cohort_sha256=p["cohort_sha256"],
        expected_h0_arm_sha256=slot["H0_arm_sha256"], expected_h_arm_sha256=slot["H_arm_sha256"],
        source_lock_bytes=lock, source_artifacts=artifacts,
        common_manifest_bytes=check(root / f"{prefix}-manifest.json",
                                    p["frozen_inputs_sha256"][f"{prefix}-manifest.json"]),
        h0_edition_bytes=check(root / f"{prefix}-H0-edition.json",
                              p["frozen_inputs_sha256"][f"{prefix}-H0-edition.json"]),
        h_edition_bytes=check(root / f"{prefix}-H-edition.json",
                             p["frozen_inputs_sha256"][f"{prefix}-H-edition.json"]),
    )


def _helper(bundle: Path):
    path = bundle / "external-runner" / "prior_native_driver.py"
    raw = check(path, PRIOR_HELPER_SHA)
    spec = importlib.util.spec_from_file_location("exact_native_lifecycle_helper", path)
    require(spec is not None, "lifecycle helper spec absent")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    exec(compile(raw, str(path), "exec"), module.__dict__)
    module._native_target()
    require(module.LIMIT_BYTES == LIMIT_BYTES, "native helper resource ceiling differs")
    return module


def _env_vars(a: argparse.Namespace) -> list[str]:
    result = []
    for name in ("bundle", "precommit_sha256", "freeze_bundle", "freeze_bundle_sha256",
                 "bundle_manifest_sha256", "activation", "activation_sha256", "slot", "output_root"):
        result += ["--" + name.replace("_", "-"), str(getattr(a, name))]
    return result


def _process_record(value: dict[str, Any], label: str) -> dict[str, Any]:
    fields = {
        "label", "actual_process_exit_code", "resource_samples", "peak_sampled_tree_rss_bytes",
        "peak_pair_workspace_bytes", "peak_per_arm_workspace_bytes", "peak_per_arm_db_bytes",
        "wall_seconds", "failure", "measurement_scope",
    }
    require(type(value) is dict and set(value) == fields and value["label"] == label
            and (value["actual_process_exit_code"] is None or type(value["actual_process_exit_code"]) is int)
            and all(type(value[k]) is int and value[k] >= 0 for k in (
                "resource_samples", "peak_sampled_tree_rss_bytes", "peak_pair_workspace_bytes"))
            and type(value["wall_seconds"]) in (int, float) and math.isfinite(value["wall_seconds"])
            and value["wall_seconds"] >= 0
            and value["failure"] in (None, "resource-limit-observed", "wall-time-limit",
                                   "native-supervision-failed", "resource-evidence-missing-or-limit")
            and value["measurement_scope"] == "sampled-trusted-process-tree-and-disk-not-hard-isolation",
            "unsafe native supervisor process summary")
    for k in ("peak_per_arm_workspace_bytes", "peak_per_arm_db_bytes"):
        require(type(value[k]) is dict and set(value[k]) == set(ARMS)
                and all(type(n) is int and n >= 0 for n in value[k].values()),
                "unsafe native supervisor arm samples")
    if value["actual_process_exit_code"] == 0 and value["failure"] is None:
        require(value["resource_samples"] > 0
                and 0 < value["peak_sampled_tree_rss_bytes"] <= LIMIT_BYTES
                and 0 < value["peak_pair_workspace_bytes"] <= LIMIT_BYTES
                and all(0 < n <= LIMIT_BYTES for k in (
                    "peak_per_arm_workspace_bytes", "peak_per_arm_db_bytes") for n in value[k].values()),
                "successful native process lacks bounded actual resource evidence")
    return value


def _safe_supervisor_status(a: argparse.Namespace, p: dict[str, Any], host: dict[str, Any],
                            verifier: dict[str, Any] | None, outcome: str) -> dict[str, Any]:
    require(outcome in (
        "independently-replayed-engineering-slot", "host-failed-retained-no-retry",
        "host-result-rejected-retained-no-retry", "verifier-failed-retained-no-retry",
        "verifier-result-rejected-retained-no-retry",
    ), "unknown safe native status")
    return {
        "version": STATUS_VERSION, "cohort_sha256": p["cohort_sha256"], "slot": a.slot,
        "arm_order": list(ARMS), "actual_host_process": _process_record(host, "host"),
        "actual_verifier_process": _process_record(verifier, "verifier") if verifier is not None else None,
        "status": outcome, "ranking_eligible": False, "score_eligible": False,
        "no_reroll": True,
    }


def _verify_safe_result(raw: bytes, p: dict[str, Any], slot: int,
                        inventory_sha256: str, expected_seed: int) -> dict[str, Any]:
    # Exact separately verified independent reducer is responsible for the
    # scientific fields. Outer driver additionally rejects raw/private path or
    # credential fields before copying its canonical aggregate output.
    require(0 < len(raw) <= MAX_RECORD_BYTES, "oversized safe independent result")
    value = json.loads(raw, object_pairs_hook=_unique, parse_constant=_nonfinite)
    fields = {"version", "status", "cohort_sha256", "design_sha256", "inventory_sha256", "slot",
              "public_study_seed", "H", "H0", "actual_market_causal_model_contrast",
              "actual_nominal_physical_flow_contrast", "actual_nominal_binding", "primary_success",
              "liquidity_diagnostic", "ranking_eligible", "score_eligible", "HTTP_session",
              "terminal_HTTP_ACK", "LLM_participant", "full_hour_completed", "scope"}
    require(type(value) is dict and set(value) == fields and canonical(value) + b"\n" == raw
            and value.get("version") == "endogenous-public-study-independent-evidence-v2"
            and value.get("status") == "independent-actual-public-study-slot-verified-unranked"
            and value.get("cohort_sha256") == p["cohort_sha256"]
            and value.get("design_sha256") == p["design_sha256"]
            and value.get("inventory_sha256") == inventory_sha256
            and type(value.get("slot")) is int and value["slot"] == slot
            and type(value["public_study_seed"]) is int and value["public_study_seed"] == expected_seed
            and type(value["primary_success"]) is bool
            and value["terminal_HTTP_ACK"] is None
            and all(value[k] is False for k in ("ranking_eligible", "score_eligible",
                                                 "HTTP_session", "LLM_participant", "full_hour_completed"))
            and all(type(value[arm]) is dict
                    and value[arm].get("external_endogenous_actor_intent_replay_verified") is True
                    for arm in ARMS), "safe independent result scope differs")

    fixed = {
        "actual_completed_tick": 841, "actual_market_windows": 720,
        "actual_explicit_hold_applications": 180, "actual_own_actions": 0,
        "actual_own_fills": 0, "verified_paid_cut_count": 181, "actual_paid_fee_minor": 0,
        "actual_cash_minor": 100_000_000, "prior_day_maps": 30,
    }
    hashes = {
        "independently_verified_history_bars_sha256", "semantic_pre_effect_paid_accounts_sha256",
        "semantic_pre_effect_public_sha256", "semantic_pre_effect_actor_sha256",
        "semantic_pre_public_paid_accounts_sha256", "semantic_pre_public_full_projection_sha256",
        "sealed_db_sha256",
    }
    totals = {
        "actual_independent_system_fee_minor", "actual_all_history_formal_trades",
        "actual_formal_trades", "actual_formal_volume", "actual_formal_turnover_minor",
    }
    resources = {"peak_sampled_process_rss_bytes", "peak_sampled_arm_workspace_bytes", "sealed_db_bytes"}
    arm_fields = set(fixed) | hashes | totals | resources | {
        "arm_kind", "history_counts", "full_projection_verified",
        "external_endogenous_actor_intent_replay_verified", "actual_actor_replay",
        "H_accepted_physical_branch", "H0_verified_actual_null_boundary",
    }
    actor_fields = {
        "actual_independent_actor_generations", "actual_verified_cancels", "actual_verified_submits",
        "actor_audit", "semantic_actual_checkpoints", "role_sizing", "all_840_actor_diagnostics",
        "formal_720_actor_diagnostics", "actual_paid_coverage", "scope",
        "independent_actor_replay_state_fingerprint", "independent_actor_replay_fee_state_sha256",
        "actual_terminal_sequence",
    }
    for arm in ARMS:
        proof = value[arm]
        require(set(proof) == arm_fields and proof["arm_kind"] == arm
                and proof["full_projection_verified"] is True
                and proof["H_accepted_physical_branch"] is (arm == "H")
                and proof["H0_verified_actual_null_boundary"] is (arm == "H0")
                and all(type(proof[k]) is int and proof[k] == v for k, v in fixed.items())
                and all(is_sha(proof[k]) for k in hashes)
                and all(type(proof[k]) is int and proof[k] >= 0 for k in totals)
                and all(type(proof[k]) is int and 0 < proof[k] <= LIMIT_BYTES for k in resources)
                and type(proof["history_counts"]) is dict,
                "unsafe or incomplete arm aggregate")
        actor = proof["actual_actor_replay"]
        require(type(actor) is dict and set(actor) == actor_fields
                and type(actor["actual_independent_actor_generations"]) is int
                and actor["actual_independent_actor_generations"] == 84000
                and all(type(actor[k]) is int and actor[k] >= 0 for k in (
                    "actual_verified_cancels", "actual_verified_submits", "actual_terminal_sequence"))
                and is_sha(actor["independent_actor_replay_state_fingerprint"])
                and is_sha(actor["independent_actor_replay_fee_state_sha256"])
                and type(actor["actual_paid_coverage"]) is dict
                and type(actor["semantic_actual_checkpoints"]) is dict
                and set(actor["semantic_actual_checkpoints"]) == {"312", "360"},
                "unsafe or incomplete actual actor aggregate")
        coverage = actor["actual_paid_coverage"]
        require(all(type(coverage.get(k)) is int and coverage[k] == proof[v] for k, v in (
            ("formal_paid_trades", "actual_formal_trades"), ("formal_paid_shares", "actual_formal_volume"),
            ("formal_paid_turnover_minor", "actual_formal_turnover_minor"))),
            "actor and independent paid aggregate differ")
    market = value["actual_market_causal_model_contrast"]
    physical = value["actual_nominal_physical_flow_contrast"]
    binding = value["actual_nominal_binding"]
    liq = value["liquidity_diagnostic"]
    require(type(market) is dict and set(market) == {
        "version", "semantic_pre_effect_equal", "pre_effect_market_windows", "pre_effect_tick",
        "target_symbols", "non_target_symbols", "non_target_interpretation", "periods", "scope",
        "pre_public_semantics",
    } and type(physical) is dict and set(physical) == {
        "pre_effect_truth_equal", "true_effective_days", "non_target_interpretation", "periods", "scope",
    } and type(binding) is dict and set(binding) == {
        "binding", "frozen_reference_delta_bps", "nominal_paid_quantity_delta",
        "nominal_paid_payment_minor_delta", "actual_quantity_component_divergence",
        "actual_payment_component_divergence", "actual_seller_rows_sha256", "frozen_direction",
        "actual_signed_paid_delta_bps", "actual_complete_paired_target_paid_support", "primary_success",
    } and binding["primary_success"] is value["primary_success"]
        and type(liq) is dict and set(liq) == {
            "H", "H0", "separate_all_arm_all_phase_screen", "does_not_select_or_replace_slots",
        } and liq["does_not_select_or_replace_slots"] is True,
            "unexpected metric aggregate schema")

    # Only known descriptive text from the exact frozen reducers, fixed role/
    # symbol enum values and hex digests are allowed as strings. No arbitrary
    # text, paths, credentials or raw order/account/participant/trade rows.
    safe_text = {
        "endogenous-public-study-independent-evidence-v2",
        "independent-actual-public-study-slot-verified-unranked", "endogenous-public-value-v1",
        "public-known-hold-pair-causal-metrics-v1", "H", "H0",
        "descriptive network spillover, not untreated control basket",
        "one known public deterministic model pair, no formal rank or real-world causal generalization",
        "actual nominal model ledger paid physical flows; no equity price assignment",
        "zero-based formal trading days D0-D29; each symbol-day 24 actual windows; paid block=at least one actual matched trade in four windows",
        "Independent report/sentiment/anchor/RNG/intent/reservation/sizing formulas from externally admitted public rows and pre-action replay states; exact durable cancel/submit/receipt and actual paid role flow. Exchange implementation replay shared with attested wheel; outer separate all-account settlement, history, public projection and immutable source/admission required.",
        "one fixed prospective public-seed 20/100 matched deterministic model pair, independently reprocessed actual 840 ticks/all roles, physical/public/cut/fee/paid and order replay; absent support and contrary effect retained, not judged technical failure; no formal rank, blind skill, real-time hour or real-world generalization",
    } | {f"F{i:02}" for i in range(1, 21)}
    def validate(node: Any, depth: int = 0) -> None:
        require(depth <= 18, "unsafe deeply nested result")
        if type(node) is dict:
            require(len(node) <= 200, "unsafe oversized aggregate map")
            for key, item in node.items():
                lowered = key.lower()
                require(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,95}", key) is not None
                        and not any(word in lowered for word in (
                            "token", "password", "secret", "private_key", "absolute_path",
                            "raw_order", "raw_db", "private_raw", "order_id", "trade_id",
                            "participant_id", "account_id"))
                        and lowered != "snapshot"
                        and (lowered not in {"orders", "accounts"} or type(item) is int),
                        "unsafe result field")
                validate(item, depth+1)
        elif type(node) is list:
            require(len(node) <= 50, "unsafe raw array in safe aggregate")
            for item in node:
                validate(item, depth+1)
        elif type(node) is str:
            require(is_sha(node) or node in safe_text, "unsafe arbitrary text in safe result")
        else:
            require(node is None or type(node) is bool or type(node) is int,
                    "unsafe non-exact aggregate numeric value")
    validate(value)
    return value


def _copy_host_status(safe_root: Path, pair_root: Path, p: dict[str, Any], slot: int) -> None:
    source = pair_root / "safe-endogenous-slot-engine-status.json"
    if not source.is_file():
        return
    value = read_record(source, file_sha(source), lf=True)
    common = {"version", "cohort_sha256", "slot", "ranking_eligible", "score_eligible"}
    completed = common | {
        "host_status", "actual_completed_arms", "actual_market_windows",
        "actual_explicit_hold_decisions", "actual_db_bytes", "peak_sampled_process_rss_bytes",
        "peak_sampled_arm_workspace_bytes", "external_independent_causal_verification",
        "external_endogenous_actor_intent_replay", "full_hour_completed",
    }
    failed = common | {"phase", "exception_type", "completed_arms", "unattempted_arms", "status"}
    require(value.get("version") == "endogenous-public-study-hold-slot-runtime-v2"
            and value.get("cohort_sha256") == p["cohort_sha256"] and value.get("slot") == slot
            and value.get("ranking_eligible") is value.get("score_eligible") is False
            and set(value) in (completed, failed), "unexpected host aggregate scope")
    if set(value) == completed:
        require(value["host_status"] == "completed-engineering-only"
                and value["actual_completed_arms"] == list(ARMS)
                and value["full_hour_completed"] is False
                and value["external_independent_causal_verification"] == "pending"
                and value["external_endogenous_actor_intent_replay"] == "pending",
                "unexpected engine completion claim")
        for field, expected in (("actual_market_windows", 720), ("actual_explicit_hold_decisions", 180)):
            require(type(value[field]) is dict and set(value[field]) == set(ARMS)
                    and all(type(n) is int and n == expected for n in value[field].values()),
                    "actual host fixed coverage differs")
        for field in ("actual_db_bytes", "peak_sampled_process_rss_bytes", "peak_sampled_arm_workspace_bytes"):
            require(type(value[field]) is dict and set(value[field]) == set(ARMS)
                    and all(type(n) is int and 0 < n <= LIMIT_BYTES for n in value[field].values()),
                    "actual host resource aggregate unsafe")
    else:
        done, unattempted = value["completed_arms"], value["unattempted_arms"]
        require(value["status"] == "failed-host-attempt-retained-no-retry"
                and value["phase"] in ("H0", "H", "pre-effect-artifact-gate")
                and type(value["exception_type"]) is str and value["exception_type"].isidentifier()
                and len(value["exception_type"]) <= 80 and type(done) is list and type(unattempted) is list
                and all(x in ARMS for x in done + unattempted)
                and done == list(ARMS[:len(done)]) and unattempted == list(ARMS[2-len(unattempted):])
                and not set(done).intersection(unattempted),
                "unexpected host failure scope")
    write(safe_root / "safe-host-engine-status.json", source.read_bytes())


def _supervise(a: argparse.Namespace) -> None:
    require(os.environ.get("GITHUB_RUN_ATTEMPT") == "1", "no GitHub rerun permitted")
    p, owner, cohort, artifacts, _ = _load_frozen(a)
    roots = [a.output_root, a.private_root, a.safe_root, a.bundle]
    require(all(path.is_absolute() for path in roots)
            and all(left != right and left not in right.parents and right not in left.parents
                    for i, left in enumerate(roots) for right in roots[i+1:]),
            "distinct absolute bundle, private retention, raw, safe output roots required")
    helper = _helper(a.bundle)
    a.output_root.mkdir(mode=0o700)
    a.private_root.mkdir(mode=0o700)
    a.safe_root.mkdir(mode=0o700)
    logs = a.private_root / "logs"
    logs.mkdir(mode=0o700)
    pair_root = a.output_root / f"cohort-{cohort.expected_sha256}" / f"slot-{a.slot:02}"
    # Child creates only its deterministic slot in the already existing output root.
    host = helper._run_native_child(
        [sys.executable, "-I", "-B", str(Path(__file__)), "host", *_env_vars(a)],
        cwd=a.private_root, private_logs=logs, label="host", pair_root=pair_root,
        timeout=HOST_TIMEOUT,
    )
    good = host["actual_process_exit_code"] == 0 and host["failure"] is None
    if not good:
        record(a.safe_root / "safe-slot-status.json",
               _safe_supervisor_status(a, p, host, None, "host-failed-retained-no-retry"))
        _copy_host_status(a.safe_root, pair_root, p, a.slot)
        raise RuntimeError("actual host attempt failed; retained safe status")
    try:
        _copy_host_status(a.safe_root, pair_root, p, a.slot)
        require((a.safe_root / "safe-host-engine-status.json").is_file(), "missing actual host-engine status")
        inventory = {
            "version": INVENTORY_VERSION, "cohort_sha256": p["cohort_sha256"], "slot": a.slot,
            "actual_host_exit_code": host["actual_process_exit_code"], "files": _regular_tree(pair_root),
        }
        inv = a.private_root / "actual-slot-inventory.json"
        record(inv, inventory)
    except BaseException:
        record(a.safe_root / "safe-slot-status.json", _safe_supervisor_status(
            a, p, host, None, "host-result-rejected-retained-no-retry"))
        raise
    frozen = a.bundle / "frozen-plan"
    independent_result = a.private_root / "safe-independent-slot-result.json"
    verifier_dir = a.bundle / "external-verifier"
    verifier_path = verifier_dir / owner["verifier_entrypoint"]
    command = [
        sys.executable, "-I", "-B", "-c", VERIFIER_BOOTSTRAP,
        str(verifier_dir), str(verifier_path),
        "--slot-root", str(pair_root), "--slot", str(a.slot),
        "--design", str(frozen / "design.json"), "--design-sha256", p["design_sha256"],
        "--cohort", str(frozen / "cohort.json"), "--cohort-sha256", p["cohort_sha256"],
        "--inventory", str(inv), "--inventory-sha256", file_sha(inv),
        "--template", str(frozen / "public-template.json"),
        "--source-lock", str(frozen / "source-lock.json"), "--source-zip", str(artifacts.source_zip),
        "--host-wheel", str(artifacts.host_wheel), "--wheelhouse", str(artifacts.wheelhouse),
        "--runtime-hash-lock", str(artifacts.runtime_hash_lock), "--output", str(independent_result),
    ]
    verifier = helper._run_native_child(
        command, cwd=a.private_root, private_logs=logs, label="verifier",
        pair_root=pair_root, timeout=VERIFIER_TIMEOUT,
    )
    good = verifier["actual_process_exit_code"] == 0 and verifier["failure"] is None
    if not good:
        record(a.safe_root / "safe-slot-status.json", _safe_supervisor_status(
            a, p, host, verifier, "verifier-failed-retained-no-retry"))
        raise RuntimeError("actual verifier attempt failed; retained safe status")
    try:
        require(_regular_tree(pair_root) == inventory["files"], "verifier changed raw engine evidence")
        raw = independent_result.read_bytes()
        _verify_safe_result(raw, p, a.slot, file_sha(inv), cohort.slots[a.slot - 1].nominal.material.seed)
        write(a.safe_root / "safe-independent-slot-result.json", raw)
    except BaseException:
        # Preserve the observed zero process exit and explicit outer technical
        # rejection. Do not rewrite successful process exit into false evidence.
        record(a.safe_root / "safe-slot-status.json", _safe_supervisor_status(
            a, p, host, verifier, "verifier-result-rejected-retained-no-retry"))
        raise
    record(a.safe_root / "safe-slot-status.json", _safe_supervisor_status(
        a, p, host, verifier, "independently-replayed-engineering-slot"))


def _args(parser: argparse.ArgumentParser, names: tuple[str, ...]) -> None:
    for name in names:
        kind = str if name.endswith("sha256") else int if name == "slot" else Path
        parser.add_argument("--" + name.replace("_", "-"), required=True, type=kind)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True, dest="command")
    freeze = sub.add_parser("freeze")
    _args(freeze, ("bundle", "design", "design_sha256", "approval", "approval_sha256",
                   "spec_sha256", "template"))
    for cmd in ("host", "supervise"):
        child = sub.add_parser(cmd)
        _args(child, ("bundle", "precommit_sha256", "freeze_bundle", "freeze_bundle_sha256",
                      "bundle_manifest_sha256", "activation", "activation_sha256", "slot", "output_root"))
        if cmd == "supervise":
            _args(child, ("private_root", "safe_root"))
    a = parser.parse_args()
    if a.command == "freeze":
        _freeze(a)
    elif a.command == "host":
        _host(a)
    else:
        _supervise(a)


if __name__ == "__main__":
    main()

"""INERT native Windows public-known hold-pair freeze/host/supervisor driver.

No command runs on import. Freeze is a prospective source/plan preparation
with no exchange/DB I/O. Host/supervise require externally committed exact
precommit and separate owner activation envelope; never create either during
execution. Trusted synthetic engine only, not a hostile process sandbox.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import os
import platform
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path
from fractions import Fraction
from typing import Any, Final

from marketworld.control.process import bind_windows_job, terminate_tree
from marketworld.control.resources import sample_tree, workspace_size
from marketworld.scenarios.public_known_hold_pair import (
    KNOWN_BASELINE_LEDGER_SHA256, KNOWN_STIMULUS_SHA256, PublicKnownHoldPairV1, build_public_known_hold_pair_bytes,
    prepare_known_hold_pair_genesis, regenerate_known_hold_pair_fee_bytes,
)
from marketworld.scenarios.public_known_hold_runtime import run_public_known_hold_pair
from marketworld.scenarios.network_world import generate_nominal_physical_world
from marketworld.scenarios.runtime_source_lock_v1 import (
    ExpectedRuntimeArtifactsV1, RuntimeArtifactsV1, build_runtime_source_lock_v1,
    verify_runtime_source_lock_v1,
)

PRECOMMIT: Final = "marketworld-public-known-hold-pair-external-precommit-v1"
ACTIVATION: Final = "marketworld-public-known-hold-pair-native-activation-v1"
INVENTORY: Final = "marketworld-public-known-hold-pair-retained-inventory-v1"
RUNTIME_HASH_LOCK_SHA256: Final = "e71afbb5bab082075688fc431eed842754dd49a8b94c2ce3146357d0fa2ad0af"
RUNTIME_WHEELS: Final = 20
HOST_SOURCE_COMMIT: Final = "f1733a1bfb9fcb585a8c9145468eb2582d013d7d"
HOST_SOURCE_TREE: Final = "c123090bc43c367437ddc2bb6952364101430376"
VERIFIER_SHA256: Final = "2ba88b5efaea90ab69f8aede64e6e13e8a821ce2986e01cdde8fed935481712a"
VERIFIER_SOURCE_COMMIT: Final = "d8efc22f025a0b284e99881e8191161573e13c37"
VERIFIER_SOURCE_TREE: Final = "92233c8917eef34dcb7fc60ca4ddcf85e354aeb5"
METRICS_SHA256: Final = "72b23955ef336167e39181b87328d5b7dad46dde28adc215e92e9f88c702a770"
PRIOR_RUNTIME_ZIP_SHA256: Final = "28283a2cf8e4794644bbd335c1b908c98da4d6b7dd7cf714bfe465ad57e8f41d"
PRIOR_RUNTIME_MANIFEST_SHA256: Final = "f3621d58d392dd39ed14d160e4dc5aa6a8050ed27ca76abe9ffb5b6a00e410f0"
STAGE_A_APPROVAL: Final = "marketworld-public-known-hold-native-stage-a-owner-approval-v1"
LIMIT_BYTES: Final = 1 << 30
HOST_TIMEOUT_SECONDS: Final = 2700
VERIFIER_TIMEOUT_SECONDS: Final = 1800
CREATE_SUSPENDED: Final = 0x00000004
SAFE_SCOPE: Final = "one-public-known-accelerated-H0-H-hold-pair-no-blind-HTTP-LLM-rank"
# Source-capable immutable driver. Separate externally rooted approval
# records gate Stage A and Stage B; no mutable mode flag is flipped after freeze.
VERIFIER_BOOTSTRAP: Final = """import ast, hashlib, importlib.util, json, pathlib, sys, traceback
def require(ok, message):
    if not ok:
        raise ValueError(message)
v=pathlib.Path(sys.argv[1]); m=pathlib.Path(sys.argv[2]); expected_v=sys.argv[3]; expected_m=sys.argv[4]
require(sys.flags.isolated and sys.dont_write_bytecode and sys.flags.optimize==0,'actual isolated no-bytecode verifier required')
require(v.name=='verify_public_known_hold_pair_v1.py' and m.name=='public_known_hold_pair_metrics_v1.py' and v.parent==m.parent,'exact external verifier sibling paths differ')
reasons=set()
for path, expected, name in ((m,expected_m,'public_known_hold_pair_metrics_v1'),(v,expected_v,'public_known_hold_pair_verifier_v1')):
    require(path.is_file() and not path.is_symlink() and not path.is_junction(),'regular exact external verifier artifact required')
    raw=path.read_bytes(); require(hashlib.sha256(raw).hexdigest()==expected,'exact raw verifier artifact hash differs')
    for node in ast.walk(ast.parse(raw)):
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in ('require','ValueError','RuntimeError'):
            for arg in node.args:
                if isinstance(arg,ast.Constant) and type(arg.value) is str and 0<len(arg.value)<=300: reasons.add(arg.value)
    spec=importlib.util.spec_from_file_location(name,path); require(spec is not None,'exact external module spec absent')
    mod=importlib.util.module_from_spec(spec); sys.modules[name]=mod
    exec(compile(raw,str(path),'exec'),mod.__dict__)
sys.argv=[str(v),*sys.argv[5:]]
try:
    sys.modules['public_known_hold_pair_verifier_v1'].main()
except Exception as exc:
    # Only a literal reason from the exact hash-pinned source, not arbitrary
    # exception text, raw row, paths, tokens or traceback contents.
    if '--output' in sys.argv:
        out=pathlib.Path(sys.argv[sys.argv.index('--output')+1])
        name=type(exc).__name__
        if not name.replace('_','').isalnum() or len(name)>80:name='unmapped-exception'
        frames=[f for f in traceback.extract_tb(exc.__traceback__) if pathlib.Path(f.filename).name in (v.name,m.name)]
        last=frames[-1] if frames else None
        diag={'version':'public-known-independent-verifier-safe-red-v1','failure_class':name,
              'source_module':pathlib.Path(last.filename).name if last else None,'source_line':last.lineno if last else None,
              'controlled_reason':str(exc) if str(exc) in reasons else None}
        with (out.parent/'independent-verifier-failure.json').open('xb') as f:f.write(json.dumps(diag,sort_keys=True,separators=(',',':')).encode())
    raise
"""


FREEZE_ARG_ROLES: Final = (
    ("source-zip","RAW_HOST_SOURCE_ZIP"),("host-wheel","HOST_WHEEL"),("wheelhouse","RUNTIME_WHEELHOUSE"),
    ("runtime-hash-lock","RUNTIME_HASH_LOCK"),("artifact-spec","ACTUAL_SOURCE_ARTIFACT_SPEC"),
    ("expected-artifact-spec-sha256","ACTUAL_SOURCE_ARTIFACT_SPEC_SHA256"),("known-stimulus","EXACT_KNOWN_B0_FIXTURE"),
    ("verifier-script","EXTERNAL_VERIFIER"),("metrics-script","EXTERNAL_METRICS"),
    ("expected-verifier-sha256","EXTERNAL_VERIFIER_SHA256"),("expected-metrics-sha256","EXTERNAL_METRICS_SHA256"),
    ("stage-a-script","EXACT_STAGE_A_SCRIPT"),("stage-b-script","EXACT_STAGE_B_SCRIPT"),("stage-a-approval","EXTERNAL_STAGE_A_APPROVAL"),
    ("expected-stage-a-approval-sha256","EXTERNAL_STAGE_A_APPROVAL_SHA256"),("freeze-root","NEW_FROZEN_PLAN_ROOT"),
)
COMMON_EXECUTION_ARG_ROLES: Final = (
    ("freeze-root","FREEZE_ROOT"),("expected-precommit-sha256","EXTERNAL_PRECOMMIT_SHA256"),
    ("activation","OWNER_ACTIVATION"),("expected-activation-sha256","OWNER_ACTIVATION_SHA256"),
    ("freeze-bundle","RAW_FREEZE_BUNDLE"),("source-zip","RAW_HOST_SOURCE_ZIP"),("host-wheel","HOST_WHEEL"),
    ("wheelhouse","RUNTIME_WHEELHOUSE"),("runtime-hash-lock","RUNTIME_HASH_LOCK"),
    ("verifier-script","EXTERNAL_VERIFIER"),("metrics-script","EXTERNAL_METRICS"),
    ("stage-b-script","EXACT_STAGE_B_SCRIPT"),("pair-root","NEW_PAIR_ROOT"),
)
VERIFIER_ARG_ROLES: Final = (
    ("pair-root","NEW_PAIR_ROOT"),("precommit","EXTERNAL_PRECOMMIT"),
    ("expected-precommit-sha256","EXTERNAL_PRECOMMIT_SHA256"),
    ("inventory","ACTUAL_POST_HOST_EXIT_INVENTORY"),("expected-inventory-sha256","ACTUAL_POST_HOST_EXIT_INVENTORY_SHA256"),
    ("source-zip","RAW_HOST_SOURCE_ZIP"),("host-wheel","HOST_WHEEL"),("wheelhouse","RUNTIME_WHEELHOUSE"),
    ("runtime-hash-lock","RUNTIME_HASH_LOCK"),("output","NEW_INDEPENDENT_RESULT"),
)


def invocation_contract() -> dict[str, Any]:
    freeze=[x for name,role in FREEZE_ARG_ROLES for x in ("--"+name,"{"+role+"}")]
    common=[x for name,role in COMMON_EXECUTION_ARG_ROLES for x in ("--"+name,"{"+role+"}")]
    verifier=[x for name,role in VERIFIER_ARG_ROLES for x in ("--"+name,"{"+role+"}")]
    return {"version":"public-known-native-external-invocation-contract-v1",
            "runtime_target":"Windows-CPython3.12.10-x64-isolated-no-bytecode",
            "stage_a_freeze":["{RUNTIME_PYTHON}","-I","-B","{NATIVE_DRIVER}","freeze",*freeze],
            "supervisor":["{RUNTIME_PYTHON}","-I","-B","{NATIVE_DRIVER}","supervise",*common,
                          "--private-retention-root","{PRIVATE_RETENTION_ROOT}","--safe-output-root","{SAFE_OUTPUT_ROOT}"],
            "host":["{RUNTIME_PYTHON}","-I","-B","{NATIVE_DRIVER}","host",*common],
            "independent_verifier":["{RUNTIME_PYTHON}","-I","-B","-c","{VERIFIER_BOOTSTRAP}",
                                    "{EXTERNAL_VERIFIER}","{EXTERNAL_METRICS}",VERIFIER_SHA256,METRICS_SHA256,*verifier],
            "verifier_cli_smoke":["{RUNTIME_PYTHON}","-I","-B","-c","{VERIFIER_BOOTSTRAP}",
                                  "{EXTERNAL_VERIFIER}","{EXTERNAL_METRICS}",VERIFIER_SHA256,METRICS_SHA256,"--help"],
            "arm_order":["H0","H"],"trusted_process_job":"create-suspended-bind-kill-on-close-resume",
            "scope":SAFE_SCOPE}
 
def _require(ok: object, message: str) -> None:
    if not ok:
        raise ValueError(message)


def canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def file_sha(path: Path) -> str:
    _require(path.is_file() and not path.is_symlink() and not path.is_junction(), "exact regular artifact required")
    result = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024*1024), b""):
            result.update(block)
    return result.hexdigest()


def _hash(value: object) -> bool:
    return type(value) is str and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _read(path: Path, expected: str) -> dict[str, Any]:
    _require(_hash(expected) and file_sha(path) == expected, "exact external canonical artifact SHA differs")
    raw = path.read_bytes()
    value = json.loads(raw)
    _require(type(value) is dict and canonical(value) == raw, "noncanonical exact external artifact")
    return value


def _write(path: Path, raw: bytes) -> None:
    with path.open("xb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())


def _record(path: Path, value: object) -> None:
    _write(path, canonical(value))


def _native_target() -> None:
    _require(sys.platform == "win32" and platform.python_implementation() == "CPython"
             and sys.version_info[:3] == (3,12,10) and sys.maxsize > 2**32
             and platform.machine().lower() in ("amd64","x86_64")
             and sys.flags.isolated and sys.dont_write_bytecode and sys.flags.optimize==0,
             "actual Windows isolated CPython3.12.10 x64 -I -B required")


def _runtime_artifacts(a: argparse.Namespace) -> RuntimeArtifactsV1:
    return RuntimeArtifactsV1(a.source_zip, a.host_wheel, a.wheelhouse, a.runtime_hash_lock)


def _expected_runtime(value: object) -> ExpectedRuntimeArtifactsV1:
    _require(type(value) is dict and set(value) == {
        "source_commit", "source_tree", "source_zip_sha256", "host_wheel_sha256", "runtime_hash_lock_sha256",
    }, "exact external source-artifact schema differs")
    expected = ExpectedRuntimeArtifactsV1(**value)
    _require(expected.runtime_hash_lock_sha256 == RUNTIME_HASH_LOCK_SHA256
             and expected.source_commit == HOST_SOURCE_COMMIT and expected.source_tree == HOST_SOURCE_TREE,
             "trusted exact prior B0 runtime dependency lock required")
    return expected


def _verify_code_path(path: Path, expected: str) -> None:
    _require(_hash(expected) and file_sha(path) == expected, "actual frozen driver/verifier artifact differs")


def _prelaunch_nominal(pair: PublicKnownHoldPairV1, metrics_path: Path) -> tuple[bytes,bytes]:
    """Known public-seed nominal only, before any market, not a seed filter."""
    plan=pair.stimulus_plan(); command=plan.physical_command
    assert command is not None
    h0=generate_nominal_physical_world(pair.config)
    h=generate_nominal_physical_world(pair.config,physical_shock=command)
    targets=tuple(sorted(f.symbol for f in h0.firms if command.targets(f)))
    _require(len(targets)==4 and h0.firms==h.firms and h0.ledger_sha256==KNOWN_BASELINE_LEDGER_SHA256,
             "exact known nominal baseline/target universe")
    _verify_code_path(metrics_path,METRICS_SHA256)
    spec=importlib.util.spec_from_file_location("public_known_hold_pair_metrics_v1",metrics_path)
    _require(spec is not None and spec.loader is not None,"exact independent nominal metrics source unavailable")
    assert spec is not None and spec.loader is not None
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module
    raw_metrics=metrics_path.read_bytes(); _require(sha(raw_metrics)==METRICS_SHA256,"exact raw metrics source changed")
    exec(compile(raw_metrics,str(metrics_path),"exec"),module.__dict__)
    physical=module.check_truth_pair(h.truth,h0.truth,tuple(sorted(f.symbol for f in h.firms)),targets)
    days=tuple(sorted(set(range(3,6))|set(range(8,21))))
    rows=[]
    for role,world in (("H",h),("H0",h0)):
        for symbol in targets:
            for day in days:
                daily=world.truth[world.config.history_days+day]
                flow=[v for v in daily.flows if v.symbol==symbol]
                windows=tuple(v for v in world.trading if v.day==day)
                _require(len(flow)==1 and len(windows)==24 and tuple(v.window for v in windows)==tuple(range(24)),
                         "actual prelaunch nominal daily scope differs")
                marks=[dict(v.reference_ticks).get(symbol) for v in windows]
                _require(type(marks[0]) is int and marks[0]>0 and all(v==marks[0] for v in marks),
                         "exact supported daily prelaunch reference differs")
                r=flow[0]
                rows.append({"role":role,"symbol":symbol,"day":day,"produced_units":r.output_produced_units,
                    "paid_final_units":r.final_sold_units,"paid_intercompany_units":r.internal_sold_units,
                    "paid_final_minor":r.final_receipts_minor,"paid_intercompany_minor":r.internal_receipts_minor,
                    "reference_ticks":marks[0]})
    indexed={(r["role"],r["symbol"],r["day"]):r for r in rows}
    def refs(role,symbol,ds):
        return sum(indexed[role,symbol,d]["reference_ticks"] for d in ds)
    rel=[]
    for symbol in targets:
        _require(refs("H",symbol,(3,4,5))==refs("H0",symbol,(3,4,5)), "actual nominal matched pre-reference differs")
        # All periods contain exactly3 days, so ratio of sums equals ratio of daily means.
        contrast=(Fraction(refs("H",symbol,(10,11,12)),refs("H",symbol,(3,4,5)))
                 - Fraction(refs("H0",symbol,(10,11,12)),refs("H0",symbol,(3,4,5))))*10000
        rel.append(contrast)
    did=sum(rel,Fraction())/len(rel)
    quantity_changed=money_changed=0
    for symbol in targets:
        for day in range(8,18):
            left,right=indexed["H",symbol,day],indexed["H0",symbol,day]
            quantity_changed+=any(left[k]!=right[k] for k in ("paid_final_units","paid_intercompany_units"))
            money_changed+=any(left[k]!=right[k] for k in ("paid_final_minor","paid_intercompany_minor"))
    rows_raw=canonical(rows)
    result=canonical({"version":"public-known-prelaunch-nominal-materiality-v1","pair_sha256":pair.expected_sha256,
        "known_seed":pair.config.seed,"equal_target_symbols":list(targets),
        "H_nominal_ledger_sha256":h.ledger_sha256,"H0_nominal_ledger_sha256":h0.ledger_sha256,
        "nominal_rows_sha256":sha(rows_raw),"pre_days":[3,4,5],"post_days":[10,11,12],
        "reference_did_bp":{"numerator":did.numerator,"denominator":did.denominator},
        "intended_direction":(did>0)-(did<0),"target_effect_quantity_changed_rows":quantity_changed,
        "target_effect_payment_changed_rows":money_changed,"binding_at_10bp":bool(abs(did)>=10 and quantity_changed and money_changed),
        "actual_nominal_physical_flow_contrast":physical,
        "scope":"no-exchange-no-reroll-retain-even-nonbinding"})
    return result,rows_raw


def _verifier_command(a: argparse.Namespace) -> list[str]:
    _require(a.verifier_script.name=="verify_public_known_hold_pair_v1.py"
             and a.metrics_script.name=="public_known_hold_pair_metrics_v1.py"
             and a.verifier_script.parent==a.metrics_script.parent
             and {v.name for v in a.verifier_script.parent.iterdir()}=={a.verifier_script.name,a.metrics_script.name},
             "exact isolated external verifier two-file source directory differs")
    _verify_code_path(a.verifier_script,VERIFIER_SHA256)
    _verify_code_path(a.metrics_script,METRICS_SHA256)
    return [sys.executable,"-I","-B","-c",VERIFIER_BOOTSTRAP,str(a.verifier_script),str(a.metrics_script),
            VERIFIER_SHA256,METRICS_SHA256]


def _verify_stage_a_approval(a: argparse.Namespace) -> None:
    """Owner externally authorizes source/nominal freeze, never Stage B."""
    actual = _read(a.stage_a_approval,a.expected_stage_a_approval_sha256)
    expected = {
        "version":STAGE_A_APPROVAL,"scope":"no-exchange-no-market-public-known-nominal-freeze-only",
        "host_source_commit":HOST_SOURCE_COMMIT,"host_source_tree":HOST_SOURCE_TREE,
        "prior_runtime_artifact_id":18076524963,"prior_runtime_zip_sha256":PRIOR_RUNTIME_ZIP_SHA256,
        "prior_runtime_bundle_manifest_sha256":PRIOR_RUNTIME_MANIFEST_SHA256,
        "runtime_hash_lock_sha256":RUNTIME_HASH_LOCK_SHA256,
        "prior_native_harness_commit":"9f0f06f8f1ea667e771d4b86d7d7fee50f622693",
        "prior_native_harness_tree":"44765cd2658df1c4e3eba78b94d58effdeeb212f",
        "prior_native_harness_map_sha256":"38ee72735f01af7d0fd20fc508245a25f074185e1a6b19beedf87fd552c956e9",
        "native_driver_sha256":file_sha(Path(__file__)),"native_stage_a_script_sha256":file_sha(a.stage_a_script),
        "native_stage_b_script_sha256":file_sha(a.stage_b_script),
        "external_verifier_source_commit":VERIFIER_SOURCE_COMMIT,"external_verifier_source_tree":VERIFIER_SOURCE_TREE,
        "verifier_sha256":VERIFIER_SHA256,"metrics_sha256":METRICS_SHA256,
        "verifier_bootstrap_sha256":sha(VERIFIER_BOOTSTRAP.encode()),
        "invocation_contract_sha256":sha(canonical(invocation_contract())),
        "public_known_seed":314159265,"stimulus_sha256":KNOWN_STIMULUS_SHA256,
        "no_exchange_no_DB":True,"no_reroll":True,"stage_b_authorized":False,
    }
    _require(actual==expected,"separate exact external Stage A no-market authorization differs")


def freeze(a: argparse.Namespace) -> None:
    """Prospective native source lock and pair plans, never start an exchange."""
    _native_target()
    _verify_stage_a_approval(a)
    expected = _expected_runtime(_read(a.artifact_spec, a.expected_artifact_spec_sha256))
    artifacts = _runtime_artifacts(a)
    _require(a.expected_verifier_sha256==VERIFIER_SHA256 and a.expected_metrics_sha256==METRICS_SHA256,
             "exact independent verifier/metrics externally archived source required")
    _verify_code_path(a.verifier_script, a.expected_verifier_sha256)
    _verify_code_path(a.metrics_script, a.expected_metrics_sha256)
    _require(len(list(artifacts.wheelhouse.iterdir())) == RUNTIME_WHEELS, "exact trusted runtime wheel count")
    lock = build_runtime_source_lock_v1(
        artifacts, expected, tooling_metadata_only=(),
    )
    admitted = verify_runtime_source_lock_v1(lock, sha(lock), artifacts=artifacts, expected_artifacts=expected)
    _require(admitted.runtime_wheels_checked == RUNTIME_WHEELS, "actual source lock verified runtime wheel count")
    help_actual=subprocess.run([*_verifier_command(a),"--help"],capture_output=True,check=False,timeout=30)
    _require(help_actual.returncode==0 and all(k in help_actual.stdout for k in (
        b"--pair-root",b"--precommit",b"--expected-precommit-sha256",b"--inventory",
        b"--expected-inventory-sha256",b"--source-zip",b"--host-wheel",b"--wheelhouse",b"--runtime-hash-lock",b"--output",
    )), "actual FINAL native isolated verifier CLI invocation refused")
    stimulus = a.known_stimulus.read_bytes()
    _require(sha(stimulus) == KNOWN_STIMULUS_SHA256, "exact public B0 fixture differs")
    pair_raw = build_public_known_hold_pair_bytes(stimulus, expected_source_lock_sha256=sha(lock),
                                                  expected_artifacts=expected)
    pair = PublicKnownHoldPairV1(pair_raw, sha(pair_raw), stimulus, sha(lock), expected)
    # Freeze actual nominal baseline and fee opening before execution. This
    # uses known public seed only and never writes/advances an exchange.
    nominal_record,nominal_rows=_prelaunch_nominal(pair,a.metrics_script)
    files = {"source-lock.json":lock, "public-known-pair.json":pair_raw, "known-stimulus.json":stimulus,
             "prelaunch-nominal-record.json":nominal_record,"prelaunch-nominal-rows.json":nominal_rows}
    arms = {}
    for kind in ("H", "H0"):
        arm = pair.arm(kind)
        manifest, edition = regenerate_known_hold_pair_fee_bytes(arm)
        files[f"{kind}-manifest.json"], files[f"{kind}-edition.json"] = manifest, edition
        arms[kind] = {"arm_commitment":arm.commitment,"manifest_sha256":sha(manifest),"fee_edition_sha256":sha(edition)}
    _require(files["H-manifest.json"] == files["H0-manifest.json"]
             and files["H-edition.json"] != files["H0-edition.json"], "actual matched genesis/arm edition differs")
    precommit = {"version": PRECOMMIT, "pair_sha256":sha(pair_raw), "stimulus_sha256":sha(stimulus),
                 "source_lock_sha256":sha(lock), "source_artifacts":asdict(expected), "arms":arms,
                 "verifier_sha256":a.expected_verifier_sha256,"metrics_sha256":a.expected_metrics_sha256}
    precommit_raw = canonical(precommit)
    a.freeze_root.mkdir(mode=0o700)
    for name, raw in files.items():
        _write(a.freeze_root / name, raw)
    _write(a.freeze_root / "external-precommit.json", precommit_raw)
    _record(a.freeze_root / "safe-freeze-summary.json", {
        "version":"public-known-hold-native-freeze-summary-v1","source_admission":asdict(admitted),
        "precommit_sha256":sha(precommit_raw), "driver_sha256":file_sha(Path(__file__)),
        "actual_stage_a_approval_sha256":a.expected_stage_a_approval_sha256,
        "native_stage_b_script_sha256":file_sha(a.stage_b_script),
        "verifier_bootstrap_sha256":sha(VERIFIER_BOOTSTRAP.encode()),
        "invocation_contract":invocation_contract(),"invocation_contract_sha256":sha(canonical(invocation_contract())),
        "actual_isolated_verifier_help_exit_code":help_actual.returncode,
        "actual_isolated_verifier_help_sha256":sha(help_actual.stdout),
        "frozen_inputs_sha256":{name:sha(raw) for name,raw in files.items()},
        "verifier_sha256":a.expected_verifier_sha256,"metrics_sha256":a.expected_metrics_sha256,
        "scope":"preparation-only-no-exchange-no-market-approval-absent",
    })


def _precommit(a: argparse.Namespace) -> tuple[dict[str, Any], ExpectedRuntimeArtifactsV1]:
    p = _read(a.freeze_root / "external-precommit.json",a.expected_precommit_sha256)
    _require(set(p) == {"version","pair_sha256","stimulus_sha256","source_lock_sha256","source_artifacts",
                         "arms","verifier_sha256","metrics_sha256"} and p["version"] == PRECOMMIT
             and p["stimulus_sha256"] == KNOWN_STIMULUS_SHA256 and set(p["arms"]) == {"H","H0"}
             and p["verifier_sha256"]==VERIFIER_SHA256 and p["metrics_sha256"]==METRICS_SHA256
             and all(_hash(p[k]) for k in ("pair_sha256","source_lock_sha256","verifier_sha256","metrics_sha256")),
             "exact externally frozen pair precommit differs")
    for kind in ("H","H0"):
        row = p["arms"][kind]
        _require(type(row) is dict and set(row) == {"arm_commitment","manifest_sha256","fee_edition_sha256"}
                 and all(_hash(v) for v in row.values()), "exact externally frozen arm identity differs")
    return p, _expected_runtime(p["source_artifacts"])


def _activation(a: argparse.Namespace, p: dict[str, Any], expected: ExpectedRuntimeArtifactsV1) -> None:
    act = _read(a.activation, a.expected_activation_sha256)
    summary_path=a.freeze_root/"safe-freeze-summary.json"
    frozen_summary=_read(summary_path,file_sha(summary_path))
    frozen_driver_sha=file_sha(a.freeze_root.parent/"external-runner"/"native_driver.py")
    driver_sha=file_sha(Path(__file__))
    _require(frozen_driver_sha==driver_sha==frozen_summary.get("driver_sha256")
             and frozen_summary.get("precommit_sha256")==a.expected_precommit_sha256
             and _hash(frozen_summary.get("actual_stage_a_approval_sha256"))
             and frozen_summary.get("native_stage_b_script_sha256")==file_sha(a.stage_b_script)
             and frozen_summary.get("verifier_bootstrap_sha256")==sha(VERIFIER_BOOTSTRAP.encode())
             and frozen_summary.get("invocation_contract_sha256")==sha(canonical(invocation_contract()))
             and frozen_summary.get("actual_isolated_verifier_help_exit_code")==0
             and _hash(frozen_summary.get("actual_isolated_verifier_help_sha256"))
             and frozen_summary.get("source_admission",{}).get("lock_sha256")==p["source_lock_sha256"]
             and all(frozen_summary.get("source_admission",{}).get(k)==v for k,v in asdict(expected).items()),
             "actual independently retained Stage A driver/source/CLI-smoke identity differs")
    # This exact canonical record is authored and approved externally. NO
    # helper in this module creates it; source freeze cannot approve itself.
    target = {
        "version":ACTIVATION,"external_precommit_sha256":a.expected_precommit_sha256,
        "pair_sha256":p["pair_sha256"],"source_lock_sha256":p["source_lock_sha256"],
        "source_artifacts":asdict(expected),"freeze_bundle_sha256":file_sha(a.freeze_bundle),
        "freeze_bundle_manifest_sha256":file_sha(a.freeze_root.parent/"freeze-manifest.json"),
        "actual_stage_a_freeze_summary_sha256":file_sha(summary_path),
        "actual_stage_a_approval_sha256":frozen_summary["actual_stage_a_approval_sha256"],
        "native_driver_sha256":driver_sha,"stage_a_frozen_driver_sha256":frozen_driver_sha,
        "native_stage_b_script_sha256":file_sha(a.stage_b_script),
        "verifier_bootstrap_sha256":sha(VERIFIER_BOOTSTRAP.encode()),
        "invocation_contract_sha256":sha(canonical(invocation_contract())),
        "prelaunch_nominal_record_sha256":file_sha(a.freeze_root/"prelaunch-nominal-record.json"),
        "prelaunch_nominal_rows_sha256":file_sha(a.freeze_root/"prelaunch-nominal-rows.json"),
        "verifier_sha256":p["verifier_sha256"],"metrics_sha256":p["metrics_sha256"],
        "one_pair_only":True,"arm_order":["H0","H"],"no_reroll":True,
        "host_timeout_seconds":HOST_TIMEOUT_SECONDS,"independent_verifier_timeout_seconds":VERIFIER_TIMEOUT_SECONDS,
        "max_sampled_tree_rss_bytes":LIMIT_BYTES,"max_pair_workspace_bytes":LIMIT_BYTES,
        "max_per_arm_workspace_bytes":LIMIT_BYTES,"max_per_arm_db_bytes":LIMIT_BYTES,
        "scope":SAFE_SCOPE,"raw_market_artifact_upload_authorized":False,
    }
    _require(act == target, "separate exact owner activation identity differs")
    nominal=_read(a.freeze_root/"prelaunch-nominal-record.json",act["prelaunch_nominal_record_sha256"])
    _require(nominal.get("pair_sha256")==p["pair_sha256"] and nominal.get("nominal_rows_sha256")
             ==act["prelaunch_nominal_rows_sha256"] and type(nominal.get("binding_at_10bp")) is bool,
             "actual frozen prelaunch nominal pair/materiality differs")
    _verify_code_path(a.verifier_script,p["verifier_sha256"])
    _verify_code_path(a.metrics_script,p["metrics_sha256"])


def _inputs(a: argparse.Namespace, p: dict[str, Any], expected: ExpectedRuntimeArtifactsV1):
    files = {name: (a.freeze_root / name).read_bytes() for name in (
        "public-known-pair.json","known-stimulus.json","source-lock.json",
        "H-manifest.json","H-edition.json","H0-manifest.json","H0-edition.json")}
    _require(sha(files["public-known-pair.json"]) == p["pair_sha256"]
             and sha(files["known-stimulus.json"]) == p["stimulus_sha256"]
             and sha(files["source-lock.json"]) == p["source_lock_sha256"],
             "actual frozen raw pair/stimulus/source-lock bytes differ")
    pair = PublicKnownHoldPairV1(files["public-known-pair.json"], p["pair_sha256"],
                                 files["known-stimulus.json"], p["source_lock_sha256"], expected)
    result = {}
    for kind in ("H","H0"):
        row = p["arms"][kind]
        _require(pair.arm(kind).commitment == row["arm_commitment"], "actual arm commitment differs")
        result[kind] = prepare_known_hold_pair_genesis(pair, kind,
            source_lock_bytes=files["source-lock.json"],source_artifacts=_runtime_artifacts(a),
            manifest_bytes=files[f"{kind}-manifest.json"],manifest_sha256=row["manifest_sha256"],
            edition_bytes=files[f"{kind}-edition.json"],edition_sha256=row["fee_edition_sha256"])
    return result


def host(a: argparse.Namespace) -> None:
    _native_target()
    p, expected = _precommit(a)
    _activation(a,p,expected)
    _require(not a.pair_root.exists(),"output already exists; never rerun")
    arms = _inputs(a,p,expected)
    # Actual external owner approval, one frozen pair. No untrusted participant.
    run_public_known_hold_pair(a.pair_root,arms["H"],arms["H0"])


def _inventory(root: Path, pair_sha256: str, actual_exit: int) -> dict[str,Any]:
    _require(root.is_dir() and not root.is_symlink() and not root.is_junction(), "actual retained pair root absent")
    records = {}
    for parent, directories, filenames in os.walk(root,followlinks=False):
        for name in directories:
            d = Path(parent)/name
            _require(not d.is_symlink() and not d.is_junction(),"retained pair directory link")
        for name in filenames:
            path=Path(parent)/name
            relative=path.relative_to(root).as_posix()
            _require(path.is_file() and not path.is_symlink() and not path.is_junction()
                     and relative not in records,"retained pair file/reparse point")
            records[relative]={"bytes":path.stat().st_size,"sha256":file_sha(path)}
    return {"version":INVENTORY,"pair_sha256":pair_sha256,"actual_host_exit_code":actual_exit,
            "files":records}


def _run_native_child(command: list[str], *, cwd: Path, private_logs: Path, label: str,
                      pair_root: Path, timeout: int) -> dict[str,Any]:
    """Observed trusted process tree; Windows job cleanup before running child."""
    started=time.perf_counter()
    peak_rss=peak_pair=0
    peak_arms={"H":0,"H0":0}
    peak_db={"H":0,"H0":0}
    samples=0
    failure=None
    observed_exit=None
    # No arbitrary credentials or GitHub token inherited. Minimal ordinary
    # trusted runtime env; no entrant, no network auth or policy secret.
    allowed={"SYSTEMROOT","WINDIR","COMSPEC","PATH","PATHEXT","TEMP","TMP","USERPROFILE",
             "LOCALAPPDATA","APPDATA","HOMEDRIVE","HOMEPATH","PROCESSOR_ARCHITECTURE"}
    env={k:v for k,v in os.environ.items() if k.upper() in allowed}
    with (private_logs/f"{label}.stdout").open("xb") as stdout, (private_logs/f"{label}.stderr").open("xb") as stderr:
        proc=subprocess.Popen(command,cwd=cwd,env=env,stdin=subprocess.DEVNULL,stdout=stdout,stderr=stderr,
                              creationflags=CREATE_SUSPENDED,close_fds=True)
        close_job=None
        try:
            # Exact existing helper assigns KILL_ON_JOB_CLOSE then resumes;
            # not a sandbox, only trusted host/verifier lifecycle safety.
            close_job=bind_windows_job(proc.pid)
            while proc.poll() is None:
                measured=sample_tree(proc.pid)
                if measured is not None:
                    samples+=1; peak_rss=max(peak_rss,measured.rss_bytes)
                if pair_root.is_dir():
                    peak_pair=max(peak_pair,workspace_size(pair_root))
                    for kind in ("H","H0"):
                        arm=pair_root/kind
                        if arm.is_dir():
                            peak_arms[kind]=max(peak_arms[kind],workspace_size(arm))
                            db=arm/"full.sqlite3"
                            if db.is_file():peak_db[kind]=max(peak_db[kind],db.stat().st_size)
                if (peak_rss>LIMIT_BYTES or peak_pair>LIMIT_BYTES
                    or max(peak_arms.values(),default=0)>LIMIT_BYTES
                    or max(peak_db.values(),default=0)>LIMIT_BYTES):
                    failure="resource-limit-observed"; break
                if time.perf_counter()-started>timeout:
                    failure="wall-time-limit"; break
                time.sleep(0.5)
            if failure is not None:
                terminate_tree(proc.pid)
            observed_exit=proc.wait(timeout=30)
        except BaseException:
            failure=failure or "native-supervision-failed"
            if proc.poll() is None:
                terminate_tree(proc.pid)
            observed_exit=proc.wait(timeout=30)
        finally:
            if close_job is not None:close_job()
    if pair_root.is_dir():
        peak_pair=max(peak_pair,workspace_size(pair_root))
        for kind in ("H","H0"):
            arm=pair_root/kind
            if arm.is_dir():
                peak_arms[kind]=max(peak_arms[kind],workspace_size(arm))
                db=arm/"full.sqlite3"
                if db.is_file():peak_db[kind]=max(peak_db[kind],db.stat().st_size)
    if (not samples or peak_rss>LIMIT_BYTES or peak_pair>LIMIT_BYTES
            or max(peak_arms.values(),default=0)>LIMIT_BYTES or max(peak_db.values(),default=0)>LIMIT_BYTES):
        failure=failure or "resource-evidence-missing-or-limit"
    return {"label":label,"actual_process_exit_code":observed_exit,"resource_samples":samples,
            "peak_sampled_tree_rss_bytes":peak_rss,"peak_pair_workspace_bytes":peak_pair,
            "peak_per_arm_workspace_bytes":peak_arms,"peak_per_arm_db_bytes":peak_db,
            "wall_seconds":time.perf_counter()-started,"failure":failure,
            "measurement_scope":"sampled-trusted-process-tree-and-disk-not-hard-isolation"}


def _common_args(a: argparse.Namespace) -> list[str]:
    return [x for name,_ in COMMON_EXECUTION_ARG_ROLES
            for x in ("--"+name,str(getattr(a,name.replace("-","_"))))]


_PROOF_KEYS: Final = {
    "arm_kind","actual_completed_tick","actual_market_windows","actual_explicit_hold_applications",
    "actual_own_actions","actual_own_fills","verified_paid_cut_count","actual_paid_fee_minor","actual_cash_minor",
    "actual_independent_system_fee_minor","actual_all_history_formal_trades","actual_formal_trades",
    "actual_formal_volume","actual_formal_turnover_minor","independently_verified_history_bars_sha256",
    "history_counts","semantic_pre_effect_paid_accounts_sha256","semantic_pre_effect_public_sha256",
    "semantic_pre_effect_actor_sha256","full_projection_verified","prior_day_maps",
    "H_accepted_physical_branch","H0_verified_actual_null_boundary","sealed_db_sha256","sealed_db_bytes",
}


def _count(value: object) -> bool:
    return type(value) is int and value >= 0


def _ratio(value: object, *, nullable: bool) -> bool:
    if value is None:
        return nullable
    return (type(value) is dict and set(value)=={"numerator","denominator"}
            and type(value["numerator"]) is int and type(value["denominator"]) is int and value["denominator"]>0)


def _safe_independent_result(a: argparse.Namespace, result: Path, p: dict[str,Any],
                             inventory_sha256: str) -> bytes:
    """Exact allowlist for pinned independent verifier aggregate, no raw record."""
    raw=result.read_bytes()
    v=json.loads(raw)
    _require(type(v) is dict and canonical(v)+b"\n"==raw and set(v)=={
        "version","status","pair_sha256","precommit_sha256","inventory_sha256","public_known_seed",
        "H","H0","actual_market_causal_model_contrast","actual_nominal_physical_flow_contrast",
        "ranking_eligible","score_eligible","HTTP_session","terminal_HTTP_ACK","LLM_participant",
        "full_hour_completed","scope",
    } and v["version"]=="marketworld-public-known-hold-pair-independent-evidence-v1"
      and v["status"]=="independent-actual-public-known-pair-verified-unranked"
      and v["pair_sha256"]==p["pair_sha256"] and v["precommit_sha256"]==a.expected_precommit_sha256
      and v["inventory_sha256"]==inventory_sha256 and v["public_known_seed"]==314159265
      and all(v[k] is False for k in ("ranking_eligible","score_eligible","HTTP_session","LLM_participant","full_hour_completed"))
      and v["terminal_HTTP_ACK"] is None
      and v["scope"]=="one actual known-seed matched deterministic model engineering causal response; full projection means chain/action order/quote/tape/all-account settlement, not regeneration of every background policy choice; post-effect role summaries are hash-bound diagnostics; no blind or real-world generalization",
      "independent actual safe result scope or identity differs")
    proof_hashes={"independently_verified_history_bars_sha256","semantic_pre_effect_paid_accounts_sha256",
                  "semantic_pre_effect_public_sha256","semantic_pre_effect_actor_sha256","sealed_db_sha256"}
    proof_flags={"full_projection_verified","H_accepted_physical_branch","H0_verified_actual_null_boundary"}
    for side in ("H","H0"):
        row=v[side]
        _require(type(row) is dict and set(row)==_PROOF_KEYS and row["arm_kind"]==side
            and row["actual_completed_tick"]==841 and row["actual_market_windows"]==720
            and row["actual_explicit_hold_applications"]==180 and row["verified_paid_cut_count"]==181
            and row["actual_cash_minor"]==100_000_000 and row["prior_day_maps"]==30
            and row["actual_own_actions"]==row["actual_own_fills"]==row["actual_paid_fee_minor"]==0
            and row["full_projection_verified"] is True
            and row["H_accepted_physical_branch"] is (side=="H")
            and row["H0_verified_actual_null_boundary"] is (side=="H0")
            and all(_hash(row[k]) for k in proof_hashes)
            and all(_count(row[k]) for k in _PROOF_KEYS-proof_hashes-proof_flags-{"arm_kind","history_counts"})
            and type(row["history_counts"]) is dict and all(type(k) is str and 0<len(k)<64
                and k.replace("_","").isalnum() and _count(x) for k,x in row["history_counts"].items()),
            "independent actual arm aggregate proof schema differs")
    market=v["actual_market_causal_model_contrast"]
    _require(type(market) is dict and set(market)=={"version","semantic_pre_effect_equal",
        "pre_effect_market_windows","pre_effect_tick","target_symbols","non_target_symbols","non_target_interpretation","periods","scope"}
        and market["version"]=="public-known-hold-pair-causal-metrics-v1"
        and market["semantic_pre_effect_equal"] is True and market["pre_effect_market_windows"]==192
        and market["pre_effect_tick"]==312
        and market["non_target_interpretation"]=="descriptive network spillover, not untreated control basket"
        and market["scope"]=="one known public deterministic model pair, no formal rank or real-world causal generalization",
        "actual market safe contrast scope differs")
    target,other=market["target_symbols"],market["non_target_symbols"]
    _require(type(target) is list and type(other) is list and len(target)==4 and len(other)==16
             and set(target).isdisjoint(other) and set(target+other)=={f"F{i:02d}" for i in range(1,21)},
             "actual safe aggregate symbol set differs")
    periods={"effective_before_public":[8,9],"after_public":[10,11,12],
             "whole_effective":list(range(8,18)),"recovery":[18,19,20]}
    _require(type(market["periods"]) is dict and set(market["periods"])==set(periods),"safe period set differs")
    for label,ds in periods.items():
        row=market["periods"][label]
        _require(type(row) is dict and set(row)=={"days","target","non_target","per_symbol"} and row["days"]==ds,
                 "actual safe period schema differs")
        for group,n in (("target",4),("non_target",16)):
            g=row[group]
            _require(type(g) is dict and set(g)=={"expected_symbols","covered_symbols","paired_return_delta_bps",
                "reference_paired_return_delta_bps"} and g["expected_symbols"]==n
                and _count(g["covered_symbols"]) and g["covered_symbols"]<=n
                and _ratio(g["paired_return_delta_bps"],nullable=True)
                and (g["paired_return_delta_bps"] is None)==(g["covered_symbols"]!=n)
                and _ratio(g["reference_paired_return_delta_bps"],nullable=False),"actual safe grouped aggregate differs")
        _require(type(row["per_symbol"]) is dict and set(row["per_symbol"])==set(target+other),"safe symbol map differs")
        for value in row["per_symbol"].values():
            _require(type(value) is dict and set(value)=={"pre_equal","H","H0","paired_return_delta_bps",
                "reference_paired_return_delta_bps"} and _ratio(value["paired_return_delta_bps"],nullable=True)
                and _ratio(value["reference_paired_return_delta_bps"],nullable=False),"actual safe symbol contrast differs")
            for side,d in (("pre_equal",[3,4,5]),("H",ds),("H0",ds)):
                q=value[side]
                _require(type(q) is dict and set(q)=={"days","covered","volume","turnover","trades","vwap","reference"}
                    and q["days"]==d and all(_count(q[k]) for k in ("covered","volume","turnover","trades"))
                    and q["covered"]<=len(d) and _ratio(q["vwap"],nullable=True)
                    and (q["vwap"] is None)==(q["covered"]!=len(d))
                    and _ratio(q["reference"],nullable=False),"actual safe daily aggregate differs")
    pre=json.loads((a.freeze_root/"prelaunch-nominal-record.json").read_bytes())
    _require(v["actual_nominal_physical_flow_contrast"]==pre["actual_nominal_physical_flow_contrast"]
             and target==pre["equal_target_symbols"]
             and market["periods"]["after_public"]["target"]["reference_paired_return_delta_bps"]
                 ==pre["reference_did_bp"],"actual independent nominal contrast differs from frozen ex ante")
    return raw


def _safe_host_failure(pair_root: Path, pair_sha256: str, host_status: object) -> dict[str,Any]:
    """Literal host-written neutral failures only; don't expose arbitrary logs."""
    result={"actual_root_exists":pair_root.is_dir(),"actual_pair_failure":None,"actual_arm_failures":{}}
    if not pair_root.is_dir():
        result["observed_scope"]="no-output-root-after-actual-attempt" if host_status is not None else "no-host-process-record"
        return result
    pair_phases={"H0","H","pre-effect-artifact-gate"}
    arm_phases={"frozen-prepared-known-arm","actual-bound-genesis","actual-bound-history",
                "actual-formal-hold-windows","seal-and-independent-recovery","independent-actual-fee-proof"}
    candidates=[(pair_root/"private-known-pair-failure.json",None,pair_phases)]
    candidates.extend((pair_root/side/"private-known-arm-failure.json",side,arm_phases) for side in ("H","H0"))
    for path,side,phases in candidates:
        if not path.is_file():continue
        try:
            _require(not path.is_symlink() and not path.is_junction() and path.stat().st_size<=65536,"neutral host failure regular bounded file required")
            raw=path.read_bytes();v=json.loads(raw)
            keys={"version","pair_sha256","phase","exception_type","ranking_eligible"}
            if side is not None:keys.add("arm_kind")
            reason=v.get("exception_type")
            _require(type(v) is dict and canonical(v)+b"\n"==raw and set(v)==keys
                and v["version"]=="marketworld-public-known-hold-pair-engine-runtime-v1"
                and v["pair_sha256"]==pair_sha256 and v["ranking_eligible"] is False
                and v["phase"] in phases and type(reason) is str and 0<len(reason)<=80
                and reason.replace("_","").isalnum() and (side is None or v["arm_kind"]==side),
                "host failure record not exact neutral schema")
            if side is None:result["actual_pair_failure"]=v
            else:result["actual_arm_failures"][side]=v
        except (ValueError,OSError,TypeError,AttributeError):
            result["invalid_neutral_failure_record"]=True
    result["observed_scope"]="actual-private-output-present"
    return result


def _safe_verifier_failure(path: Path, a: argparse.Namespace) -> dict[str,Any] | None:
    if not path.is_file():return None
    try:
        _require(not path.is_symlink() and not path.is_junction() and path.stat().st_size<=65536,"neutral verifier failure file differs")
        reasons=set()
        for source,expected in ((a.verifier_script,VERIFIER_SHA256),(a.metrics_script,METRICS_SHA256)):
            raw_source=source.read_bytes();_require(sha(raw_source)==expected,"exact failure reason source differs")
            for node in ast.walk(ast.parse(raw_source)):
                if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in ("require","ValueError","RuntimeError"):
                    for arg in node.args:
                        if isinstance(arg,ast.Constant) and type(arg.value) is str and 0<len(arg.value)<=300:reasons.add(arg.value)
        raw=path.read_bytes();v=json.loads(raw)
        _require(type(v) is dict and canonical(v)==raw and set(v)=={"version","failure_class","source_module",
                    "source_line","controlled_reason"} and v["version"]=="public-known-independent-verifier-safe-red-v1"
                 and type(v["failure_class"]) is str and 0<len(v["failure_class"])<=80
                 and v["failure_class"].replace("_","").replace("-","").isalnum()
                 and v["source_module"] in (None,"verify_public_known_hold_pair_v1.py","public_known_hold_pair_metrics_v1.py")
                 and (v["source_line"] is None or _count(v["source_line"]))
                 and (v["controlled_reason"] is None or type(v["controlled_reason"]) is str and v["controlled_reason"] in reasons),
                 "actual neutral independent verifier failure schema differs")
        return v
    except (ValueError,OSError,TypeError,AttributeError):
        return {"version":"public-known-independent-verifier-safe-red-v1","invalid_neutral_failure_record":True}


def _separate_roots(a: argparse.Namespace) -> None:
    fresh=(a.pair_root,a.private_retention_root,a.safe_output_root)
    resolved=[v.resolve(strict=False) for v in fresh]
    _require(all(not v.exists() and v.parent.is_dir() and not v.parent.is_symlink()
                 and not v.parent.is_junction() for v in fresh), "actual fresh distinct output roots required")
    for i,left in enumerate(resolved):
        for right in resolved[i+1:]:
            _require(not left.is_relative_to(right) and not right.is_relative_to(left),
                     "pair, verifier private and safe roots must not overlap")
        for artifact in (a.freeze_root,a.freeze_bundle,a.source_zip,a.host_wheel,a.wheelhouse,
                         a.runtime_hash_lock,a.verifier_script,a.metrics_script,a.stage_b_script,a.activation):
            right=artifact.resolve(strict=True)
            _require(not left.is_relative_to(right) and not right.is_relative_to(left),
                     "actual retained pair/output must not overlap immutable input artifacts")


def supervise(a: argparse.Namespace) -> None:
    _native_target()
    p, expected = _precommit(a)
    _activation(a,p,expected)
    _require(not a.pair_root.exists(), "actual pair root already exists; no rerun")
    _separate_roots(a)
    private=a.private_retention_root
    safe=a.safe_output_root
    private.mkdir(mode=0o700);safe.mkdir(mode=0o700)
    _write(safe/"safe-prelaunch-nominal-record.json",(a.freeze_root/"prelaunch-nominal-record.json").read_bytes())
    driver=Path(__file__).resolve()
    cwd=private.resolve()
    status={"version":"public-known-native-pair-supervision-v1","scope":SAFE_SCOPE,
            "pair_sha256":p["pair_sha256"],"external_precommit_sha256":a.expected_precommit_sha256,
            "activation_sha256":a.expected_activation_sha256,"actual_host":None,"actual_verifier":None,
            "retained_inventory_sha256":None,"verifier_result_sha256":None,
            "external_independent_verification":False,"ranking_eligible":False,"full_hour_completed":False}
    try:
        _record(private/"native-attempt.json",{"scope":SAFE_SCOPE,"activation_sha256":a.expected_activation_sha256,
            "pair_sha256":p["pair_sha256"],"driver_sha256":file_sha(driver),"no_reroll":True})
        status["actual_host"]=_run_native_child([sys.executable,"-I","-B",str(driver),"host",*_common_args(a)],
            cwd=cwd,private_logs=private,label="host",pair_root=a.pair_root,timeout=HOST_TIMEOUT_SECONDS)
        if a.pair_root.is_dir():
            inv=_inventory(a.pair_root,p["pair_sha256"],status["actual_host"]["actual_process_exit_code"])
            inventory=private/"retained-inventory.json"
            _record(inventory,inv);status["retained_inventory_sha256"]=sha(canonical(inv))
        _require(status["actual_host"]["actual_process_exit_code"]==0 and status["actual_host"]["failure"] is None
                 and status["retained_inventory_sha256"] is not None, "actual host RED/no independently retained root")
        verifier_out=private/"independent-verifier-result.json"
        verifier_command=[*_verifier_command(a),
            "--pair-root",str(a.pair_root),"--precommit",str(a.freeze_root/"external-precommit.json"),
            "--expected-precommit-sha256",a.expected_precommit_sha256,
            "--inventory",str(inventory),"--expected-inventory-sha256",status["retained_inventory_sha256"],
            "--source-zip",str(a.source_zip),"--host-wheel",str(a.host_wheel),"--wheelhouse",str(a.wheelhouse),
            "--runtime-hash-lock",str(a.runtime_hash_lock),"--output",str(verifier_out)]
        status["actual_verifier"]=_run_native_child(verifier_command,cwd=cwd,private_logs=private,
            label="independent-verifier",pair_root=a.pair_root,timeout=VERIFIER_TIMEOUT_SECONDS)
        _require(status["actual_verifier"]["actual_process_exit_code"]==0 and status["actual_verifier"]["failure"] is None
                 and verifier_out.is_file(), "actual independent verifier RED")
        _require(_inventory(a.pair_root,p["pair_sha256"],0)==inv,"verifier modified retained actual market artifacts")
        status["verifier_result_sha256"]=file_sha(verifier_out)
        raw_safe=_safe_independent_result(a,verifier_out,p,status["retained_inventory_sha256"])
        _write(safe/"safe-independent-causal-result.json",raw_safe)
        status["external_independent_verification"]=True
    except BaseException as exc:
        status["failure_class"]=type(exc).__name__
        status["actual_host_failure"]=_safe_host_failure(a.pair_root,p["pair_sha256"],status["actual_host"])
        status["actual_independent_verifier_failure"]=_safe_verifier_failure(private/"independent-verifier-failure.json",a)
        raise
    finally:
        _record(safe/"safe-native-pair-status.json",status)


def _artifact_args(parser: argparse.ArgumentParser) -> None:
    for name in ("source-zip","host-wheel","wheelhouse","runtime-hash-lock","freeze-root",
                 "verifier-script","metrics-script"):
        parser.add_argument("--"+name,type=Path,required=True)


def _execution_args(parser: argparse.ArgumentParser) -> None:
    _artifact_args(parser)
    for name in ("activation","freeze-bundle","pair-root","stage-b-script"):
        parser.add_argument("--"+name,type=Path,required=True)
    for name in ("expected-activation-sha256","expected-precommit-sha256"):
        parser.add_argument("--"+name,required=True)


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="verb",required=True)
    f=sub.add_parser("freeze");_artifact_args(f)
    for name in ("artifact-spec","known-stimulus","stage-a-script","stage-b-script","stage-a-approval"):
        f.add_argument("--"+name,type=Path,required=True)
    for name in ("expected-artifact-spec-sha256","expected-verifier-sha256","expected-metrics-sha256","expected-stage-a-approval-sha256"):
        f.add_argument("--"+name,required=True)
    h=sub.add_parser("host");_execution_args(h)
    s=sub.add_parser("supervise");_execution_args(s)
    s.add_argument("--private-retention-root",type=Path,required=True)
    s.add_argument("--safe-output-root",type=Path,required=True)
    a=parser.parse_args()
    # Resolve all paths in original caller context before child cwd changes.
    for name,value in vars(a).items():
        if isinstance(value,Path):setattr(a,name,value.absolute())
    {"freeze":freeze,"host":host,"supervise":supervise}[a.verb](a)


if __name__=="__main__":
    main()

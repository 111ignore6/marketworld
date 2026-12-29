"""Inert hosted-Windows trusted-local participant launch/replay seam.

No work happens on import. Freeze requires an externally committed preseed
design and explicit no-exchange approval; four sessions share one typed H
economic core. Actual launch requires separate exact block activation.
One fresh private Windows owner/SYSTEM subtree and one participant process
per session. No same-owner/admin/hostile-process sandbox claim.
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
import time
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

LABELS = ("HOLD", "A", "B", "RANDOM")
PROFILE = "endogenous-public-value-v1"
LOCAL_PROFILE = "endogenous-local-participant-v1"
LOCAL_FORMAL_GROUP_POLICY_SHA256 = "d6621fa5ae3275bafd8a5cba1c7899e451c90c8f8151e13a0f96ca9e8bb50ad3"
DESIGN_VERSION = "marketworld-endogenous-local-public-block-design-v1"
FRESH_DESIGN_VERSION = "marketworld-endogenous-local-public-fresh-block-design-v2"
APPROVAL_VERSION = "marketworld-endogenous-local-block-freeze-approval-v1"
BLOCK_VERSION = "marketworld-endogenous-local-frozen-block-v1"
ACTIVATION_VERSION = "marketworld-endogenous-local-block-activation-v1"
DIAGNOSTIC_DESIGN_VERSION="marketworld-endogenous-local-A-technical-reproduction-design-v5"
DIAGNOSTIC_APPROVAL_VERSION="marketworld-endogenous-local-A-technical-reproduction-freeze-approval-v5"
DIAGNOSTIC_BLOCK_VERSION="marketworld-endogenous-local-A-technical-reproduction-frozen-v5"
DIAGNOSTIC_ACTIVATION_VERSION="marketworld-endogenous-local-A-technical-reproduction-activation-v5"
DIAGNOSTIC_SCOPE="one-A-only-known-material-technical-reproduction"
DIAGNOSTIC_HOST_COMMIT="2d1b98c4c33e10dd36eae12406fc0207dd77ea10"
DIAGNOSTIC_HOST_TREE="45ca96ce07317fed2455ac56f73234b463af8368"
ORIGINAL_A_POLICY={"label":"A","policy_commit":"07f84ffc4ec5128a0ef19fe770f44ff7fb04a406",
                   "policy_sha256":"8baebae3bd358783ffd696c443087a9b0f4bf8eecf20e2382126c6baa7ab0239"}
FRESH_FIXED_POLICIES=[
    {"label":"HOLD","policy_commit":"de226a6b90edc8bd64811f17563155742f29f431",
     "policy_sha256":"ee8f56ab57da0bcb39556318df23dcde1d65ac4a5291c6584ee2a128d7738ca7"},
    {"label":"A","policy_commit":"07f84ffc4ec5128a0ef19fe770f44ff7fb04a406",
     "policy_sha256":"8baebae3bd358783ffd696c443087a9b0f4bf8eecf20e2382126c6baa7ab0239"},
    {"label":"B","policy_commit":"ad4c424679f3861cd5c10eb58d073286c869a8c8",
     "policy_sha256":"4c1496dc64db673969cbbd3bb7f64fc300fafa17caec276282b0d130c4e71d9f"},
    {"label":"RANDOM","policy_commit":"de226a6b90edc8bd64811f17563155742f29f431",
     "policy_sha256":"036150ecaa7736d011e3062b226e6d7069f3df77be468807c9e2a8d8ef7b1317"},
]
FRESH_SDK_SHA256="f01cb96dc85588888260f3b7820bf23480ec46870e0f362e19b483f94bb1a9c8"
# Exact independently verified V5 actual safe readback, admitted once by root.
# This source still cannot launch exchange through its inert templates.
FRESH_A_REQUIRED_RUN_ID=52538927785
FRESH_A_REQUIRED_RUN_HEAD="bf834f92a4a93fe94ccf17bcbd9c7c31ff0c9f47"
FRESH_A_REQUIRED_BLOCK_SHA256="bf9bc1b68fdc66b28a15a8a201101b2384ed646a44922cbc21d314582fd0d240"
FRESH_A_REQUIRED_DESIGN_SHA256="dd991176c2a07fcd0ae8605323e9711c80012d4fdd993c5c65463f8ac14db3d4"
FRESH_PRIMARY_COMMIT="e5b003ca382d08dd2ac888b52a7cd677b7a98378"
FRESH_PRIMARY_BUNDLE_SHA256="6765c364ebae6dfe4c8155383431f174394b9c5d32590522fa2bedced118c19e"
FRESH_A_GREEN:dict[str,Any]|None={"run_id":52538927785,"run_head":"bf834f92a4a93fe94ccf17bcbd9c7c31ff0c9f47","design_sha256":"dd991176c2a07fcd0ae8605323e9711c80012d4fdd993c5c65463f8ac14db3d4","block_sha256":"bf9bc1b68fdc66b28a15a8a201101b2384ed646a44922cbc21d314582fd0d240","readback_commit":"09dcda036e90a4b7207a3a37bfa303b830ce7067","safe_status_sha256":"f3fd51140a78ce74c2b62a74fa98abd2a2fc2c856a99d7a23152dec758ac0e4f","primary_sha256":"1d94739cb3f1eefb5cbe74bb2f95f1377d395afadc1a98331231de63a34c96e1","selector_sha256":"52db2f8317576dbcd32ae8281b70025a8193dbe5b0cb5cee26e3b50c2fd15063"}
ORIGINAL_MATERIAL={"seed":1493478953,"nonce":"611e169d592038328ffb98da6f186175d5e33a2a21e3dc0a982d1ff4aaa487f8","counter":0}
ORIGINAL_REPRODUCTION={
    "original_run_id":52465101195,"original_job_id":162303064941,"original_run_head":"3acdc4a34ecc1eaf046b36bba395ceedc1294c2a",
    "original_design_sha256":"b6ce93bb0375ac4d1d6118c45a903ed70a6306e964091a77b6c6e6a7adcd5464",
    "original_block_sha256":"717404721d62ef213bbd671479f81dbaae677cb6a5d075f2e33f538274904ae9",
    "original_A_precommit_sha256":"96bb78b00a08bce2aa4fe2dac7941d39f77dd4be8c24a99f8ed95103634ae109",
    "original_A_safe_status_sha256":"305fe89ecab1bbb730f1792cc14a7f912da6845495832a4233fe41dd47528376",
    "original_A_safe_zip_sha256":"c6b6a2b356c638b9e0b652f4f55e50725c3769b67fe62afbcb9530c509f72390",
    "original_A_artifact_id":18122671339,"original_wave_status_sha256":"53cf4fe21d7f6c58275682a0382394526443b2f9c079f80cadee521b578d9440",
    "original_wave_safe_zip_sha256":"ff334f53509ad8aebbb425fe14ed4570ffcfc7a458f90051a8746d0c595f2d27",
    "original_wave_artifact_id":18121124765,"original_HOLD_state":"verified","original_A_state":"technical_failed",
    "original_B_state":"unattempted","original_RANDOM_state":"unattempted",
    "original_safe_readback_commit":"2fcbe9d7389c3de1e269002c0f92189c54eef531",
    "prior_diagnostic_run_id":52471460130,"prior_diagnostic_job_id":162323891925,
    "prior_diagnostic_artifact_id":18124364429,
    "prior_diagnostic_A_safe_status_sha256":"16cc58bb3c4aeae94a7123150f64dbe4fec4caf30bfc35936012240ccf20d487",
    "prior_diagnostic_A_safe_zip_sha256":"fa6c887f5389ed952ddbc2df839d70e43360a52ba29a286c384c0603f8c071f3",
    "prior_diagnostic_safe_readback_commit":"c88c45fb53662346521a967fd6e80cd3ad902dcc",
    "prior_diagnostic_A_state":"technical_failed",
    "prior_diagnostic_block_sha256":"8102fc918020c02fdfa41448791e56e7d72794fca440020b5931b856f6b80d64",
    "prior_digest_confirmation_run_id":52520034170,
    "prior_digest_confirmation_safe_artifact_id":18144884683,
    "prior_digest_confirmation_status_sha256":"5a0e4831f2ee1f9808ffe302de9b56a0e2f9f3fbfb58dad829f086e31387bcf9",
    "prior_digest_confirmation_zip_sha256":"5785c927122bd499b02a399127b234c8eb8aaa08a4e05167ebf228c3becab7e0",
    "prior_digest_confirmation_readback_commit":"1c76e3ca0590523ac8e3dc602faf99d95e7de34c",
    "prior_digest_confirmation_block_sha256":"1b9595c80d70ed4f73a9481d3aefe2ae4548eeab26a880a73b87b7549be14777",
    "prior_digest_confirmation_state":"technical_failed",
    "required_separate_native_short_probe_run_id":52525654491,
    "prior_integrated_confirmation_run_id":52527015226,
    "prior_integrated_confirmation_safe_artifact_id":18149525417,
    "prior_integrated_confirmation_status_sha256":"0a6e530cd49a750ca9abad4ba8c63a3bb2bb3b77ab6b863a34bf114f018ff0f2",
    "prior_integrated_confirmation_zip_sha256":"90e2c745da1b63fce5a848a1aa9098a75402ae4d4e21055a87b60772efb69e63",
    "prior_integrated_confirmation_readback_commit":"ec2cb92526f773629f43982cc16ecdd5e3baff32",
    "prior_integrated_confirmation_block_sha256":"db2393edd26b3548dda383fa369fae88289f6f67bf02f0b8eb7e9c72d91b22ca",
    "prior_integrated_confirmation_state":"technical_failed",
    "required_native_formal_group_abba_run_id":52533111487,
    "required_native_formal_group_abba_artifact_id":18148324590,
    "required_native_formal_group_abba_zip_sha256":"c8ddd8f3686a1e80c5d9b56e546f9deba10359b567fdec464be5bfeaac6efae0",
    "required_native_formal_group_abba_readback_commit":"715f1fe004fafc49f0015b47228e34d3cdec98c7",
    "required_native_checkpoint_probe_run_id":52534812525,
    "required_native_checkpoint_probe_artifact_id":18148754539,
    "required_native_checkpoint_probe_zip_sha256":"74c65409b4de8d3fab6368af731dfb699e4f18da69543d3c09d98f044e551440",
    "required_native_checkpoint_probe_status_sha256":"6911650f471787db56c9345d94a639b971185adb6dc0bdac9d30d4f8615a48d5",
    "required_native_checkpoint_probe_readback_commit":"cfb94d7cc8f87fb88b701c0f9a13b4bc0e2043d7",
    "prior_group_checkpoint_confirmation_run_id":52536323144,
    "prior_group_checkpoint_confirmation_safe_artifact_id":18150453245,
    "prior_group_checkpoint_confirmation_status_sha256":"da574275deaee8f031fdf51b62cc2d24ca7b28991a7b3595fda25c317d3c3470",
    "prior_group_checkpoint_confirmation_zip_sha256":"27d0f442d308ab16e592fe98ba6313055f94d7bb143ecb5df01acda367e4f203",
    "prior_group_checkpoint_confirmation_readback_commit":"ceb66f2feb963044a852941f0bf8066d5505165c",
    "prior_group_checkpoint_confirmation_block_sha256":"764b1728bbdd18f8d68517ef07bba0f177a1289d1c95a7077dc5de4b01f71cd1",
    "prior_group_checkpoint_confirmation_state":"technical_failed",
    "required_production_first_window_regression_readback_commit":"dd5b6b2906d99b0f0d08437df703e21a1000db4f",
    "required_production_first_window_regression_result_sha256":"f976773541789502a257bede39b27cbca70032aab3e7f2ecd617c3fd75192218",




}
ORIGIN_FILES={"original-design.json","original-block.json","original-A-safe-status.json","original-wave-status.json"}
PRECOMMIT_VERSION = "marketworld-endogenous-local-external-precommit-v1"
INVENTORY_VERSION = "marketworld-endogenous-local-external-inventory-v1"
CALLBACK_VERSION = "marketworld-endogenous-local-callback-binding-v1"
PROTECTED_HELPER_SHA = "431e39d41f08e7fa0ff7cfa3f3746abd7d48a2dc830a836d9600741e3f5b3f06"
LIFECYCLE_HELPER_SHA = "30d1b703cb388b6766f1f2516db0370c027d8544403c4a7c9fdae9b3096f466f"
TEMPLATE_SHA = "2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"
TEMPLATE_SCRIPT_SHA = "db615a56669c5370773badfba930055e0ebf0731caca7ccbfd1956c13ea27eb0"
RUNTIME_LOCK_SHA = "e71afbb5bab082075688fc431eed842754dd49a8b94c2ce3146357d0fa2ad0af"
EXCLUDED_SEEDS = (0, 314159265, 738126777, 1248887837, 1514957202, 1658093171)
SEED_DOMAIN = b"marketworld-endogenous-local-public-block-v1\0seed\0"
NONCE_DOMAIN = b"marketworld-endogenous-local-public-block-v1\0nonce\0"
CONTROL_KEY_DOMAIN = b"marketworld-endogenous-participant-v1\0random-control-key\0"
CONTROL_COMMIT_DOMAIN = b"marketworld-random-control-v1\0seed-commitment\0"
FRESH_SEED_DOMAIN = b"marketworld-endogenous-local-public-block-v2\0seed\0"
FRESH_NONCE_DOMAIN = b"marketworld-endogenous-local-public-block-v2\0nonce\0"
FRESH_CONTROL_KEY_DOMAIN = b"marketworld-endogenous-participant-v2\0random-control-key\0"
FRESH_EXCLUDED_SEEDS = tuple(sorted((*EXCLUDED_SEEDS, ORIGINAL_MATERIAL["seed"])))
GIB = 1 << 30
HOST_TIMEOUT = 1500
VERIFIER_TIMEOUT = 1500
ENV_KEYS = ("MW_PRODUCT_URL", "MW_PRODUCT_ENTRANT_TOKEN", "MW_PRODUCT_EXPECTED_TRANSPORT_COMMITMENT",
            "MW_PRODUCT_EXPECTED_ADMISSION_COMMITMENT", "MW_PRODUCT_EXPECTED_CONTRACT_CORE_SHA256")
ENV_ALLOW = {"SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "PATHEXT", "TEMP", "TMP", "USERPROFILE",
             "LOCALAPPDATA", "APPDATA", "HOMEDRIVE", "HOMEPATH", "PROCESSOR_ARCHITECTURE"}
VERIFIER_BOOTSTRAP = (
    "import runpy,sys;d=sys.argv.pop(1);p=sys.argv.pop(1);"
    "sys.path.insert(0,d);sys.argv[0]=p;runpy.run_path(p,run_name='__main__')"
)
FILES = {
    "private-core.json", "stimulus.json", "fee-manifest.json", "fee-edition.json",
    "transport-identity.json", "public-contract-core.json", "admission-envelope.json",
    "local-public-contract-core.json", "local-admission-envelope.json", "source-lock.json", "random-control-key.bin",
}
BOOTSTRAP_NAMES = {"native_freeze.ps1","native_session.ps1","native_freeze_workflow_inert.yml.txt","native_session_workflow_inert.yml.txt"}
CODE_NAMES = {
    "local_launch.py", "participant_client.py", "prior_preview_session.py.txt",
    "prior_native_driver.py", "verify_local_selector_parity_v1.py", "endogenous_local_participant_sdk_v1.py",
    "base_bound_admission_sdk.py.txt", *(f"policy-{p}.py" for p in LABELS),
} | BOOTSTRAP_NAMES
DIAGNOSTIC_FILES=(FILES-{"random-control-key.bin"})|ORIGIN_FILES
DIAGNOSTIC_BOOTSTRAP_NAMES={"native_diagnostic_freeze.ps1","native_diagnostic_session.ps1",
                            "native_diagnostic_freeze_workflow_inert.yml.txt","native_diagnostic_session_workflow_inert.yml.txt"}
DIAGNOSTIC_CODE_NAMES=(CODE_NAMES-BOOTSTRAP_NAMES-{"policy-HOLD.py","policy-B.py","policy-RANDOM.py"})|DIAGNOSTIC_BOOTSTRAP_NAMES


def require(ok: object, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def canonical(v: object) -> bytes:
    return json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def hx(v: object, n: int = 64) -> bool:
    return type(v) is str and len(v) == n and all(ch in "0123456789abcdef" for ch in v)


def _safe_path(path: Path) -> None:
    for p in (path, *path.parents):
        require(not p.is_symlink() and not p.is_junction(), "unexpected path reparse point")


def file_sha(path: Path) -> str:
    _safe_path(path)
    require(path.is_file(), "expected regular file")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def check(path: Path, expected: str) -> bytes:
    require(hx(expected) and file_sha(path) == expected, "exact external file differs")
    return path.read_bytes()


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for k, v in pairs:
        require(k not in result, "duplicate canonical key")
        result[k] = v
    return result


def _nonfinite(_: str) -> Any:
    raise ValueError("nonfinite canonical number")


def parse(raw: bytes, *, lf: bool = False) -> dict[str, Any]:
    require(0 < len(raw) <= 16 << 20, "record byte bound")
    v = json.loads(raw, object_pairs_hook=_unique, parse_constant=_nonfinite)
    require(type(v) is dict and canonical(v) + (b"\n" if lf else b"") == raw, "record bytes noncanonical")
    return v


def read(path: Path, expected: str, *, lf: bool = False) -> dict[str, Any]:
    return parse(check(path, expected), lf=lf)


def write(path: Path, raw: bytes) -> None:
    _safe_path(path)
    with path.open("xb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())


def record(path: Path, v: object) -> None:
    write(path, canonical(v))


def replace_status(path: Path, value: object) -> None:
    """Atomic safe lifecycle updates, including pending -> final or RED."""
    _safe_path(path)
    temp=path.with_name(path.name+".tmp")
    write(temp,canonical(value))
    os.replace(temp,path)


def inventory(root: Path) -> dict[str, dict[str, Any]]:
    _safe_path(root)
    require(root.is_dir(), "retained root absent")
    out = {}
    for parent, ds, fs in os.walk(root, followlinks=False):
        for name in ds:
            _safe_path(Path(parent)/name)
        for name in fs:
            p = Path(parent)/name
            rel = p.relative_to(root).as_posix()
            require(rel not in out and p.is_file(), "duplicate or nonregular retained file")
            out[rel] = {"bytes": p.stat().st_size, "sha256": file_sha(p)}
    return dict(sorted(out.items()))


def hash_map(root: Path) -> dict[str, str]:
    return {n:v["sha256"] for n,v in inventory(root).items()}


def rules() -> dict[str, Any]:
    return {
        "profile": PROFILE, "participant_profile": LOCAL_PROFILE, "typed_physical_H_only": True,
        "labels": list(LABELS), "one_matched_block": True, "separate_single_entrant_sessions": True,
        "fixed_native_waves":[["HOLD","A"],["B","RANDOM"]],"max_parallel_independent_jobs":2,
        "later_wave_requires_first_wave_technical_success":True,"scientific_return_or_no_fill_does_not_stop":True,
        "no_simultaneous_rank": True, "no_reroll": True, "public_seed": True,
        "seed_rule": {"seed_domain_hex": SEED_DOMAIN.hex(), "nonce_domain_hex": NONCE_DOMAIN.hex(),
                      "input": "raw-design-sha256 || uint32be-counter",
                      "seed": "first-uint32be-masked-to-31-bits", "reject": list(EXCLUDED_SEEDS)},
        "random_control_key_rule": {
            "domain_hex":CONTROL_KEY_DOMAIN.hex(),
            "input":"raw immutable preseed design SHA256, no market seed or outcome",
            "key":"32 raw SHA256 digest bytes", "commitment_domain_hex":CONTROL_COMMIT_DOMAIN.hex(),
            "public_deterministic":True, "no_redraw":True,
        },
        "history_sessions":120, "market_windows":720, "decisions":180, "paid_cuts":181,
        "terminal_tick":841, "actual_http":True, "actual_terminal_ack":True,
        "owner_only_loopback":True, "same_owner_not_hostile_sandbox":True,
        "ranking_eligible":False, "score_eligible":False, "real_hour":False,
    }


def fresh_rules()->dict[str,Any]:
    return {**rules(), "fresh_public_block":True, "old_cohort_replacement":False,
        "formal_blind_ranking":False, "host_internal_budget_seconds":1200,
        "fresh_entropy_rule":{"bytes":32,"source":"one OS cryptographic draw",
            "timing":"after verified A technical confirmation and exact published preseed design",
            "retention":"publish exact draw and SHA256 in separate no-exchange approval",
            "no_redraw":True},
        "seed_rule":{"seed_domain_hex":FRESH_SEED_DOMAIN.hex(),"nonce_domain_hex":FRESH_NONCE_DOMAIN.hex(),
            "input":"raw-design-sha256 || 32 raw public entropy bytes || uint32be-counter",
            "seed":"first-uint32be-masked-to-31-bits","reject":list(FRESH_EXCLUDED_SEEDS)},
        "random_control_key_rule":{"domain_hex":FRESH_CONTROL_KEY_DOMAIN.hex(),
            "input":"raw immutable preseed design SHA256 || 32 raw public entropy bytes, no market outcome",
            "key":"32 raw SHA256 digest bytes","commitment_domain_hex":CONTROL_COMMIT_DOMAIN.hex(),
            "public_deterministic":True,"no_redraw":True}}

def is_fresh(d:dict[str,Any])->bool:
    return d["version"]==FRESH_DESIGN_VERSION

def diagnostic_rules()->dict[str,Any]:
    return {"profile":PROFILE,"participant_profile":LOCAL_PROFILE,"typed_physical_H_only":True,
            "labels":["A"],"one_A_only_technical_reproduction":True,"same_already_known_public_material":True,
            "no_new_seed_or_random_key":True,"no_new_independent_sample":True,"no_original_cohort_replacement":True,
            "original_A_RED_retained":True,"original_B_RANDOM_unattempted":True,"no_reroll":True,
            "host_internal_budget_seconds":1200,"history_sessions":120,"market_windows":720,"decisions":180,
            "paid_cuts":181,"terminal_tick":841,"actual_http":True,"actual_terminal_ack":True,
            "owner_only_loopback":True,"same_owner_not_hostile_sandbox":True,
            "ranking_eligible":False,"score_eligible":False,"real_hour":False}


def is_diagnostic(d:dict[str,Any])->bool:
    return d["version"]==DIAGNOSTIC_DESIGN_VERSION


def admitted_labels(d:dict[str,Any])->tuple[str,...]:
    return ("A",) if is_diagnostic(d) else LABELS


def diagnostic_design_bytes(**kwargs:Any)->bytes:
    """New explicit technical design; no derivation/key and no original re-activation."""
    names={"source_commit","source_tree","profile_policy_sha256","launcher_sha256","participant_client_sha256",
           "sdk_sha256","base_sdk_sha256","verifier_sha256","selector_verifier_sha256","bootstrap_sha256"}
    require(set(kwargs) in (names,names|{"local_operational_policy_sha256"}),
            "diagnostic design exact source identity fields")
    raw=canonical({"version":DIAGNOSTIC_DESIGN_VERSION,**kwargs,
        "protected_helper_sha256":PROTECTED_HELPER_SHA,"lifecycle_helper_sha256":LIFECYCLE_HELPER_SHA,
        "template_sha256":TEMPLATE_SHA,"script_sha256":TEMPLATE_SCRIPT_SHA,
        "policies":[ORIGINAL_A_POLICY],"rules":diagnostic_rules(),"known_material":ORIGINAL_MATERIAL,
        "original":ORIGINAL_REPRODUCTION})
    validate_design(raw,sha(raw));return raw


def _validate_original_files(files:dict[str,bytes])->None:
    """Raw immutable safe evidence only; never re-open the old exchange or strategy."""
    require(set(files)==ORIGIN_FILES and sha(files["original-design.json"])==ORIGINAL_REPRODUCTION["original_design_sha256"]
            and sha(files["original-block.json"])==ORIGINAL_REPRODUCTION["original_block_sha256"]
            and sha(files["original-A-safe-status.json"])==ORIGINAL_REPRODUCTION["original_A_safe_status_sha256"]
            and sha(files["original-wave-status.json"])==ORIGINAL_REPRODUCTION["original_wave_status_sha256"],
            "original public design/block/A safe RED bytes differ")
    old=validate_design(files["original-design.json"],ORIGINAL_REPRODUCTION["original_design_sha256"])
    block=parse(files["original-block.json"]);status=parse(files["original-A-safe-status.json"])
    # PowerShell emitted original safe wave JSON as UTF-8 with LF/BOM permitted;
    # raw SHA was already verified, never canonicalize/replace the original.
    wave=json.loads(files["original-wave-status.json"].decode("utf-8-sig"))
    require(wave=={"version":"endogenous-local-participant-native-wave-status-v1",
            "first_wave_result":"failure","second_wave_result":"skipped","first_wave_labels":["HOLD","A"],
            "second_wave_labels":["B","RANDOM"],"later_sessions_blocked_pending_technical_review":True,
            "no_reroll":True,"ranking_eligible":False,"score_eligible":False},"original second wave was not unattempted")
    require(not is_diagnostic(old) and old["policies"][1]==ORIGINAL_A_POLICY
            and block["version"]==BLOCK_VERSION and block["design_sha256"]==ORIGINAL_REPRODUCTION["original_design_sha256"]
            and block["material"]==ORIGINAL_MATERIAL and block["slots"][1]=={**ORIGINAL_A_POLICY,
                "precommit_sha256":ORIGINAL_REPRODUCTION["original_A_precommit_sha256"]}
            and block["launch_authorized"] is False and block["no_exchange_no_DB"] is True
            and status["version"]=="marketworld-endogenous-local-native-slot-status-v1"
            and status["label"]=="A" and status["block_sha256"]==ORIGINAL_REPRODUCTION["original_block_sha256"]
            and status["precommit_sha256"]==ORIGINAL_REPRODUCTION["original_A_precommit_sha256"]
            and status["policy_sha256"]==ORIGINAL_A_POLICY["policy_sha256"]
            and status["status"]=="host-failed-retained-no-retry" and status["actual_host_process"]["actual_process_exit_code"]==1
            and status["actual_participant_exit_code"]==1 and status["actual_verifier_process"] is None
            and status["actual_selector_verifier_process"] is None
            and status["no_reroll"] is True and status["ranking_eligible"] is False and status["score_eligible"] is False,
            "original A technical RED identity differs")


def design_bytes(*, source_commit: str, source_tree: str, profile_policy_sha256: str,
                 launcher_sha256: str, participant_client_sha256: str, sdk_sha256: str,
                 base_sdk_sha256: str, verifier_sha256: str, selector_verifier_sha256: str, bootstrap_sha256: str,
                 policies: list[dict[str, str]], local_operational_policy_sha256: str|None=None) -> bytes:
    raw = canonical({
        "version":DESIGN_VERSION,"source_commit":source_commit,"source_tree":source_tree,
        "profile_policy_sha256":profile_policy_sha256,
        "launcher_sha256":launcher_sha256,"participant_client_sha256":participant_client_sha256,
        "sdk_sha256":sdk_sha256,"base_sdk_sha256":base_sdk_sha256,"verifier_sha256":verifier_sha256,"selector_verifier_sha256":selector_verifier_sha256,
        "bootstrap_sha256":bootstrap_sha256,
        "protected_helper_sha256":PROTECTED_HELPER_SHA,"lifecycle_helper_sha256":LIFECYCLE_HELPER_SHA,
        "template_sha256":TEMPLATE_SHA,"script_sha256":TEMPLATE_SCRIPT_SHA,
        "policies":policies,"rules":rules(),
        **({"local_operational_policy_sha256":local_operational_policy_sha256}
           if local_operational_policy_sha256 is not None else {}),
    })
    validate_design(raw, sha(raw))
    return raw


def fresh_design_bytes(*, a_confirmation:dict[str,Any], **kwargs:Any)->bytes:
    """Preserve four policy identities; freeze before drawing public entropy."""
    raw=design_bytes(**kwargs)
    d=parse(raw)
    d.update(version=FRESH_DESIGN_VERSION,rules=fresh_rules(),a_confirmation=a_confirmation,
             prior_red_lineage=ORIGINAL_REPRODUCTION)
    raw=canonical(d)
    validate_design(raw,sha(raw))
    return raw

def validate_design(raw: bytes, digest: str) -> dict[str, Any]:
    require(hx(digest) and sha(raw)==digest, "external preseed design digest differs")
    d=parse(raw)
    fields={"version","source_commit","source_tree","profile_policy_sha256","launcher_sha256",
            "participant_client_sha256","sdk_sha256","base_sdk_sha256","verifier_sha256","selector_verifier_sha256",
            "protected_helper_sha256","lifecycle_helper_sha256","template_sha256","script_sha256",
            "bootstrap_sha256","policies","rules"}
    diagnostic=d.get("version")==DIAGNOSTIC_DESIGN_VERSION
    if "local_operational_policy_sha256" in d:
        require(d["local_operational_policy_sha256"]==LOCAL_FORMAL_GROUP_POLICY_SHA256,
                "unsupported exact local operational policy")
        fields.add("local_operational_policy_sha256")
    fresh=d.get("version")==FRESH_DESIGN_VERSION
    require(set(d)==(fields|{"known_material","original"} if diagnostic else fields|{"a_confirmation","prior_red_lineage"} if fresh else fields)
            and d["version"] in (DESIGN_VERSION,DIAGNOSTIC_DESIGN_VERSION,FRESH_DESIGN_VERSION)
            and d["rules"]==(diagnostic_rules() if diagnostic else fresh_rules() if fresh else rules())
            and hx(d["source_commit"],40) and hx(d["source_tree"],40)
            and all(hx(d[k]) for k in ("profile_policy_sha256","launcher_sha256","participant_client_sha256",
                                       "sdk_sha256","base_sdk_sha256","verifier_sha256","selector_verifier_sha256","bootstrap_sha256"))
            and (d["protected_helper_sha256"],d["lifecycle_helper_sha256"],d["template_sha256"],d["script_sha256"])
            ==(PROTECTED_HELPER_SHA,LIFECYCLE_HELPER_SHA,TEMPLATE_SHA,TEMPLATE_SCRIPT_SHA),
            "unsupported exact local participant design")
    if diagnostic:
        require((d["source_commit"],d["source_tree"])==(DIAGNOSTIC_HOST_COMMIT,DIAGNOSTIC_HOST_TREE)
                and d["profile_policy_sha256"]=="a82d565696e19124ce9ddd2eba797e5d8f6f515b8d5dc89940ad34b0eb74450d"
                and d.get("local_operational_policy_sha256")==LOCAL_FORMAL_GROUP_POLICY_SHA256
                and d["policies"]==[ORIGINAL_A_POLICY] and d["known_material"]==ORIGINAL_MATERIAL
                and d["original"]==ORIGINAL_REPRODUCTION,
                "diagnostic reproduction must retain exact known A-only original RED material")
    else:
        require(type(d["policies"]) is list and len(d["policies"])==4
                and [x.get("label") for x in d["policies"]]==list(LABELS)
                and all(type(x) is dict and set(x)=={"label","policy_commit","policy_sha256"}
                        and hx(x["policy_commit"],40) and hx(x["policy_sha256"]) for x in d["policies"])
                and len({x["policy_sha256"] for x in d["policies"]})==4,"four frozen distinct policy identities required")
    if fresh:
        gate=d["a_confirmation"]
        require(FRESH_A_GREEN is not None and gate==FRESH_A_GREEN,
                "fresh design blocked until exact independent actual V5 A green is pinned")
        require((d["source_commit"],d["source_tree"],d["sdk_sha256"])==(DIAGNOSTIC_HOST_COMMIT,DIAGNOSTIC_HOST_TREE,FRESH_SDK_SHA256)
                and d.get("local_operational_policy_sha256")==LOCAL_FORMAL_GROUP_POLICY_SHA256
                and d["prior_red_lineage"]==ORIGINAL_REPRODUCTION
                and d["verifier_sha256"]==FRESH_PRIMARY_BUNDLE_SHA256
                and d["selector_verifier_sha256"]=="40dfbd75577737485e908927992a467eadee6b1b2ca14378decf7d5d3d674296"
                and d["policies"]==FRESH_FIXED_POLICIES
                and d["profile_policy_sha256"]=="a82d565696e19124ce9ddd2eba797e5d8f6f515b8d5dc89940ad34b0eb74450d"
                and type(gate) is dict and set(gate)=={"run_id","run_head","design_sha256","block_sha256","readback_commit","safe_status_sha256","primary_sha256","selector_sha256"}
                and gate["run_id"]==FRESH_A_REQUIRED_RUN_ID and gate["run_head"]==FRESH_A_REQUIRED_RUN_HEAD
                and gate["design_sha256"]==FRESH_A_REQUIRED_DESIGN_SHA256 and gate["block_sha256"]==FRESH_A_REQUIRED_BLOCK_SHA256
                and hx(gate["readback_commit"],40)
                and all(hx(gate[k]) for k in ("safe_status_sha256","primary_sha256","selector_sha256")),
                "fresh cohort must commit corrected source, unchanged policies and actual A readback identities")
    return d


def derive_material(raw: bytes, digest: str, entropy_hex:str|None=None) -> dict[str, Any]:
    """One public block; exact design must be published before a fresh draw."""
    d=validate_design(raw,digest)
    require(not is_diagnostic(d),"diagnostic reproduction forbids new seed derivation")
    fresh=is_fresh(d)
    require(hx(entropy_hex) if fresh else entropy_hex is None,"fresh design requires its exact public entropy draw")
    entropy=bytes.fromhex(entropy_hex) if entropy_hex is not None else b""
    seed_domain=FRESH_SEED_DOMAIN if fresh else SEED_DOMAIN
    nonce_domain=FRESH_NONCE_DOMAIN if fresh else NONCE_DOMAIN
    excluded=FRESH_EXCLUDED_SEEDS if fresh else EXCLUDED_SEEDS
    for counter in range(2**32):
        suffix=bytes.fromhex(digest)+entropy+counter.to_bytes(4,"big")
        seed=int.from_bytes(hashlib.sha256(seed_domain+suffix).digest()[:4],"big")&0x7fffffff
        if seed not in excluded:
            return {"seed":seed,"nonce":sha(nonce_domain+suffix),"counter":counter}
    raise ValueError("public seed counter exhausted")


def expected_control_key(design_digest: str,entropy_hex:str|None=None) -> tuple[bytes,str]:
    require(hx(design_digest) and (entropy_hex is None or hx(entropy_hex)),"exact immutable public block design digest/entropy required")
    entropy=bytes.fromhex(entropy_hex) if entropy_hex is not None else b""
    domain=FRESH_CONTROL_KEY_DOMAIN if entropy_hex is not None else CONTROL_KEY_DOMAIN
    key=hashlib.sha256(domain+bytes.fromhex(design_digest)+entropy).digest()
    return key,sha(CONTROL_COMMIT_DOMAIN+key)


def native() -> None:
    require(sys.platform=="win32" and platform.machine().lower() in ("amd64","x86_64")
            and sys.version_info[:3]==(3,12,10) and sys.flags.isolated and sys.dont_write_bytecode,
            "exact isolated native Windows CPython required")


def hosted_once() -> None:
    require(os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("GITHUB_RUN_ATTEMPT")=="1",
            "actual hosted research workflow attempt1 only; not user PC or rerun")


def _check_code(bundle: Path, d: dict[str,Any], a: dict[str,Any]) -> None:
    cm=hash_map(bundle/"external-runner")
    vm=hash_map(bundle/"external-verifier")
    bootstrap=DIAGNOSTIC_BOOTSTRAP_NAMES if is_diagnostic(d) else BOOTSTRAP_NAMES
    require(set(cm)==(DIAGNOSTIC_CODE_NAMES if is_diagnostic(d) else CODE_NAMES)
            and cm==a["runner_files_sha256"] and vm==a["verifier_files_sha256"],
            "actual external code set differs")
    expected={"local_launch.py":d["launcher_sha256"],"participant_client.py":d["participant_client_sha256"],
              "prior_preview_session.py.txt":PROTECTED_HELPER_SHA,"prior_native_driver.py":LIFECYCLE_HELPER_SHA,
              "verify_local_selector_parity_v1.py":d["selector_verifier_sha256"],"endogenous_local_participant_sdk_v1.py":d["sdk_sha256"],"base_bound_admission_sdk.py.txt":d["base_sdk_sha256"],
              **{f"policy-{x['label']}.py":x["policy_sha256"] for x in d["policies"]}}
    require({k:v for k,v in cm.items() if k not in bootstrap}==expected
            and sha(canonical({k:v for k,v in cm.items() if k in bootstrap}))==d["bootstrap_sha256"]
            and file_sha(Path(__file__))==d["launcher_sha256"]
            and sha(canonical(vm))==d["verifier_sha256"] and a["verifier_entrypoint"] in vm
            and all(n.endswith(".py") and "/" not in n for n in vm),"external exact code hash differs")


def _source(bundle: Path,d: dict[str,Any]):
    from marketworld.scenarios.runtime_source_lock_v1 import ExpectedRuntimeArtifactsV1,RuntimeArtifactsV1
    raw=check(bundle/"expected-artifacts.json",file_sha(bundle/"expected-artifacts.json"))
    expected=ExpectedRuntimeArtifactsV1(**parse(raw))
    require((expected.source_commit,expected.source_tree,expected.runtime_hash_lock_sha256)
            ==(d["source_commit"],d["source_tree"],RUNTIME_LOCK_SHA),"actual runtime source identity differs")
    wheels=list((bundle/"host").glob("*.whl"))
    require(len(wheels)==1 and len(list((bundle/"wheelhouse").iterdir()))==20,"native wheel set differs")
    artifacts=RuntimeArtifactsV1(bundle/"source.zip",wheels[0],bundle/"wheelhouse",bundle/"runtime-win-cp312-hashes.txt")
    return expected,artifacts


def _validate_freeze_approval(owner:dict[str,Any],d:dict[str,Any],design_sha:str)->None:
    diagnostic=is_diagnostic(d)
    fields={"version","scope","design_commit","design_sha256","source_commit","source_tree","approved_material",
            "runner_files_sha256","verifier_files_sha256","verifier_entrypoint","no_exchange_no_DB","no_launch"}
    extra={"original_A_safe_status_sha256","no_new_seed_or_key","no_original_cohort_replacement","technical_reproduction_only"} if diagnostic else {"approved_control_key_hex","approved_control_key_commitment"}
    if is_fresh(d):extra|={"public_entropy_hex","public_entropy_sha256"}
    require(set(owner)==fields|extra
            and owner["version"]==(DIAGNOSTIC_APPROVAL_VERSION if diagnostic else APPROVAL_VERSION)
            and owner["scope"]==(DIAGNOSTIC_SCOPE if diagnostic else "one-fresh-public-H-block-four-fixed-policies")
            and hx(owner["design_commit"],40) and owner["design_sha256"]==design_sha
            and (owner["source_commit"],owner["source_tree"])==(d["source_commit"],d["source_tree"])
            and owner["no_exchange_no_DB"] is True and owner["no_launch"] is True,
            "separate no-exchange freeze approval differs")
    if is_fresh(d):
        require(hx(owner["public_entropy_hex"]) and sha(bytes.fromhex(owner["public_entropy_hex"]))==owner["public_entropy_sha256"],
                "exact published one-draw entropy identity differs")
    if diagnostic:
        require(owner["approved_material"]==ORIGINAL_MATERIAL and owner["original_A_safe_status_sha256"]==ORIGINAL_REPRODUCTION["original_A_safe_status_sha256"]
                and all(owner[k] is True for k in ("no_new_seed_or_key","no_original_cohort_replacement","technical_reproduction_only")),
                "separate same-known-material technical-only approval required")


def _freeze_material(design_raw:bytes,design_sha:str,d:dict[str,Any],owner:dict[str,Any],
                     origin:dict[str,bytes]|None)->tuple[dict[str,Any],bytes|None,str|None]:
    if is_diagnostic(d):
        require(origin is not None,"original safe RED proof required")
        _validate_original_files(origin)
        require(owner["approved_material"]==ORIGINAL_MATERIAL,"same known material differs")
        return dict(ORIGINAL_MATERIAL),None,None
    require(origin is None,"original proof not accepted in ordinary four-policy freeze")
    entropy_hex=owner["public_entropy_hex"] if is_fresh(d) else None
    material=derive_material(design_raw,design_sha,entropy_hex)
    require(material==owner["approved_material"],"material differs from published approval")
    key,key_commitment=expected_control_key(design_sha,entropy_hex)
    require(owner["approved_control_key_hex"]==key.hex() and owner["approved_control_key_commitment"]==key_commitment,
            "externally approved dedicated public random control key differs")
    return material,key,key_commitment


def _local_operational_identity(d:dict[str,Any],local_core:bytes,local_admission:bytes)->dict[str,str]:
    """Bind only an explicit preseed policy; old absent-field contracts stay exact."""
    co,ad=parse(local_core),parse(local_admission)
    if "local_operational_policy_sha256" not in d:
        require("local_operational_policy" not in co and "local_operational_policy_sha256" not in ad,
                "uncommitted local operational policy")
        return {}
    wanted=d["local_operational_policy_sha256"]
    require(wanted==LOCAL_FORMAL_GROUP_POLICY_SHA256
            and "local_operational_policy" in co and sha(canonical(co["local_operational_policy"]))==wanted
            and ad.get("local_operational_policy_sha256")==wanted,
            "actual frozen local operational policy differs")
    return {"local_operational_policy_sha256":wanted}


def freeze(a: argparse.Namespace) -> None:
    native();hosted_once()
    from marketworld.scenarios.bound_policy_core import (PolicyPlanCore,build_private_core_bytes,fixed_world_config,
        regenerate_precommit_fee_bytes,prepare_policy_genesis,fixed_policy_record)
    from marketworld.scenarios.exam_stimulus import ExamStimulusPlan
    from marketworld.scenarios.network_world import generate_nominal_physical_world
    from marketworld.scenarios.bound_admission_bridge import derive_bound_admission_records,prepare_bound_admission
    from marketworld.scenarios.endogenous_local_participant import (FrozenEndogenousLocalAdmission,
        derive_endogenous_local_records,prepare_endogenous_local_admission)
    from marketworld.scenarios.runtime_source_lock_v1 import build_runtime_source_lock_v1,verify_runtime_source_lock_v1
    design_raw=check(a.design,a.design_sha256);d=validate_design(design_raw,a.design_sha256)
    owner=read(a.approval,a.approval_sha256)
    diagnostic=is_diagnostic(d)
    if diagnostic or is_fresh(d):
        from marketworld.scenarios.bound_operator_runtime import HOST_WALL_BUDGET_SECONDS
        require(HOST_WALL_BUDGET_SECONDS==1200,"unchanged reviewed host internal budget required")
    _validate_freeze_approval(owner,d,a.design_sha256)
    origin=None
    if diagnostic:
        require(all(getattr(a,k) is not None for k in ("origin_design","origin_block","origin_A_status","origin_wave_status")),"exact original proof paths required")
        origin={"original-design.json":check(a.origin_design,ORIGINAL_REPRODUCTION["original_design_sha256"]),
                "original-block.json":check(a.origin_block,ORIGINAL_REPRODUCTION["original_block_sha256"]),
                "original-A-safe-status.json":check(a.origin_A_status,ORIGINAL_REPRODUCTION["original_A_safe_status_sha256"]),
                "original-wave-status.json":check(a.origin_wave_status,ORIGINAL_REPRODUCTION["original_wave_status_sha256"])}
        _validate_original_files(origin)
    else:require(all(getattr(a,k) is None for k in ("origin_design","origin_block","origin_A_status","origin_wave_status")),"unexpected original proof input")
    _check_code(a.bundle,d,owner)
    expected,artifacts=_source(a.bundle,d)
    lock=build_runtime_source_lock_v1(artifacts,expected,tooling_metadata_only=())
    verified=verify_runtime_source_lock_v1(lock,sha(lock),artifacts=artifacts,expected_artifacts=expected)
    require(verified.runtime_wheels_checked==20 and sha(canonical(fixed_policy_record(profile=PROFILE)))==d["profile_policy_sha256"],
            "actual native source/profile differs")
    template=check(a.template,TEMPLATE_SHA);prior=ExamStimulusPlan.from_bytes(template,TEMPLATE_SHA)
    require(prior.script_sha256==TEMPLATE_SCRIPT_SHA and prior.physical_command is not None
            and prior.fact_grant is not None,"exact typed H template required")
    # The diagnostic uses only the exact admitted old material, never calls the new seed/key derivation.
    material,key,key_commitment=_freeze_material(design_raw,a.design_sha256,d,owner,origin)
    plan=replace(prior,seed=material["seed"],seed_nonce=material["nonce"])
    require(plan.script_sha256==TEMPLATE_SCRIPT_SHA,"fresh typed script differs")
    stimulus=plan.canonical_bytes();cfg=fixed_world_config(material["seed"])
    baseline=generate_nominal_physical_world(cfg)
    shocked=generate_nominal_physical_world(cfg,physical_shock=plan.physical_command)
    require(baseline.history==shocked.history and baseline.trading[:192]==shocked.trading[:192]
            and baseline.truth[:128]==shocked.truth[:128],"typed nominal matched pre-effect differs")
    if diagnostic:
        assert origin is not None
        old_block=parse(origin["original-block.json"])
        require(baseline.ledger_sha256==old_block["nominal_baseline_ledger_sha256"]
                and shocked.ledger_sha256==old_block["nominal_shocked_ledger_sha256"]
                and sha(stimulus)==old_block["common_file_sha256"]["stimulus.json"],
                "same known nominal/economic material unexpectedly differs")
    core_raw=build_private_core_bytes(cfg,plan,nominal_baseline_ledger_sha256=baseline.ledger_sha256,
        source_lock_sha256=sha(lock),source_artifacts=expected,profile=PROFILE)
    core=PolicyPlanCore(core_raw,sha(core_raw),sha(lock),expected)
    manifest,edition=regenerate_precommit_fee_bytes(core,stimulus)
    if diagnostic:
        require(sha(manifest)==old_block["common_file_sha256"]["fee-manifest.json"],
                "same known genesis/fee manifest unexpectedly differs")
    genesis=prepare_policy_genesis(core_bytes=core_raw,expected_core_sha256=sha(core_raw),
        expected_source_lock_sha256=sha(lock),source_lock_bytes=lock,source_artifacts=artifacts,
        expected_source_artifacts=expected,stimulus_bytes=stimulus,manifest_bytes=manifest,
        expected_manifest_sha256=sha(manifest),edition_bytes=edition,expected_edition_sha256=sha(edition))
    transport,base_core,base_admission,risk=derive_bound_admission_records(genesis)
    base=prepare_bound_admission(genesis,expected_transport_identity_bytes=transport,
        expected_transport_commitment=sha(transport),expected_public_contract_core_bytes=base_core,
        expected_public_contract_core_sha256=sha(base_core),expected_admission_envelope_bytes=base_admission,
        expected_admission_commitment=sha(base_admission),expected_risk_execution_sha256=risk)
    lc,la=derive_endogenous_local_records(base_contract_bytes=base_core,base_contract_sha256=sha(base_core),
        base_admission_bytes=base_admission,base_admission_sha256=sha(base_admission),
        base_transport_bytes=transport,base_transport_sha256=sha(transport),
        **({"formal_group_traders":128} if "local_operational_policy_sha256" in d else {}))
    operational=_local_operational_identity(d,lc,la)
    prepare_endogenous_local_admission(base,FrozenEndogenousLocalAdmission(lc,sha(lc),la,sha(la)))
    files={"private-core.json":core_raw,"stimulus.json":stimulus,"fee-manifest.json":manifest,
           "fee-edition.json":edition,"transport-identity.json":transport,"public-contract-core.json":base_core,
           "admission-envelope.json":base_admission,"local-public-contract-core.json":lc,
           "local-admission-envelope.json":la,"source-lock.json":lock}
    if diagnostic:
        assert origin is not None
        files.update(origin)
    else:
        assert key is not None
        files["random-control-key.bin"]=key
    require(set(files)==(DIAGNOSTIC_FILES if diagnostic else FILES),"exact frozen common input set")
    common={"version":PRECOMMIT_VERSION,"source_artifacts":asdict(expected),
        "core_sha256":sha(core_raw),"source_lock_sha256":sha(lock),"stimulus_sha256":sha(stimulus),
        "manifest_sha256":sha(manifest),"edition_sha256":sha(edition),"transport_commitment":sha(transport),
        "base_public_contract_core_sha256":sha(base_core),"base_admission_commitment":sha(base_admission),
        "public_contract_core_sha256":sha(lc),"admission_commitment":sha(la),"risk_execution_sha256":risk,
        "sdk_sha256":d["sdk_sha256"],"base_sdk_sha256":d["base_sdk_sha256"],"verifier_sha256":d["verifier_sha256"],
        **operational}
    root=a.bundle/"frozen-local";root.mkdir()
    for name,raw in files.items():write(root/name,raw)
    record(root/"design.json",d);record(root/"freeze-approval.json",owner)
    slots=[]
    for pol in d["policies"]:
        pre=canonical({**common,"policy_sha256":pol["policy_sha256"]})
        name=f"precommit-{pol['label']}.json";write(root/name,pre)
        slots.append({**pol,"precommit_sha256":sha(pre)})
    block={"version":DIAGNOSTIC_BLOCK_VERSION if diagnostic else BLOCK_VERSION,"design_sha256":a.design_sha256,
        "freeze_approval_sha256":a.approval_sha256,"source_artifacts":asdict(expected),
        "common_file_sha256":{k:sha(v) for k,v in sorted(files.items())},
        "source_lock_sha256":sha(lock),"risk_execution_sha256":risk,
        "material":material,"control_key_commitment":key_commitment,
        "nominal_baseline_ledger_sha256":baseline.ledger_sha256,
        "nominal_shocked_ledger_sha256":shocked.ledger_sha256,
        "slots":slots,"no_exchange_no_DB":True,"launch_authorized":False,
        "ranking_eligible":False,"score_eligible":False}
    if diagnostic:
        block.update(original=ORIGINAL_REPRODUCTION,technical_reproduction_only=True,no_new_seed_or_key=True,
                     no_original_cohort_replacement=True,new_independent_sample=False)
    record(root/"block.json",block)
    record(root/"safe-freeze-summary.json",{"version":("marketworld-endogenous-local-A-technical-reproduction-freeze-summary-v5" if diagnostic else "marketworld-endogenous-local-block-freeze-summary-v1"),
        "block_sha256":sha(canonical(block)),"design_sha256":a.design_sha256,"slots":slots,
        "verified_runtime":asdict(verified),"no_exchange_no_DB":True,"launch_authorized":False,
        **({"original_A_safe_status_sha256":ORIGINAL_REPRODUCTION["original_A_safe_status_sha256"],"technical_reproduction_only":True,"new_independent_sample":False} if diagnostic else {})})


def _validate_activation(activation:dict[str,Any],d:dict[str,Any],block:dict[str,Any],
                         block_sha:str,bundle_zip_sha:str,bundle_manifest_sha:str)->None:
    diagnostic=is_diagnostic(d)
    fields={"version","scope","block_sha256","design_sha256","bundle_zip_sha256",
            "bundle_manifest_sha256","slots","no_reroll","separate_sessions","ranking_eligible","score_eligible"}
    extra={"original_A_safe_status_sha256","technical_reproduction_only","no_new_seed_or_key","no_original_cohort_replacement","new_independent_sample"} if diagnostic else set()
    require(set(activation)==fields|extra
            and activation["version"]==(DIAGNOSTIC_ACTIVATION_VERSION if diagnostic else ACTIVATION_VERSION)
            and activation["scope"]==(DIAGNOSTIC_SCOPE if diagnostic else "one-fixed-four-policy-block")
            and activation["block_sha256"]==block_sha and activation["design_sha256"]==block["design_sha256"]
            and activation["bundle_zip_sha256"]==bundle_zip_sha
            and activation["bundle_manifest_sha256"]==bundle_manifest_sha
            and activation["slots"]==block["slots"] and activation["no_reroll"] is True
            and activation["separate_sessions"] is True and activation["ranking_eligible"] is False
            and activation["score_eligible"] is False,"separate actual block approval differs")
    if diagnostic:
        require(activation["original_A_safe_status_sha256"]==ORIGINAL_REPRODUCTION["original_A_safe_status_sha256"]
                and all(activation[k] is True for k in ("technical_reproduction_only","no_new_seed_or_key","no_original_cohort_replacement"))
                and activation["new_independent_sample"] is False,"separate technical only A reproduction scope differs")

def _load_block(a: argparse.Namespace):
    from marketworld.scenarios.runtime_source_lock_v1 import verify_runtime_source_lock_v1
    root=a.bundle/"frozen-local";block=read(root/"block.json",a.block_sha256)
    design_raw=check(root/"design.json",block["design_sha256"]);d=validate_design(design_raw,block["design_sha256"])
    diagnostic=is_diagnostic(d);labels=admitted_labels(d)
    if diagnostic or is_fresh(d):
        from marketworld.scenarios.bound_operator_runtime import HOST_WALL_BUDGET_SECONDS
        require(HOST_WALL_BUDGET_SECONDS==1200,"unchanged reviewed host internal budget required")
    require(block["version"]==(DIAGNOSTIC_BLOCK_VERSION if diagnostic else BLOCK_VERSION)
            and block["launch_authorized"] is False and block["no_exchange_no_DB"] is True
            and block["ranking_eligible"] is False and block["score_eligible"] is False
            and [x["label"] for x in block["slots"]]==list(labels)
            and set(block["common_file_sha256"])==(DIAGNOSTIC_FILES if diagnostic else FILES),
            "frozen exact local session block differs")
    require(a.entrant in labels,"unapproved session label")
    owner=read(root/"freeze-approval.json",block["freeze_approval_sha256"])
    _validate_freeze_approval(owner,d,block["design_sha256"])
    _check_code(a.bundle,d,owner)
    expected,artifacts=_source(a.bundle,d)
    require(asdict(expected)==block["source_artifacts"],"frozen runtime artifacts differ")
    files={n:check(root/n,h) for n,h in block["common_file_sha256"].items()}
    verified=verify_runtime_source_lock_v1(files["source-lock.json"],block["source_lock_sha256"],
        artifacts=artifacts,expected_artifacts=expected)
    require(verified.runtime_wheels_checked==20,"runtime admission incomplete")
    origin={n:files[n] for n in ORIGIN_FILES} if diagnostic else None
    material,key,key_commitment=_freeze_material(design_raw,block["design_sha256"],d,owner,origin)
    require(block["material"]==material and block["control_key_commitment"]==key_commitment
            and (diagnostic or files["random-control-key.bin"]==key)
            and hx(block["nominal_baseline_ledger_sha256"]) and hx(block["nominal_shocked_ledger_sha256"]),
            "actual frozen public material or nominal commitments differ")
    if diagnostic:
        assert origin is not None
        old_block=parse(origin["original-block.json"])
        require(block["original"]==ORIGINAL_REPRODUCTION and block["technical_reproduction_only"] is True
                and block["no_new_seed_or_key"] is True and block["no_original_cohort_replacement"] is True
                and block["new_independent_sample"] is False
                and block["nominal_baseline_ledger_sha256"]==old_block["nominal_baseline_ledger_sha256"]
                and block["nominal_shocked_ledger_sha256"]==old_block["nominal_shocked_ledger_sha256"]
                and sha(files["stimulus.json"])==old_block["common_file_sha256"]["stimulus.json"]
                and sha(files["fee-manifest.json"])==old_block["common_file_sha256"]["fee-manifest.json"],
                "same known A-only diagnostic block differs")
    activation=read(a.activation,a.activation_sha256)
    require(file_sha(a.bundle_zip)==a.bundle_zip_sha256,"actual retained bundle ZIP differs")
    _validate_activation(activation,d,block,a.block_sha256,a.bundle_zip_sha256,a.bundle_manifest_sha256)
    manifest=read(a.bundle/"freeze-manifest.json",a.bundle_manifest_sha256)
    actual=inventory(a.bundle);actual.pop("freeze-manifest.json")
    require(manifest=={"schema":"marketworld-native-bound-retained-artifact-bundle-v1","files":actual},
            "retained frozen bundle manifest differs")
    slot=block["slots"][labels.index(a.entrant)]
    pre_path=root/f"precommit-{a.entrant}.json";pre=read(pre_path,slot["precommit_sha256"])
    h=block["common_file_sha256"]
    operational=_local_operational_identity(d,files["local-public-contract-core.json"],files["local-admission-envelope.json"])
    want={"version":PRECOMMIT_VERSION,"source_artifacts":asdict(expected),
        "core_sha256":h["private-core.json"],"source_lock_sha256":h["source-lock.json"],
        "stimulus_sha256":h["stimulus.json"],"manifest_sha256":h["fee-manifest.json"],
        "edition_sha256":h["fee-edition.json"],"transport_commitment":h["transport-identity.json"],
        "base_public_contract_core_sha256":h["public-contract-core.json"],"base_admission_commitment":h["admission-envelope.json"],
        "public_contract_core_sha256":h["local-public-contract-core.json"],"admission_commitment":h["local-admission-envelope.json"],
        "risk_execution_sha256":block["risk_execution_sha256"],"sdk_sha256":d["sdk_sha256"],
        "base_sdk_sha256":d["base_sdk_sha256"],"policy_sha256":slot["policy_sha256"],"verifier_sha256":d["verifier_sha256"],
        **operational}
    require(pre==want and {k:slot[k] for k in ("label","policy_commit","policy_sha256")}==d["policies"][labels.index(a.entrant)],
            "per-session exact frozen precommit differs")
    return block,d,owner,pre,pre_path,files,expected,artifacts


def _helper(path: Path, expected: str, name: str):
    raw=check(path,expected)
    # .txt helper is compiled as independently hash-fixed Python source.
    module=type(sys)(name);module.__file__=str(path);sys.modules[name]=module
    exec(compile(raw,str(path),"exec"),module.__dict__)
    return module


def _acl(bundle: Path):
    h=_helper(bundle/"external-runner"/"prior_preview_session.py.txt",PROTECTED_HELPER_SHA,"exact_preview_acl_helper")
    h.runtime()
    return h


def _native_lifecycle(bundle: Path):
    h=_helper(bundle/"external-runner"/"prior_native_driver.py",LIFECYCLE_HELPER_SHA,"exact_native_process_helper")
    h._native_target();require(h.LIMIT_BYTES==GIB,"native trusted process limit differs")
    return h


def _callback(message: dict[str,Any],pre: dict[str,Any],pre_sha: str) -> tuple[dict[str,str],dict[str,Any]]:
    require(set(message)=={"url","entrant_token","plan_commitment","transport_commitment",
                           "admission_commitment","public_contract_core_sha256","ranking_eligible",
                           "participant_profile","qualification_only"}
            and message["participant_profile"]==LOCAL_PROFILE and message["ranking_eligible"] is False
            and message["qualification_only"] is False and message["plan_commitment"]==pre["core_sha256"]
            and all(message[k]==pre[k] for k in ("transport_commitment","admission_commitment","public_contract_core_sha256")),
            "unexpected actual trusted loopback announcement")
    url=urlsplit(message["url"])
    require(url.scheme=="http" and url.hostname=="127.0.0.1" and url.port is not None
            and not (url.path or url.query or url.fragment or url.username or url.password),
            "nonloopback actual listener refused")
    token=message["entrant_token"];require(type(token) is str and bool(token),"actual bearer absent")
    env=dict(zip(ENV_KEYS,(message["url"],token,pre["transport_commitment"],pre["admission_commitment"],
                          pre["public_contract_core_sha256"]),strict=True))
    binding={"version":CALLBACK_VERSION,"precommit_sha256":pre_sha,"url":message["url"],
             "plan_commitment":message["plan_commitment"],"transport_commitment":message["transport_commitment"],
             "admission_commitment":message["admission_commitment"],
             "public_contract_core_sha256":message["public_contract_core_sha256"],
             "participant_profile":LOCAL_PROFILE,"qualification_only":False,"ranking_eligible":False,
             "owner_dacl_verified":True,"actual_session_file_owner_system_inherited":True,
             "bearer_present":True,"bearer_sha256":sha(token.encode())}
    return env,binding


def _clean_env() -> dict[str,str]:
    return {k:v for k,v in os.environ.items() if k.upper() in ENV_ALLOW}


def _prepare_local_operator_root(path:Path,root:Path,acl:Any,sid:str)->None:
    """Fresh child of an exact already-protected session; no private bytes yet."""
    require(path==root/"operator" and not path.exists() and not path.is_symlink(),
            "unexpected or nonfresh local operator output")
    acl.no_reparse(root);acl.no_reparse(path)
    require(acl.directory_acl_ok(acl.read_acl(root,sid),sid),
            "owner-only exact parent DACL changed")
    # Default mkdir inherits the protected parent; on Windows 3.12.10 the
    # special 0700 code path can construct a different DACL. Reset the empty
    # directory to the same exact owner/SYSTEM policy, never relax it.
    path.mkdir()
    acl.no_reparse(path)
    acl.acl_command(path,sid,acl.SET_DIRECT)
    require(acl.directory_acl_ok(acl.read_acl(path,sid),sid),
            "owner-only exact operator output DACL not verified")
    probe=path/"acl-check-not-a-credential.txt"
    try:
        with probe.open("xb") as f:f.write(b"disposable ACL check only")
        acl.no_reparse(probe)
        require(acl.inherited_file_acl_ok(acl.read_acl(probe,sid,file=True),sid),
                "owner-only inherited operator child ACL not verified")
    finally:
        if probe.exists():probe.unlink()
    require(not any(path.iterdir()),"trusted operator output is not empty")


def _host(a: argparse.Namespace) -> None:
    native()
    require(os.environ.get("MW_LOCAL_NATIVE_HOST_CHILD")=="1","actual host must be spawned by trusted native supervisor")
    block,d,owner,pre,pre_path,files,expected,artifacts=_load_block(a)
    acl=_acl(a.bundle);root=a.owner_root;acl.no_reparse(root);sid=acl.current_sid()
    require(acl.directory_acl_ok(acl.read_acl(root,sid),sid),"owner-only exact session DACL not verified")
    from marketworld.scenarios.bound_operator_runtime import FrozenOperatorInputs,run_endogenous_local_participant
    from marketworld.scenarios.endogenous_local_participant import FrozenEndogenousLocalAdmission
    h=block["common_file_sha256"]
    op=FrozenOperatorInputs(core_bytes=files["private-core.json"],core_sha256=h["private-core.json"],
        source_lock_bytes=files["source-lock.json"],source_lock_sha256=h["source-lock.json"],
        source_artifacts=artifacts,expected_source_artifacts=expected,stimulus_bytes=files["stimulus.json"],
        manifest_bytes=files["fee-manifest.json"],manifest_sha256=h["fee-manifest.json"],
        edition_bytes=files["fee-edition.json"],edition_sha256=h["fee-edition.json"],
        transport_identity_bytes=files["transport-identity.json"],transport_commitment=h["transport-identity.json"],
        public_contract_core_bytes=files["public-contract-core.json"],public_contract_core_sha256=h["public-contract-core.json"],
        admission_envelope_bytes=files["admission-envelope.json"],admission_commitment=h["admission-envelope.json"],
        risk_execution_sha256=pre["risk_execution_sha256"])
    local=FrozenEndogenousLocalAdmission(files["local-public-contract-core.json"],
        h["local-public-contract-core.json"],files["local-admission-envelope.json"],h["local-admission-envelope.json"])
    participant=root/"participant";participant.mkdir()
    handoff=root/"private-session.json";binding_path=root/"private-callback-binding.json"
    policy=a.bundle/"external-runner"/f"policy-{a.entrant}.py";client=a.bundle/"external-runner"/"participant_client.py"
    sdk=a.bundle/"external-runner"/"endogenous_local_participant_sdk_v1.py";base_sdk=a.bundle/"external-runner"/"base_bound_admission_sdk.py.txt"
    child=None;announced=False;host_complete=False;exit_code=None;error=None
    def announce(message:dict[str,Any])->None:
        nonlocal announced,child
        require(not announced,"duplicate actual broker handoff")
        values,binding=_callback(message,pre,file_sha(pre_path))
        acl.atom(handoff,{"version":"marketworld-endogenous-local-protected-session-v1","environment":values,
                          "ranking_eligible":False})
        require(acl.inherited_file_acl_ok(acl.read_acl(handoff,sid,file=True),sid),"actual handoff file ACL differs")
        record(binding_path,binding)
        require(acl.inherited_file_acl_ok(acl.read_acl(binding_path,sid,file=True),sid),"callback binding ACL differs")
        # Trusted actual child process, not entrant loaded inside operator.
        env={**_clean_env(),**values}
        argv=[sys.executable,"-I","-B",str(client),"--sdk-adapter",str(sdk),"--sdk-adapter-sha256",pre["sdk_sha256"],
              "--base-sdk",str(base_sdk),"--base-sdk-sha256",pre["base_sdk_sha256"],
              "--policy",str(policy),"--policy-sha256",pre["policy_sha256"],"--entrant",a.entrant,
              "--trace",str(participant/"private-sdk-trace.jsonl"),
              "--selector-trace",str(participant/"private-selector-trace.jsonl"),
              "--status",str(participant/"private-sdk-status.json")]
        if a.entrant=="RANDOM":
            kp=participant/"random-control-key.bin"
            write(kp,files["random-control-key.bin"])
            require(acl.inherited_file_acl_ok(acl.read_acl(kp,sid,file=True),sid),"actual control key file ACL differs")
            argv.extend(["--control-key",str(kp),"--control-key-commitment",block["control_key_commitment"]])
        with (participant/"private-stdout.log").open("xb") as stdout,(participant/"private-stderr.log").open("xb") as stderr:
            child=subprocess.Popen(argv,cwd=participant,env=env,stdin=subprocess.DEVNULL,stdout=stdout,
                                   stderr=stderr,close_fds=True)
        announced=True
    try:
        progress_path=root/"private-operator-progress.json"
        def report_progress(body:dict[str,Any])->None:
            # Session parent already verified exact owner/SYSTEM protected
            # DACL and child inheritance; this record contains only bounded
            # progress metadata, no market payload, token or exception text.
            acl.no_reparse(progress_path)
            acl.no_reparse(progress_path.with_name(progress_path.name+".tmp"))
            acl.atom(progress_path,body)
        run_endogenous_local_participant(root/"operator",op,local_inputs=local,trusted_announce=announce,
            trusted_prepare_output=lambda path:_prepare_local_operator_root(path,root,acl,sid),
            trusted_progress=report_progress)
        host_complete=True
        require(announced and child is not None,"actual participant did not launch")
        exit_code=child.wait(timeout=30)
        require(exit_code==0,"actual external participant failed")
    except BaseException as exc:
        error=type(exc).__name__
        raise
    finally:
        if child is not None:
            if child.poll() is None:
                child.terminate()
                try:child.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    child.kill();child.wait(timeout=15)
            exit_code=child.returncode
        # Listener closed by operator return/exception. Never retain bearer.
        for path in (handoff,handoff.with_name(handoff.name+".tmp")):
            if path.exists():path.unlink()
        selector_trace=participant/"private-selector-trace.jsonl"
        record(root/"private-launch-status.json",{
            "version":"marketworld-endogenous-local-private-launch-status-v1","precommit_sha256":file_sha(pre_path),
            "actual_participant_exit_code":exit_code,"actual_operator_completed":host_complete,
            "actual_callback_once":announced,"handoff_removed_after_listener":not handoff.exists(),
            "selector_trace_sha256":file_sha(selector_trace) if selector_trace.is_file() else None,
            "exception_type":error,"ranking_eligible":False,
        })


def _child(life: Any,cmd:list[str],root:Path,logs:Path,label:str,timeout:int)->dict[str,Any]:
    started=time.perf_counter();peak_rss=peak_work=peak_db=samples=0;failure=None;exit_code=None
    logs.mkdir(exist_ok=True)
    with (logs/f"{label}.stdout").open("xb") as out,(logs/f"{label}.stderr").open("xb") as err:
        env=_clean_env()
        if label=="host":env["MW_LOCAL_NATIVE_HOST_CHILD"]="1"
        proc=subprocess.Popen(cmd,cwd=root,env=env,stdin=subprocess.DEVNULL,stdout=out,stderr=err,
                               creationflags=life.CREATE_SUSPENDED,close_fds=True)
        close=None
        try:
            close=life.bind_windows_job(proc.pid)
            while proc.poll() is None:
                z=life.sample_tree(proc.pid)
                if z is not None:samples+=1;peak_rss=max(peak_rss,z.rss_bytes)
                peak_work=max(peak_work,life.workspace_size(root))
                db=root/"operator"/"full.sqlite3"
                if db.is_file():peak_db=max(peak_db,db.stat().st_size)
                if max(peak_rss,peak_work,peak_db)>GIB:failure="resource-limit-observed";break
                if time.perf_counter()-started>timeout:failure="wall-time-limit";break
                time.sleep(.5)
            if failure:life.terminate_tree(proc.pid)
            exit_code=proc.wait(timeout=30)
        except BaseException:
            failure=failure or "native-supervision-failed"
            if proc.poll() is None:life.terminate_tree(proc.pid)
            exit_code=proc.wait(timeout=30)
        finally:
            if close is not None:close()
    peak_work=max(peak_work,life.workspace_size(root));db=root/"operator"/"full.sqlite3"
    if db.is_file():peak_db=max(peak_db,db.stat().st_size)
    if not samples or max(peak_rss,peak_work,peak_db)>GIB:failure=failure or "resource-evidence-missing-or-limit"
    return {"label":label,"actual_process_exit_code":exit_code,"failure":failure,"resource_samples":samples,
            "peak_sampled_tree_rss_bytes":peak_rss,"peak_workspace_bytes":peak_work,"peak_db_bytes":peak_db,
            "wall_seconds":time.perf_counter()-started,"scope":"sampled trusted same-owner process tree; not hostile sandbox"}


def _execution_args(a:argparse.Namespace)->list[str]:
    values=[]
    for n in ("bundle","bundle_zip","bundle_zip_sha256","bundle_manifest_sha256","block_sha256","activation",
              "activation_sha256","entrant"):
        values.extend(["--"+n.replace("_","-"),str(getattr(a,n))])
    return values


def verify_safe_result(raw:bytes,pre:dict[str,Any],pre_sha:str,iv:dict[str,Any],inventory_sha:str)->dict[str,Any]:
    result=parse(raw,lf=True)
    fields={
        "version","status","participant_profile","endogenous_actor_replay",
        "external_endogenous_actor_intent_replay_verified","independent_actual_projection_verified",
        "risk_support_diagnostics","market_wide_diagnostics","resources","actual_independent_paid_aggregate",
        "admission_commitment","public_contract_core_sha256","core_sha256","transport_commitment",
        "precommit_sha256","inventory_sha256","source_lock_sha256","sdk_sha256","base_sdk_sha256",
        "policy_sha256","verifier_sha256","client_trace_sha256","sealed_database_sha256",
        "actual_market_windows","actual_decisions","independently_verified_own_cuts","verified_risk_paid_cuts",
        "actual_terminal_ack","terminal_receipt_sha256","actual_action_counts","own_paid_receipts_sha256",
        "verified_own_receipts","positive_paid_receipts","active_receipts","passive_receipts","risk_coverage",
        "actual_financial_outcomes","actual_execution_category","actual_execution_summary","client_exit_code",
        "host_exit_code","full_hour_completed","ranking_eligible","score_eligible","scope",
    }
    if "local_operational_policy_sha256" in pre:
        fields|={"local_operational_policy_sha256","actual_history_group_traders","actual_formal_group_traders"}
        require(pre["local_operational_policy_sha256"]==result.get("local_operational_policy_sha256")==LOCAL_FORMAL_GROUP_POLICY_SHA256
                and result.get("actual_history_group_traders")==16 and result.get("actual_formal_group_traders")==128,
                "independent actual local operational grouping differs")
    require(set(result)==fields and result["version"]=="marketworld-endogenous-local-independent-external-v1"
            and result["status"]=="independent-actual-endogenous-local-participant-verified-unranked"
            and result["participant_profile"]==LOCAL_PROFILE
            and all(result[k]==pre[k] for k in ("admission_commitment","public_contract_core_sha256",
                "core_sha256","transport_commitment","source_lock_sha256","sdk_sha256","base_sdk_sha256",
                "policy_sha256","verifier_sha256"))
            and result["precommit_sha256"]==pre_sha and result["inventory_sha256"]==inventory_sha
            and result["client_trace_sha256"]==iv["client_trace_sha256"]
            and all(hx(result[k]) for k in ("sealed_database_sha256","terminal_receipt_sha256","own_paid_receipts_sha256"))
            and all(type(result[k]) is int and result[k]==n for k,n in (
                ("actual_market_windows",720),("actual_decisions",180),("independently_verified_own_cuts",181),
                ("verified_risk_paid_cuts",721),("host_exit_code",0),("client_exit_code",0)))
            and all(result[k] is True for k in ("actual_terminal_ack","external_endogenous_actor_intent_replay_verified",
                                               "independent_actual_projection_verified"))
            and all(result[k] is False for k in ("full_hour_completed","ranking_eligible","score_eligible")),
            "unsafe or incomplete actual independent local participant proof")
    counts=("verified_own_receipts","positive_paid_receipts","active_receipts","passive_receipts")
    require(all(type(result[k]) is int and result[k]>=0 for k in counts)
            and result["positive_paid_receipts"]<=result["verified_own_receipts"]
            and result["active_receipts"]+result["passive_receipts"]==result["verified_own_receipts"]
            and result["actual_execution_category"] in ("no-own-fills","own-fills-zero-paid-fee","own-fills-positive-fee"),
            "actual participant execution category/counters differ")
    category=("no-own-fills" if result["verified_own_receipts"]==0 else
              "own-fills-zero-paid-fee" if result["positive_paid_receipts"]==0 else "own-fills-positive-fee")
    require(result["actual_execution_category"]==category,"actual receipt-backed category differs")
    # Only trusted exact external source generates this aggregate; separately
    # enforce recursive safe scope, no raw account/order/receipt rows/credentials.
    def walk(x:Any,depth:int=0)->None:
        require(depth<=18,"unsafe nested safe result")
        if type(x) is dict:
            require(len(x)<=400,"unsafe oversized safe mapping")
            for k,v in x.items():
                low=k.lower()
                require(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,127}",k) is not None
                        and not any(t in low for t in ("bearer_sha256","entrant_token","password","private_key",
                            "secret","raw_order","raw_receipts","raw_row","absolute_path","order_id","account_id","participant_id"))
                        and (low not in ("positions","active_orders","orders","accounts","receipts","snapshot")
                             or type(v) is int),"unexpected private/raw safe result field")
                if low.endswith("_sha256") and v is not None:require(hx(v),"invalid safe digest")
                walk(v,depth+1)
        elif type(x) is list:
            require(len(x)<=100,"unsafe raw safe-result array")
            for v in x:walk(v,depth+1)
        elif type(x) is str:
            require(len(x)<=512 and not any(t in x for t in (":\\", "file://","http://","https://","Bearer ","/tmp/","/home/","/workspace/")),
                    "unsafe arbitrary path/credential in safe result")
        else:require(x is None or type(x) in (bool,int) or (type(x) is float and math.isfinite(x)),
                     "unsafe safe-result scalar")
    walk(result)
    return result


def verify_selector_result(raw:bytes, *, label:str, pre:dict[str,Any], pre_sha:str,
                           primary_raw:bytes, client_sha:str, selector_sha:str,
                           selector_verifier_sha:str)->dict[str,Any]:
    r=parse(raw,lf=True)
    fields={"version","status","entrant","precommit_sha256","primary_result_sha256",
            "client_trace_sha256","selector_trace_sha256","policy_sha256","selector_verifier_sha256",
            "actual_decisions","matched_normalized_inputs","matched_regenerated_action_lists",
            "actual_action_count","actual_explicit_hold_count","actual_terminal_ack","ranking_eligible","score_eligible","scope"}
    require(set(r)==fields and r["version"]=="marketworld-endogenous-local-selector-parity-v1"
            and r["status"]=="independent-normalized-policy-actions-match-actual-admissions-unranked"
            and r["entrant"]==label and r["precommit_sha256"]==pre_sha
            and r["primary_result_sha256"]==sha(primary_raw) and r["client_trace_sha256"]==client_sha
            and r["selector_trace_sha256"]==selector_sha and r["policy_sha256"]==pre["policy_sha256"]
            and r["selector_verifier_sha256"]==selector_verifier_sha
            and all(type(r[k]) is int and r[k]==180 for k in
                    ("actual_decisions","matched_normalized_inputs","matched_regenerated_action_lists"))
            and type(r["actual_action_count"]) is int and r["actual_action_count"]>=0
            and type(r["actual_explicit_hold_count"]) is int and 0<=r["actual_explicit_hold_count"]<=180
            and (label!="HOLD" or (r["actual_action_count"]==0 and r["actual_explicit_hold_count"]==180))
            and r["actual_terminal_ack"] is True and r["ranking_eligible"] is False and r["score_eligible"] is False
            and r["scope"]=="independent-as-of-observation-normalization-and-exact-frozen-policy-regeneration;actual-admitted-actions-not-model-cognition-or-economic-quality",
            "actual normalized selector parity incomplete")
    return r


# Failure diagnostics are only bounded projections of protected exact private
# records. Never scan logs/DB/trace payloads, emit arbitrary exception text or
# turn a record claim into an independently verified ACK/result.
FAILURE_SCOPE="protected-operator-and-sdk-record-claims-only-not-independent-market-verification"
OPERATOR_PHASES=frozenset({
    "verified-operator-input","bound-genesis","actual-bound-history","actual-authenticated-readiness",
    "actual-formal-windows","actual-terminal-cut","seal-actual-bound-database",
    "independent-engine-public-projection-replay","independent-live-paid-and-quote-risk-replay",
    "terminal-receipt","complete-unranked-evidence",
})
SDK_PHASES=frozenset({"source","open","window","select","submit","terminal","complete"})
FAILURE_CLASSES=frozenset({
    "AdapterError","ProtocolError","ValueError","RuntimeError","TimeoutError","AssertionError",
    "TypeError","KeyError","IndexError","AttributeError","OverflowError","ZeroDivisionError",
    "ImportError","ModuleNotFoundError","OSError","PermissionError","FileNotFoundError","FileExistsError",
    "ConnectionError","ConnectionRefusedError","ConnectionResetError","BrokenPipeError","TimeoutExpired",
    "HTTPError","HTTPStatusError","URLError","JSONDecodeError","UnicodeDecodeError","ValidationError",
    "OperationalError","IntegrityError","DatabaseError","MemoryError","KeyboardInterrupt","SystemExit",
    "CancelledError","SubprocessError","ProcessLookupError",
    # Exact custom source classes in economic_trial/http_decider/participant/storage paths.
    "TrialBudgetExceeded","TerminalAckBudgetInsufficient","DecisionProcessError","DecisionTimeout",
    "HTTPReadyTimeout","HTTPTerminalAckTimeout","CompletionRejected","EntrantArtifactMismatch",
    "AuthenticationError","AuthorizationError","GatewayError","FillFeedUnavailableError",
    "IdempotencyConflictError","OpenOrderNotFoundError","ReceiptNotFoundError","RunNotFoundError",
    "BlockError","SealError","StorageError","StorageConflictError","StaleRunError","OperatorLockError",
    "PacingBoundaryMissed","PacingClockError","ScenarioEventError","UnknownScenarioEventError",
})
FAILURE_BOUNDARIES={
    "host-failed-retained-no-retry":"host-or-participant-process",
    "host-result-rejected-retained-no-retry":"host-retained-evidence-validation",
    "verifier-failed-retained-no-retry":"primary-external-verifier-process",
    "verifier-result-rejected-retained-no-retry":"primary-external-verifier-output-validation",
    "selector-verifier-failed-retained-no-retry":"selector-external-verifier-process",
    "selector-verifier-result-rejected-retained-no-retry":"selector-external-verifier-output-validation",
}


def _exception_category(value:Any, *,nullable:bool=False)->str|None:
    if value is None and nullable:return None
    require(type(value) is str and 0<len(value)<=64 and value.isidentifier(),"invalid protected exception class")
    return value if value in FAILURE_CLASSES else "OtherException"


def _bounded_int(value:Any,lower:int,upper:int)->bool:
    return type(value) is int and lower<=value<=upper


def _launch_record(raw:dict[str,Any],pre_sha:str)->dict[str,Any]:
    require(set(raw)=={"version","precommit_sha256","actual_participant_exit_code",
            "actual_operator_completed","actual_callback_once","handoff_removed_after_listener",
            "selector_trace_sha256","exception_type","ranking_eligible"}
            and raw["version"]=="marketworld-endogenous-local-private-launch-status-v1"
            and raw["precommit_sha256"]==pre_sha and raw["ranking_eligible"] is False
            and (raw["actual_participant_exit_code"] is None or _bounded_int(raw["actual_participant_exit_code"],-(1<<31),(1<<32)-1))
            and all(type(raw[k]) is bool for k in ("actual_operator_completed","actual_callback_once","handoff_removed_after_listener"))
            and (raw["selector_trace_sha256"] is None or hx(raw["selector_trace_sha256"])),
            "invalid protected launch lifecycle record")
    _exception_category(raw["exception_type"],nullable=True)
    return raw


def _launch_diagnostic(raw:dict[str,Any],pre_sha:str)->dict[str,Any]:
    a=_launch_record(raw,pre_sha)
    return {"participant_exit_code":a["actual_participant_exit_code"],
            "operator_completed":a["actual_operator_completed"],"callback_once":a["actual_callback_once"],
            "handoff_removed_after_listener":a["handoff_removed_after_listener"],
            "exception_category":_exception_category(a["exception_type"],nullable=True)}


def _operator_diagnostic(raw:dict[str,Any],admission:str)->dict[str,Any]:
    require(set(raw)=={"phase","exception_type","admission_commitment","recovery_verified","terminal_ack",
            "ranking_eligible","score_eligible"}
            and raw["admission_commitment"]==admission and raw["ranking_eligible"] is False and raw["score_eligible"] is False
            and type(raw["phase"]) is str and raw["phase"] in OPERATOR_PHASES
            and type(raw["recovery_verified"]) is bool and type(raw["terminal_ack"]) is bool
            and (not raw["terminal_ack"] or raw["recovery_verified"]),
            "invalid protected operator failure record")
    return {"reported_phase":raw["phase"],"exception_category":_exception_category(raw["exception_type"]),
            "reported_recovery_verified":raw["recovery_verified"],"reported_terminal_ack":raw["terminal_ack"]}


def _operator_progress_diagnostic(raw:dict[str,Any],admission:str)->dict[str,Any]:
    fields={"version","status","phase","exception_type","admission_commitment",
            "completed_windows","completed_decisions","elapsed_ms","phase_elapsed_ms",
            "budget_limits","budget_exceeded","recovery_verified","terminal_ack",
            "ranking_eligible","score_eligible"}
    v2=raw.get("version")=="marketworld-local-operator-progress-v2"
    require(set(raw)==(fields|{"formal_step_timings"} if v2 else fields)
            and raw["version"] in ("marketworld-local-operator-progress-v1","marketworld-local-operator-progress-v2")
            and raw["admission_commitment"]==admission and raw["ranking_eligible"] is False
            and raw["score_eligible"] is False and raw["status"] in ("progress","failed","complete")
            and type(raw["phase"]) is str and raw["phase"] in OPERATOR_PHASES
            and _bounded_int(raw["completed_windows"],0,720)
            and _bounded_int(raw["completed_decisions"],0,180)
            and raw["completed_decisions"]<=raw["completed_windows"]
            and _bounded_int(raw["elapsed_ms"],0,86400000)
            and type(raw["recovery_verified"]) is bool and type(raw["terminal_ack"]) is bool
            and (not raw["terminal_ack"] or raw["recovery_verified"])
            and ((raw["exception_type"] is not None)==(raw["status"]=="failed"))
            and (raw["status"]!="complete" or (raw["phase"]=="complete-unranked-evidence"
                 and raw["completed_windows"]==720 and raw["completed_decisions"]==180
                 and raw["recovery_verified"] and raw["terminal_ack"])),
            "invalid protected local operator progress")
    timings=raw["phase_elapsed_ms"];limits=raw["budget_limits"];exceeded=raw["budget_exceeded"]
    require(type(timings) is dict and raw["phase"] in timings and set(timings)<=OPERATOR_PHASES
            and all(_bounded_int(x,0,raw["elapsed_ms"]) for x in timings.values())
            and sum(timings.values())<=raw["elapsed_ms"]
            and type(limits) is dict and set(limits)=={"wall_ms","rss_bytes","workspace_bytes"}
            and limits["wall_ms"]==1200000
            and all(_bounded_int(limits[k],1,4*1024**3) for k in ("rss_bytes","workspace_bytes")),
            "invalid protected operator phase/budget timings")
    if exceeded is not None:
        require(type(exceeded) is dict and set(exceeded)=={"resource","observed","limit"}
                and exceeded["resource"] in limits and raw["status"]=="failed"
                and raw["exception_type"]=="TrialBudgetExceeded"
                and type(exceeded["limit"]) is int and exceeded["limit"]==limits[exceeded["resource"]]
                and _bounded_int(exceeded["observed"],exceeded["limit"]+1,1<<63),
                "invalid protected operator budget observation")
    result={"record_version":raw["version"],"reported_status":raw["status"],
            "reported_phase":raw["phase"],"exception_category":_exception_category(raw["exception_type"],nullable=raw["status"]!="failed"),
            "reported_completed_windows":raw["completed_windows"],"reported_completed_decisions":raw["completed_decisions"],
            "reported_elapsed_ms":raw["elapsed_ms"],"reported_phase_elapsed_ms":timings,
            "reported_budget_limits":limits,"reported_budget_exceeded":exceeded,
            "reported_recovery_verified":raw["recovery_verified"],"reported_terminal_ack":raw["terminal_ack"]}
    if v2:
        steps=raw["formal_step_timings"]
        maximum={"background_market":720,"public_feed_observation":900,"fee_cuts":180,
                 "participant_wait":180,"action_application":1440,"budget_resource_sample":1000000,
                 "audit_trace_io":2160}
        formal_ms=timings.get("actual-formal-windows",0)
        require(type(steps) is dict and set(steps)==set(maximum)
                and all(type(v) is dict and set(v)=={"calls","exclusive_ms"}
                        and _bounded_int(v["calls"],0,maximum[k])
                        and _bounded_int(v["exclusive_ms"],0,formal_ms)
                        and (v["calls"]>0 or v["exclusive_ms"]==0)
                        for k,v in steps.items())
                and sum(v["exclusive_ms"] for v in steps.values())<=formal_ms+1  # integer-ms clock rounding
                and ("actual-formal-windows" in timings or not any(v["calls"] for v in steps.values())),
                "invalid protected exclusive formal step timings")
        result["reported_formal_step_timings"]=steps
        result["reported_formal_unclassified_ms"]=max(0,formal_ms-sum(v["exclusive_ms"] for v in steps.values()))
    return result


def _sdk_diagnostic(raw:dict[str,Any],label:str,policy_sha:str)->dict[str,Any]:
    require(set(raw)=={"version","status","entrant","phase","failure_class","sdk_trace_sha256","selector_trace_sha256",
            "sdk_rows","selector_rows","admitted_decisions","terminal_ack","policy_sha256",
            "directional_fact_mapping","ranking_eligible"}
            and raw["version"]=="marketworld-endogenous-local-policy-trace-v1"
            and raw["entrant"]==label and raw["policy_sha256"]==policy_sha and raw["ranking_eligible"] is False
            and raw["directional_fact_mapping"]=="unmapped-no-inference"
            and raw["status"] in ("complete","failed")
            and type(raw["phase"]) is str and raw["phase"] in SDK_PHASES
            and hx(raw["sdk_trace_sha256"]) and hx(raw["selector_trace_sha256"])
            and _bounded_int(raw["sdk_rows"],0,14000) and _bounded_int(raw["selector_rows"],0,362)
            and _bounded_int(raw["admitted_decisions"],0,180) and type(raw["terminal_ack"]) is bool
            and (not raw["terminal_ack"] or raw["admitted_decisions"]==180)
            and (raw["status"]!="complete" or (raw["phase"]=="complete" and raw["admitted_decisions"]==180
                 and raw["terminal_ack"] is True and raw["failure_class"] is None))
            and (raw["status"]!="failed" or raw["failure_class"] is not None),
            "invalid protected participant SDK status record")
    return {"reported_status":raw["status"],"reported_phase":raw["phase"],
            "exception_category":_exception_category(raw["failure_class"],nullable=raw["status"]=="complete"),
            "last_completed_admitted_decisions":raw["admitted_decisions"],"reported_terminal_ack":raw["terminal_ack"],
            "reported_sdk_trace_rows":raw["sdk_rows"],"reported_selector_trace_rows":raw["selector_rows"]}


def _protected_record(path:Path,acl:Any,sid:str,project:Any,*,lf:bool=False)->tuple[str,dict[str,Any]|None]:
    """Specific regular ACL-protected metadata file, bounded bytes; no payload/log reads."""
    try:
        _safe_path(path)
        acl.no_reparse(path)  # exact native attributes, including non-junction reparse points
        if not path.exists():return "missing",None
        before=path.lstat()
        require(path.is_file() and 0<before.st_size<=16384,"invalid protected record size")
        require(acl.inherited_file_acl_ok(acl.read_acl(path,sid,file=True),sid),"protected metadata ACL differs")
        with path.open("rb") as stream:raw=stream.read(16385)
        acl.no_reparse(path)
        after=path.lstat()
        require(len(raw)==before.st_size<=16384 and
                (before.st_size,before.st_ino,before.st_mtime_ns)==(after.st_size,after.st_ino,after.st_mtime_ns),
                "protected record size or identity changed")
        return "validated-shape",project(parse(raw,lf=lf))
    except Exception:
        return "invalid-or-unreadable",None


def _failure_diagnostics(root:Path,acl:Any,pre:dict[str,Any],pre_sha:str,label:str,
                         boundary:str,cleanup:bool,launch_state:str,launch:dict[str,Any]|None)->dict[str,Any]:
    require(boundary in FAILURE_BOUNDARIES,"unknown technical failure boundary")
    try:sid=acl.current_sid()
    except Exception:
        sid=None
    if sid is None:
        op_state,sdk_state="invalid-or-unreadable","invalid-or-unreadable";op=sdk=None
    else:
        op_state,op=_protected_record(root/"private-operator-progress.json",acl,sid,
                                       lambda raw:_operator_progress_diagnostic(raw,pre["admission_commitment"]))
        if op_state=="missing":
            # Historical direct host path remains accepted under the old
            # exact old schema; invalid new records never become trusted.
            op_state,op=_protected_record(root/"operator"/"private-operator-failure.json",acl,sid,
                                           lambda raw:_operator_diagnostic(raw,pre["admission_commitment"]),lf=True)
        sdk_state,sdk=_protected_record(root/"participant"/"private-sdk-status.json",acl,sid,
                                         lambda raw:_sdk_diagnostic(raw,label,pre["policy_sha256"]))
    # Validation of source shape and exact frozen identity does not prove
    # underlying private claims; mark them separately from actual process exits.
    return {"version":"marketworld-native-local-failure-diagnostics-v1",
            "failure_boundary":FAILURE_BOUNDARIES[boundary],"scope":FAILURE_SCOPE,
            "operator_record_state":op_state,"operator_failure_record":op,
            "sdk_record_state":sdk_state,"sdk_status_record":sdk,
            "launch_record_state":launch_state,
            "launch_status_record":_launch_diagnostic(launch,pre_sha) if launch is not None else None,
            "supervisor_handoff_cleanup_confirmed":cleanup,
            "diagnostics_are_independent_market_verification":False}


def supervise(a: argparse.Namespace) -> None:
    native();hosted_once();block,d,owner,pre,pre_path,files,expected,artifacts=_load_block(a)
    acl=_acl(a.bundle);life=_native_lifecycle(a.bundle)
    require(a.safe_root.is_absolute() and not a.safe_root.exists(),"fresh independent safe output root required")
    root=acl.own_session();a.safe_root.mkdir()
    logs=root/"private-supervisor-logs"
    host=_child(life,[sys.executable,"-I","-B",str(Path(__file__)),"host",*_execution_args(a),
                     "--owner-root",str(root)],root,logs,"host",HOST_TIMEOUT)
    # Even after hard-kill, listener/job is closed; remove any stale protected
    # bearer handoff file. Record failure separately, not evidence child finally ran.
    cleanup=True
    for stale in (root/"private-session.json",root/"private-session.json.tmp"):
        try:
            _safe_path(stale)
            if stale.exists():stale.unlink()
            cleanup=cleanup and not stale.exists()
        except (OSError,ValueError):
            cleanup=False
    try:
        launch_state,launch=_protected_record(root/"private-launch-status.json",acl,acl.current_sid(),
                                              lambda raw:_launch_record(raw,file_sha(pre_path)))
    except Exception:
        launch_state,launch="invalid-or-unreadable",None
    participant_exit=launch.get("actual_participant_exit_code") if launch else None
    status={"version":"marketworld-endogenous-local-native-slot-status-v2","label":a.entrant,
        "block_sha256":a.block_sha256,"precommit_sha256":file_sha(pre_path),"policy_sha256":pre["policy_sha256"],
        "actual_host_process":host,"actual_participant_exit_code":participant_exit,
        "actual_verifier_process":None,"actual_selector_verifier_process":None,"status":"host-failed-retained-no-retry",
        "ranking_eligible":False,"score_eligible":False,"no_reroll":True}
    if is_diagnostic(d):
        status.update(technical_reproduction_only=True,new_independent_sample=False,
                      original_A_safe_status_sha256=ORIGINAL_REPRODUCTION["original_A_safe_status_sha256"],
                      no_original_cohort_replacement=True)
    def fail(reason:str)->None:
        status["status"]=reason
        if reason in FAILURE_BOUNDARIES:
            status["failure_diagnostics"]=_failure_diagnostics(root,acl,pre,file_sha(pre_path),a.entrant,
                reason,cleanup,launch_state,launch)
        replace_status(a.safe_root/"safe-local-slot-status.json",status)
    if host["actual_process_exit_code"]==0 and host["failure"] is None and (not cleanup or launch is None):
        fail("host-result-rejected-retained-no-retry")
        raise RuntimeError("actual launch lifecycle retention or cleanup not verified")
    if host["actual_process_exit_code"]!=0 or host["failure"] is not None or participant_exit!=0:
        fail("host-failed-retained-no-retry")
        raise RuntimeError("actual trusted host/participant failed")
    try:
        require(launch is not None and launch["actual_operator_completed"] is True
                and launch["actual_callback_once"] is True and launch["handoff_removed_after_listener"] is True,
                "actual launch completion/credential cleanup differs")
        trace=root/"participant"/"private-sdk-trace.jsonl";binding=root/"private-callback-binding.json"
        selector=root/"participant"/"private-selector-trace.jsonl"
        require(launch["selector_trace_sha256"]==file_sha(selector),"protected selector trace differs")
        sid=acl.current_sid()
        require(all(acl.inherited_file_acl_ok(acl.read_acl(p,sid,file=True),sid) for p in (trace,binding,selector)),
                "actual external trace ACL differs")
        status["selector_trace_sha256"]=launch["selector_trace_sha256"]
        iv={"version":INVENTORY_VERSION,"precommit_sha256":file_sha(pre_path),
            "actual_host_exit_code":host["actual_process_exit_code"],"actual_participant_exit_code":participant_exit,
            "client_trace_sha256":file_sha(trace),"callback_binding_sha256":file_sha(binding),
            "files":inventory(root/"operator")}
        inv=root/"private-local-external-inventory.json";record(inv,iv)
    except BaseException:
        fail("host-result-rejected-retained-no-retry")
        raise
    vdir=a.bundle/"external-verifier"
    vpath=vdir/owner["verifier_entrypoint"];out=root/"private-independent-local-result.json"
    code=a.bundle/"external-runner"
    argv=[sys.executable,"-I","-B","-c",VERIFIER_BOOTSTRAP,str(vdir),str(vpath),
        "--operator-root",str(root/"operator"),"--client-trace",str(trace),"--sdk-file",str(code/"endogenous_local_participant_sdk_v1.py"),
        "--base-sdk-file",str(code/"base_bound_admission_sdk.py.txt"),"--policy-file",str(code/f"policy-{a.entrant}.py"),
        "--callback-binding",str(binding),"--precommit",str(pre_path),"--precommit-sha256",file_sha(pre_path),
        "--inventory",str(inv),"--inventory-sha256",file_sha(inv),"--source-zip",str(artifacts.source_zip),
        "--host-wheel",str(artifacts.host_wheel),"--wheelhouse",str(artifacts.wheelhouse),
        "--runtime-hash-lock",str(artifacts.runtime_hash_lock),"--output",str(out)]
    verifier=_child(life,argv,root,logs,"verifier",VERIFIER_TIMEOUT);status["actual_verifier_process"]=verifier
    if verifier["actual_process_exit_code"]!=0 or verifier["failure"] is not None:
        fail("verifier-failed-retained-no-retry");raise RuntimeError("actual external participant verifier failed")
    try:
        require(inventory(root/"operator")==iv["files"] and file_sha(trace)==iv["client_trace_sha256"]
                and file_sha(binding)==iv["callback_binding_sha256"],"external verifier altered retained actual evidence")
        result_raw=out.read_bytes()
        result=verify_safe_result(result_raw,pre,file_sha(pre_path),iv,file_sha(inv))
        write(a.safe_root/"safe-independent-local-result.json",result_raw)
        status["independent_result_sha256"]=sha(result_raw)
        status["actual_execution_category"]=result["actual_execution_category"]
        fail("primary-replayed-selector-parity-pending")
    except BaseException:
        fail("verifier-result-rejected-retained-no-retry");raise
    parity=root/"private-selector-parity-result.json"
    argv=[sys.executable,"-I","-B",str(code/"verify_local_selector_parity_v1.py"),
        "--precommit",str(pre_path),"--precommit-sha256",file_sha(pre_path),
        "--primary-result",str(out),"--primary-result-sha256",sha(result_raw),
        "--client-trace",str(trace),"--selector-trace",str(selector),
        "--selector-trace-sha256",launch["selector_trace_sha256"],
        "--policy-file",str(code/f"policy-{a.entrant}.py"),"--entrant",a.entrant,
        "--verifier-sha256",d["selector_verifier_sha256"],"--output",str(parity)]
    if a.entrant=="RANDOM":
        argv.extend(["--control-key",str(a.bundle/"frozen-local"/"random-control-key.bin"),
                     "--control-key-commitment",block["control_key_commitment"]])
    selector_process=_child(life,argv,root,logs,"selector-verifier",300)
    status["actual_selector_verifier_process"]=selector_process
    if selector_process["actual_process_exit_code"]!=0 or selector_process["failure"] is not None:
        fail("selector-verifier-failed-retained-no-retry");raise RuntimeError("independent selector parity failed")
    try:
        require(inventory(root/"operator")==iv["files"] and file_sha(trace)==iv["client_trace_sha256"]
                and file_sha(binding)==iv["callback_binding_sha256"] and file_sha(selector)==launch["selector_trace_sha256"]
                and file_sha(out)==sha(result_raw),"selector verifier altered retained actual evidence")
        pr=parity.read_bytes()
        verify_selector_result(pr,label=a.entrant,pre=pre,pre_sha=file_sha(pre_path),
            primary_raw=result_raw,client_sha=iv["client_trace_sha256"],selector_sha=launch["selector_trace_sha256"],
            selector_verifier_sha=d["selector_verifier_sha256"])
        write(a.safe_root/"safe-independent-selector-parity.json",pr)
        status["selector_parity_sha256"]=sha(pr)
        status["status"]="independently-replayed-local-participant-unranked"
        replace_status(a.safe_root/"safe-local-slot-status.json",status)
    except BaseException:
        fail("selector-verifier-result-rejected-retained-no-retry");raise


def _args(p:argparse.ArgumentParser,names:tuple[str,...])->None:
    for n in names:
        p.add_argument("--"+n.replace("_","-"),type=(str if n.endswith("sha256") or n=="entrant" else Path),required=True)


def main()->None:
    p=argparse.ArgumentParser(description=__doc__);s=p.add_subparsers(dest="command",required=True)
    f=s.add_parser("freeze");_args(f,("bundle","design","design_sha256","approval","approval_sha256","template"))
    for n in ("origin-design","origin-block","origin-A-status","origin-wave-status"):f.add_argument("--"+n,type=Path)
    for mode in ("host","supervise"):
        q=s.add_parser(mode);_args(q,("bundle","bundle_zip","bundle_zip_sha256","bundle_manifest_sha256",
                                    "block_sha256","activation","activation_sha256","entrant"))
        _args(q,("owner_root",) if mode=="host" else ("safe_root",))
    a=p.parse_args()
    for k,v in vars(a).items():
        if isinstance(v,Path):
            setattr(a,k,v.absolute());_safe_path(getattr(a,k))
    if a.command=="freeze":freeze(a)
    elif a.command=="host":_host(a)
    else:supervise(a)

if __name__=="__main__":
    main()

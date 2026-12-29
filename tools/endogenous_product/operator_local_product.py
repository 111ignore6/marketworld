"""Owner-local, explicitly activated Windows MarketWorld participant session.

Separate from hosted research launchers; no hosted environment or attempt spoofing.
Same-owner trust only, never a blind competition or hostile-process sandbox.
"""
from __future__ import annotations
import argparse
from dataclasses import asdict, replace
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import types

HERE=Path(__file__).resolve().parent
ARTIFACTS=HERE.parent/"endogenous-artifacts"
HOST_COMMIT="2d1b98c4c33e10dd36eae12406fc0207dd77ea10"
HOST_TREE="45ca96ce07317fed2455ac56f73234b463af8368"
EXPECTED_SHA="5b495d8c06ad0c0821c4ad2e03c7a124c0c6d4122d9ff0d17080e57a58d72a63"
LAUNCH_SHA="a07a92209dbda50cb649da1a148909d71d78099ad49c93bd9c2d2eb3da50acb9"
CLIENT_SHA="f6353d384f5015955edf65e0111b75616b55f8083a64d79fb3d838f947367268"
BASE_SDK_SHA="58bf7c2510bd2fe0c70a782708ffa66b29a59e11f288916830b261e2737a73b5"
SDK_SHA="f01cb96dc85588888260f3b7820bf23480ec46870e0f362e19b483f94bb1a9c8"
VERIFIER_SHA="6765c364ebae6dfe4c8155383431f174394b9c5d32590522fa2bedced118c19e"
VERIFIER="verify_endogenous_local_external_v1.py"
VERIFIER_FILES=(VERIFIER,"endogenous_participant_actor_replay_v1.py","endogenous_actor_replay_v1.py","verify_bound_external_v3.py")
POLICY_PROFILE_SHA="a82d565696e19124ce9ddd2eba797e5d8f6f515b8d5dc89940ad34b0eb74450d"
FILE_KEYS={"private-core.json":"core_sha256","source-lock.json":"source_lock_sha256",
    "stimulus.json":"stimulus_sha256","fee-manifest.json":"manifest_sha256","fee-edition.json":"edition_sha256",
    "transport-identity.json":"transport_commitment","public-contract-core.json":"base_public_contract_core_sha256",
    "admission-envelope.json":"base_admission_commitment","local-public-contract-core.json":"public_contract_core_sha256",
    "local-admission-envelope.json":"admission_commitment","private-agent-manifest.json":"policy_sha256"}
SEAL_VERSION="marketworld-owner-local-activation-seal-v1"
STATUS_VERSION="marketworld-owner-local-participant-status-v1"
STOP_VERSION="marketworld-owner-local-stop-request-v1"

def need(ok,label):
    if not ok: raise ValueError(label)

def digest(raw): return hashlib.sha256(raw).hexdigest()

def exact_module(name,path,expected):
    raw=path.read_bytes()
    need(digest(raw)==expected,"exact product helper differs")
    mod=types.ModuleType(name)
    mod.__file__=str(path)
    sys.modules[name]=mod
    exec(compile(raw,str(path),"exec"),mod.__dict__)
    return mod

def launch_helpers():
    return exact_module("_mw_owner_launch_helpers",HERE/"local_launch.py",LAUNCH_SHA)

def checked_package(h):
    h.native()
    # No research guard bypass: this is an explicit local-only contract.
    h.require(os.environ.get("GITHUB_ACTIONS")!="true" or
        os.environ.get("MW_OWNER_PRODUCT_NATIVE_ACCEPTANCE")=="1",
        "owner product path not available in hosted research")
    for name,sha in (("participant_client.py",CLIENT_SHA),("base_bound_admission_sdk.py.txt",BASE_SDK_SHA),
        ("endogenous_local_participant_sdk_v1.py",SDK_SHA),("prior_preview_session.py.txt",h.PROTECTED_HELPER_SHA),
        ("prior_native_driver.py",h.LIFECYCLE_HELPER_SHA),("template-stimulus.json",h.TEMPLATE_SHA)):
        h.check(HERE/name,sha)
    verify=HERE/"external-verifier"
    need(set(p.name for p in verify.iterdir())==set(VERIFIER_FILES),"independent verifier file set differs")
    need(h.sha(h.canonical({n:h.file_sha(verify/n) for n in VERIFIER_FILES}))==VERIFIER_SHA,
         "independent verifier bundle differs")
    h.check(ARTIFACTS/"expected-artifacts.json",EXPECTED_SHA)
    expected,artifacts=h._source(ARTIFACTS,{"source_commit":HOST_COMMIT,"source_tree":HOST_TREE})
    return expected,artifacts

def acl_helper(h):
    a=h._helper(HERE/"prior_preview_session.py.txt",h.PROTECTED_HELPER_SHA,"_mw_owner_acl")
    a.runtime()
    return a

def check_root(acl,root):
    parent=Path(os.environ["LOCALAPPDATA"]).absolute()
    need(root.is_absolute() and root.parent==parent and root.is_dir(),"session must be a direct LocalAppData child")
    acl.no_reparse(root)
    sid=acl.current_sid()
    need(acl.directory_acl_ok(acl.read_acl(root,sid),sid),"owner/SYSTEM exact protected session required")
    return sid

def make_root(h,acl,root):
    if root is None:
        root=acl.own_session()
    else:
        parent=Path(os.environ["LOCALAPPDATA"]).absolute()
        need(root.is_absolute() and root.parent==parent and parent.is_dir() and not root.exists(),
             "fresh direct LocalAppData child required")
        acl.no_reparse(parent);acl.no_reparse(root)
        root.mkdir()
        sid=acl.current_sid()
        # Protect empty root before any private bytes are written.
        acl.acl_command(root,sid,acl.SET_DIRECT)
    sid=check_root(acl,root)
    probe=root/"owner-product-acl-probe.txt"
    try:
        h.write(probe,b"disposable owner product ACL check")
        need(acl.inherited_file_acl_ok(acl.read_acl(probe,sid,file=True),sid),"owner/SYSTEM inherited ACL failed")
    finally:
        if probe.exists():probe.unlink()
    return root,sid

def code_identity(h):
    return {n:h.file_sha(HERE/n) for n in ("operator_local_product.py","owner_agent_gateway.py","local_launch.py",
        "participant_client.py","endogenous_local_participant_sdk_v1.py","base_bound_admission_sdk.py.txt")}

def manifest_bytes(h,path):
    h._safe_path(path)
    need(path.is_file() and path.stat().st_size<=256*1024,"bounded manifest file required")
    gateway=exact_module("_mw_owner_agent_validation",HERE/"owner_agent_gateway.py",h.file_sha(HERE/"owner_agent_gateway.py"))
    return h.canonical(gateway.validate_manifest(path.read_bytes()))

def prepare(a,h):
    from marketworld.scenarios.bound_policy_core import (PolicyPlanCore,build_private_core_bytes,fixed_world_config,
        regenerate_precommit_fee_bytes,prepare_policy_genesis,fixed_policy_record)
    from marketworld.scenarios.exam_stimulus import ExamStimulusPlan
    from marketworld.scenarios.network_world import generate_nominal_physical_world
    from marketworld.scenarios.bound_admission_bridge import derive_bound_admission_records,prepare_bound_admission
    from marketworld.scenarios.endogenous_local_participant import (FrozenEndogenousLocalAdmission,
        derive_endogenous_local_records,prepare_endogenous_local_admission)
    from marketworld.scenarios.runtime_source_lock_v1 import build_runtime_source_lock_v1,verify_runtime_source_lock_v1
    expected,artifacts=checked_package(h)
    need(1<=a.seed<2**31,"owner seed must be 1..2147483647")
    manifest=manifest_bytes(h,a.policy_manifest)
    root,sid=make_root(h,acl_helper(h),a.session)
    lock=build_runtime_source_lock_v1(artifacts,expected,tooling_metadata_only=())
    verified=verify_runtime_source_lock_v1(lock,h.sha(lock),artifacts=artifacts,expected_artifacts=expected)
    need(verified.runtime_wheels_checked==20 and h.sha(h.canonical(fixed_policy_record(profile=h.PROFILE)))==POLICY_PROFILE_SHA,
         "actual runtime/profile mismatch")
    prior=ExamStimulusPlan.from_bytes(h.check(HERE/"template-stimulus.json",h.TEMPLATE_SHA),h.TEMPLATE_SHA)
    need(prior.script_sha256==h.TEMPLATE_SCRIPT_SHA and prior.physical_command is not None and prior.fact_grant is not None,
        "typed template mismatch")
    plan=replace(prior,seed=a.seed,seed_nonce=secrets.token_hex(32))
    need(plan.script_sha256==h.TEMPLATE_SCRIPT_SHA,"typed event script changed")
    stimulus=plan.canonical_bytes()
    cfg=fixed_world_config(a.seed)
    baseline=generate_nominal_physical_world(cfg)
    shocked=generate_nominal_physical_world(cfg,physical_shock=plan.physical_command)
    need(baseline.history==shocked.history and baseline.trading[:192]==shocked.trading[:192]
         and baseline.truth[:128]==shocked.truth[:128],"typed matched pre-effect differs")
    core_raw=build_private_core_bytes(cfg,plan,nominal_baseline_ledger_sha256=baseline.ledger_sha256,
        source_lock_sha256=h.sha(lock),source_artifacts=expected,profile=h.PROFILE)
    core=PolicyPlanCore(core_raw,h.sha(core_raw),h.sha(lock),expected)
    fee_manifest,edition=regenerate_precommit_fee_bytes(core,stimulus)
    genesis=prepare_policy_genesis(core_bytes=core_raw,expected_core_sha256=h.sha(core_raw),
        expected_source_lock_sha256=h.sha(lock),source_lock_bytes=lock,source_artifacts=artifacts,
        expected_source_artifacts=expected,stimulus_bytes=stimulus,manifest_bytes=fee_manifest,
        expected_manifest_sha256=h.sha(fee_manifest),edition_bytes=edition,expected_edition_sha256=h.sha(edition))
    transport,base_core,base_admission,risk=derive_bound_admission_records(genesis)
    base=prepare_bound_admission(genesis,expected_transport_identity_bytes=transport,
        expected_transport_commitment=h.sha(transport),expected_public_contract_core_bytes=base_core,
        expected_public_contract_core_sha256=h.sha(base_core),expected_admission_envelope_bytes=base_admission,
        expected_admission_commitment=h.sha(base_admission),expected_risk_execution_sha256=risk)
    lc,la=derive_endogenous_local_records(base_contract_bytes=base_core,base_contract_sha256=h.sha(base_core),
        base_admission_bytes=base_admission,base_admission_sha256=h.sha(base_admission),
        base_transport_bytes=transport,base_transport_sha256=h.sha(transport),formal_group_traders=128)
    operational=h._local_operational_identity({"local_operational_policy_sha256":h.LOCAL_FORMAL_GROUP_POLICY_SHA256},lc,la)
    prepare_endogenous_local_admission(base,FrozenEndogenousLocalAdmission(lc,h.sha(lc),la,h.sha(la)))
    files={"private-core.json":core_raw,"source-lock.json":lock,"stimulus.json":stimulus,
        "fee-manifest.json":fee_manifest,"fee-edition.json":edition,"transport-identity.json":transport,
        "public-contract-core.json":base_core,"admission-envelope.json":base_admission,
        "local-public-contract-core.json":lc,"local-admission-envelope.json":la,"private-agent-manifest.json":manifest}
    need(set(files)==set(FILE_KEYS),"exact local frozen input set")
    pre={"version":h.PRECOMMIT_VERSION,"source_artifacts":asdict(expected),
         **{FILE_KEYS[n]:h.sha(b) for n,b in files.items()},"risk_execution_sha256":risk,
         "sdk_sha256":SDK_SHA,"base_sdk_sha256":BASE_SDK_SHA,"verifier_sha256":VERIFIER_SHA,**operational}
    for n,b in files.items(): h.write(root/n,b)
    h.record(root/"private-precommit.json",pre)
    seal={"version":SEAL_VERSION,"precommit_sha256":h.sha(h.canonical(pre)),"code_sha256":code_identity(h),
          "proof_scope":"explicit-owner-local-unranked","selector_verified":False,
          "nominal_baseline_sha256":baseline.ledger_sha256,"nominal_shocked_sha256":shocked.ledger_sha256,
          "no_exchange_no_database":True,"no_blind_rank":True}
    h.record(root/"private-activation-seal.json",seal)
    print(json.dumps({"session":str(root),"precommit_sha256":seal["precommit_sha256"],
         "activation_sha256":h.file_sha(root/"private-activation-seal.json"),"market_started":False,
         "ranking_eligible":False},ensure_ascii=False),flush=True)

def load(a,h):
    root=a.session
    expected,artifacts=checked_package(h)
    acl=acl_helper(h);sid=check_root(acl,root)
    # Check all admitted exact bytes before launching external processes.
    for path in (root/"private-precommit.json",root/"private-activation-seal.json"):
        need(acl.inherited_file_acl_ok(acl.read_acl(path,sid,file=True),sid),"activation file ACL differs")
    pre=h.read(root/"private-precommit.json",a.precommit_sha256)
    seal=h.read(root/"private-activation-seal.json",a.activation_sha256)
    need(seal["version"]==SEAL_VERSION and seal["precommit_sha256"]==a.precommit_sha256
         and seal["code_sha256"]==code_identity(h) and seal["selector_verified"] is False
         and seal["no_exchange_no_database"] is True and seal["no_blind_rank"] is True,"activation seal differs")
    need(set(pre)==set(FILE_KEYS.values())|{"version","source_artifacts","risk_execution_sha256","sdk_sha256",
        "base_sdk_sha256","verifier_sha256","local_operational_policy_sha256"} and pre["version"]==h.PRECOMMIT_VERSION
        and pre["source_artifacts"]==asdict(expected) and pre["sdk_sha256"]==SDK_SHA and pre["base_sdk_sha256"]==BASE_SDK_SHA
        and pre["verifier_sha256"]==VERIFIER_SHA and pre["local_operational_policy_sha256"]==h.LOCAL_FORMAL_GROUP_POLICY_SHA256,
        "precommit identity differs")
    files={}
    for name,key in FILE_KEYS.items():
        path=root/name
        need(acl.inherited_file_acl_ok(acl.read_acl(path,sid,file=True),sid),"private frozen input ACL differs")
        files[name]=h.check(path,pre[key])
    need(manifest_bytes(h,root/"private-agent-manifest.json")==files["private-agent-manifest.json"],
        "Agent manifest is not canonical or declared identity changed")
    from marketworld.scenarios.runtime_source_lock_v1 import verify_runtime_source_lock_v1
    verified=verify_runtime_source_lock_v1(files["source-lock.json"],pre["source_lock_sha256"],
        artifacts=artifacts,expected_artifacts=expected)
    need(verified.runtime_wheels_checked==20,"runtime provenance differs")
    return root,acl,sid,pre,files,expected,artifacts

def child_args(a):
    return ["--session",str(a.session),"--precommit-sha256",a.precommit_sha256,
        "--activation-sha256",a.activation_sha256]

def host(a,h):
    need(os.environ.get("MW_LOCAL_NATIVE_HOST_CHILD")=="1","trusted owner supervisor only")
    root,acl,sid,pre,files,expected,artifacts=load(a,h)
    need(h.read(root/"private-attempt.json",h.file_sha(root/"private-attempt.json"))=={
        "precommit_sha256":a.precommit_sha256,"activation_sha256":a.activation_sha256,"ranking_eligible":False},
        "owner attempt identity differs")
    from marketworld.scenarios.bound_operator_runtime import FrozenOperatorInputs,run_endogenous_local_participant
    from marketworld.scenarios.endogenous_local_participant import FrozenEndogenousLocalAdmission
    op=FrozenOperatorInputs(core_bytes=files["private-core.json"],core_sha256=pre["core_sha256"],
        source_lock_bytes=files["source-lock.json"],source_lock_sha256=pre["source_lock_sha256"],
        source_artifacts=artifacts,expected_source_artifacts=expected,stimulus_bytes=files["stimulus.json"],
        manifest_bytes=files["fee-manifest.json"],manifest_sha256=pre["manifest_sha256"],
        edition_bytes=files["fee-edition.json"],edition_sha256=pre["edition_sha256"],
        transport_identity_bytes=files["transport-identity.json"],transport_commitment=pre["transport_commitment"],
        public_contract_core_bytes=files["public-contract-core.json"],public_contract_core_sha256=pre["base_public_contract_core_sha256"],
        admission_envelope_bytes=files["admission-envelope.json"],admission_commitment=pre["base_admission_commitment"],
        risk_execution_sha256=pre["risk_execution_sha256"])
    local=FrozenEndogenousLocalAdmission(files["local-public-contract-core.json"],pre["public_contract_core_sha256"],
        files["local-admission-envelope.json"],pre["admission_commitment"])
    participant=root/"participant";participant.mkdir()
    handoff=root/"private-session.json";binding_path=root/"private-callback-binding.json"
    child=None;announced=False;host_complete=False;exit_code=None;error=None
    def announce(message):
        nonlocal announced,child
        need(not announced,"duplicate actual loopback announcement")
        values,binding=h._callback(message,pre,a.precommit_sha256)
        acl.atom(handoff,{"version":"marketworld-endogenous-local-protected-session-v1","environment":values,
                          "ranking_eligible":False})
        need(acl.inherited_file_acl_ok(acl.read_acl(handoff,sid,file=True),sid),"private handoff ACL differs")
        h.record(binding_path,binding)
        need(acl.inherited_file_acl_ok(acl.read_acl(binding_path,sid,file=True),sid),"private binding ACL differs")
        argv=[sys.executable,"-I","-B","-X","utf8","-c",h.VERIFIER_BOOTSTRAP,str(HERE),
            str(HERE/"owner_agent_gateway.py"),"--manifest",str(root/"private-agent-manifest.json"),
            "--manifest-sha256",pre["policy_sha256"],"--sdk-adapter",str(HERE/"endogenous_local_participant_sdk_v1.py"),
            "--sdk-adapter-sha256",SDK_SHA,"--base-sdk",str(HERE/"base_bound_admission_sdk.py.txt"),
            "--base-sdk-sha256",BASE_SDK_SHA,"--trace",str(participant/"private-sdk-trace.jsonl"),
            "--status",str(participant/"private-owner-gateway-status.json")]
        with (participant/"private-stdout.log").open("xb") as stdout,(participant/"private-stderr.log").open("xb") as stderr:
            child=subprocess.Popen(argv,cwd=participant,env={**h._clean_env(),**values},
                stdin=subprocess.DEVNULL,stdout=stdout,stderr=stderr,close_fds=True)
        announced=True
    try:
        progress=root/"private-operator-progress.json"
        def report(body):
            acl.no_reparse(progress);acl.no_reparse(progress.with_name(progress.name+".tmp"))
            acl.atom(progress,body)
        run_endogenous_local_participant(root/"operator",op,local_inputs=local,trusted_announce=announce,
            trusted_prepare_output=lambda path:h._prepare_local_operator_root(path,root,acl,sid),
            trusted_progress=report)
        host_complete=True
        need(announced and child is not None,"actual gateway not launched")
        exit_code=child.wait(timeout=30)
        need(exit_code==0,"actual owner Agent process failed")
    except BaseException as exc:
        error=type(exc).__name__
        raise
    finally:
        if child is not None:
            if child.poll() is None:
                child.terminate()
                try:child.wait(timeout=10)
                except subprocess.TimeoutExpired:child.kill();child.wait(timeout=10)
            exit_code=child.returncode
        for path in (handoff,handoff.with_name(handoff.name+".tmp")):
            if path.exists():path.unlink()
        h.record(root/"private-launch-status.json",{"version":"marketworld-endogenous-local-private-launch-status-v1",
            "precommit_sha256":a.precommit_sha256,"actual_participant_exit_code":exit_code,
            "actual_operator_completed":host_complete,"actual_callback_once":announced,
            "handoff_removed_after_listener":not handoff.exists(),"selector_trace_sha256":None,
            "exception_type":error,"ranking_eligible":False})

def gate_record(a,decision):
    return {"version":STOP_VERSION,"precommit_sha256":a.precommit_sha256,
        "activation_sha256":a.activation_sha256,"decision":decision}

def gate_decision(a,h,root,acl,sid):
    path=root/"private-stop-or-complete.json"
    acl.no_reparse(path)
    if not path.exists():return None
    state,raw=h._protected_record(path,acl,sid,lambda r:r)
    need(state=="validated-shape" and raw in (gate_record(a,"stop"),gate_record(a,"complete")),
        "owner stop/completion gate identity differs")
    return raw["decision"]

def claim_gate(a,h,root,acl,sid,decision):
    """Native Windows rename does not replace an existing destination.
    Publish complete canonical bytes atomically; exactly one stop/complete wins.
    """
    h.native()
    existing=gate_decision(a,h,root,acl,sid)
    if existing is not None:return existing
    path=root/"private-stop-or-complete.json"
    temp=root/("private-owner-gate-"+secrets.token_hex(16)+".tmp")
    acl.no_reparse(path);acl.no_reparse(temp)
    try:
        h.record(temp,gate_record(a,decision))
        need(acl.inherited_file_acl_ok(acl.read_acl(temp,sid,file=True),sid),"owner gate ACL differs")
        try:os.rename(temp,path)
        except FileExistsError:pass
    finally:
        if temp.exists():temp.unlink()
    result=gate_decision(a,h,root,acl,sid)
    need(result is not None,"owner stop/completion gate missing")
    return result

def request_stop(a,h):
    h.native()
    root=a.session;acl=acl_helper(h);sid=check_root(acl,root)
    for path in (root/"private-attempt.json",root/"private-precommit.json",root/"private-activation-seal.json"):
        need(acl.inherited_file_acl_ok(acl.read_acl(path,sid,file=True),sid),"owner stop identity ACL differs")
    h.check(root/"private-precommit.json",a.precommit_sha256)
    h.check(root/"private-activation-seal.json",a.activation_sha256)
    need(h.read(root/"private-attempt.json",h.file_sha(root/"private-attempt.json"))=={
        "precommit_sha256":a.precommit_sha256,"activation_sha256":a.activation_sha256,"ranking_eligible":False},
        "owner stop attempt identity differs")
    status_path=root/"safe-local-product-status.json"
    _,status=h._protected_record(status_path,acl,sid,lambda raw:raw)
    need(status is not None and status.get("precommit_sha256")==a.precommit_sha256
         and status.get("activation_sha256")==a.activation_sha256,"no admitted owner attempt")
    existing=gate_decision(a,h,root,acl,sid)
    if existing=="stop":
        result="owner-stop-requested" if status["status"] in ("owner-session-running","owner-session-independent-replay-running") else "owner-stop-already-ended"
    elif existing=="complete" or status["status"] not in ("owner-session-running","owner-session-independent-replay-running"):
        result="owner-stop-too-late"
    else:
        result="owner-stop-requested" if claim_gate(a,h,root,acl,sid,"stop")=="stop" else "owner-stop-too-late"
    print(json.dumps({"status":result,"session_completed":status["status"]=="owner-session-independently-replayed-unranked",
        "ranking_eligible":False}),flush=True)

def stop_checker(a,h,root,acl,sid):
    return lambda:gate_decision(a,h,root,acl,sid)=="stop"

def owner_child(h,life,cmd,root,logs,label,timeout,stop_requested):
    """Same native suspended Job/RSS/workspace/wall supervision; owner stop is an additional failure boundary."""
    started=time.perf_counter();peak_rss=peak_work=peak_db=samples=0;failure=None;exit_code=None
    logs.mkdir(exist_ok=True)
    with (logs/f"{label}.stdout").open("xb") as out,(logs/f"{label}.stderr").open("xb") as err:
        env=h._clean_env()
        if label=="host":env["MW_LOCAL_NATIVE_HOST_CHILD"]="1"
        proc=subprocess.Popen(cmd,cwd=root,env=env,stdin=subprocess.DEVNULL,stdout=out,stderr=err,
                               creationflags=life.CREATE_SUSPENDED,close_fds=True)
        close=None
        try:
            close=life.bind_windows_job(proc.pid)
            while proc.poll() is None:
                if stop_requested():failure="owner-stop-requested";break
                z=life.sample_tree(proc.pid)
                if z is not None:samples+=1;peak_rss=max(peak_rss,z.rss_bytes)
                peak_work=max(peak_work,life.workspace_size(root))
                db=root/"operator"/"full.sqlite3"
                if db.is_file():peak_db=max(peak_db,db.stat().st_size)
                if max(peak_rss,peak_work,peak_db)>h.GIB:failure="resource-limit-observed";break
                if time.perf_counter()-started>timeout:failure="wall-time-limit";break
                time.sleep(.5)
            if not failure and stop_requested():failure="owner-stop-requested"
            if failure and proc.poll() is None:life.terminate_tree(proc.pid)
            exit_code=proc.wait(timeout=30)
        except BaseException:
            failure=failure or "native-supervision-failed"
            if proc.poll() is None:life.terminate_tree(proc.pid)
            exit_code=proc.wait(timeout=30)
        finally:
            if close is not None:close()
    peak_work=max(peak_work,life.workspace_size(root));db=root/"operator"/"full.sqlite3"
    if db.is_file():peak_db=max(peak_db,db.stat().st_size)
    if not samples or max(peak_rss,peak_work,peak_db)>h.GIB:failure=failure or "resource-evidence-missing-or-limit"
    return {"label":label,"actual_process_exit_code":exit_code,"failure":failure,"resource_samples":samples,
            "peak_sampled_tree_rss_bytes":peak_rss,"peak_workspace_bytes":peak_work,"peak_db_bytes":peak_db,
            "wall_seconds":time.perf_counter()-started,"scope":"sampled trusted same-owner process tree; not hostile sandbox"}


def run(a,h):
    root,acl,sid,pre,files,expected,artifacts=load(a,h)
    life=h._helper(HERE/"prior_native_driver.py",h.LIFECYCLE_HELPER_SHA,"_mw_owner_lifecycle")
    life._native_target();need(life.LIMIT_BYTES==h.GIB,"native process resource limit differs")
    need(set(p.name for p in root.iterdir())<=set(FILE_KEYS)|{"private-precommit.json","private-activation-seal.json","safe-owner-acl.json"},
         "nonfresh owner session; retain prior attempt")
    # Exclusive attempt creation; no silent resume, retry or overwritten RED.
    h.record(root/"private-attempt.json",{"precommit_sha256":a.precommit_sha256,
        "activation_sha256":a.activation_sha256,"ranking_eligible":False})
    stop_requested=stop_checker(a,h,root,acl,sid)
    logs=root/"private-supervisor-logs"
    safe=root/"safe-local-product-status.json"
    status={"version":STATUS_VERSION,"status":"owner-session-running","precommit_sha256":a.precommit_sha256,
        "activation_sha256":a.activation_sha256,"scope":"owner-local-trusted-process-not-hostile-sandbox",
        "ranking_eligible":False,"score_eligible":False,"blind_seed":False,"selector_verified":False,
        "independent_policy_selection":"not-verified-arbitrary-owner-agent","actual_terminal_ack":False,
        "independent_actual_settlement_verified":False,"credential_cleanup_verified":False,
        "actual_host_process":None,"actual_verifier_process":None,"owner_stop_requested":False}
    def publish(label):
        status["status"]=label;h.replace_status(safe,status)
    publish("owner-session-running")
    try:
        try:
            result=owner_child(h,life,[sys.executable,"-I","-B","-X","utf8",str(HERE/"operator_local_product.py"),
                "host",*child_args(a)],root,logs,"host",h.HOST_TIMEOUT,stop_requested)
            status["actual_host_process"]=result
        finally:
            for stale in (root/"private-session.json",root/"private-session.json.tmp"):
                acl.no_reparse(stale)
                if stale.exists():stale.unlink()
            status["credential_cleanup_verified"]=not any((root/n).exists() for n in ("private-session.json","private-session.json.tmp"))
        progress_state,progress=h._protected_record(root/"private-operator-progress.json",acl,sid,
            lambda raw:h._operator_progress_diagnostic(raw,pre["admission_commitment"]))
        status["operator_progress_record"]=progress_state
        status["operator_progress"]=progress
        launch_state,launch=h._protected_record(root/"private-launch-status.json",acl,sid,
            lambda raw:h._launch_record(raw,a.precommit_sha256))
        status["launch_record"]=launch_state
        need(result["actual_process_exit_code"]==0 and result["failure"] is None and launch is not None
             and launch["actual_participant_exit_code"]==0 and launch["actual_operator_completed"] is True
             and launch["actual_callback_once"] is True and launch["handoff_removed_after_listener"] is True
             and status["credential_cleanup_verified"],"actual host/participant lifecycle failed")
        trace=root/"participant"/"private-sdk-trace.jsonl";binding=root/"private-callback-binding.json"
        for path in (trace,binding):
            need(acl.inherited_file_acl_ok(acl.read_acl(path,sid,file=True),sid),"private actual trace ACL differs")
        gateway=root/"participant"/"private-owner-gateway-status.json"
        need(acl.inherited_file_acl_ok(acl.read_acl(gateway,sid,file=True),sid),"private gateway status ACL differs")
        g=h.parse(gateway.read_bytes())
        need(g["version"]=="marketworld-owner-agent-gateway-status-v1" and g["status"]=="complete"
             and g["admitted_decisions"]==180 and g["terminal_ack"] is True and g["agent_exit_code"]==0
             and g["sdk_trace_sha256"]==h.file_sha(trace) and g["policy_manifest_sha256"]==pre["policy_sha256"]
             and g["selector_verified"] is False,"gateway completion evidence differs")
        iv={"version":h.INVENTORY_VERSION,"precommit_sha256":a.precommit_sha256,"actual_host_exit_code":0,
            "actual_participant_exit_code":0,"client_trace_sha256":h.file_sha(trace),"callback_binding_sha256":h.file_sha(binding),
            "files":h.inventory(root/"operator")}
        inv=root/"private-local-external-inventory.json";h.record(inv,iv)
        vdir=HERE/"external-verifier";out=root/"private-independent-local-result.json"
        argv=[sys.executable,"-I","-B","-X","utf8","-c",h.VERIFIER_BOOTSTRAP,str(vdir),str(vdir/VERIFIER),
            "--operator-root",str(root/"operator"),"--client-trace",str(trace),
            "--sdk-file",str(HERE/"endogenous_local_participant_sdk_v1.py"),"--base-sdk-file",str(HERE/"base_bound_admission_sdk.py.txt"),
            "--policy-file",str(root/"private-agent-manifest.json"),"--callback-binding",str(binding),
            "--precommit",str(root/"private-precommit.json"),"--precommit-sha256",a.precommit_sha256,
            "--inventory",str(inv),"--inventory-sha256",h.file_sha(inv),"--source-zip",str(artifacts.source_zip),
            "--host-wheel",str(artifacts.host_wheel),"--wheelhouse",str(artifacts.wheelhouse),
            "--runtime-hash-lock",str(artifacts.runtime_hash_lock),"--output",str(out)]
        publish("owner-session-independent-replay-running")
        need(not stop_requested(),"owner-stop-requested")
        vr=owner_child(h,life,argv,root,logs,"verifier",h.VERIFIER_TIMEOUT,stop_requested)
        status["actual_verifier_process"]=vr
        need(vr["actual_process_exit_code"]==0 and vr["failure"] is None,"independent replay failed")
        need(h.inventory(root/"operator")==iv["files"] and h.file_sha(trace)==iv["client_trace_sha256"]
             and h.file_sha(binding)==iv["callback_binding_sha256"],"independent verifier modified retained actual inputs")
        need(not stop_requested(),"owner-stop-requested")
        raw=out.read_bytes()
        independent=h.verify_safe_result(raw,pre,a.precommit_sha256,iv,h.file_sha(inv))
        need(claim_gate(a,h,root,acl,sid,"complete")=="complete","owner-stop-requested")
        h.write(root/"safe-independent-local-result.json",raw)
        status["independent_result_sha256"]=h.sha(raw)
        status["actual_terminal_ack"]=independent["actual_terminal_ack"]
        status["independent_actual_settlement_verified"]=True
        publish("owner-session-independently-replayed-unranked")
        print(json.dumps({"status":status["status"],"actual_terminal_ack":True,"ranking_eligible":False,
            "result":str(root/"safe-independent-local-result.json")},ensure_ascii=False),flush=True)
    except BaseException as exc:
        status["failure_class"]=type(exc).__name__
        try: status["owner_stop_requested"]=stop_requested()
        except Exception: status["owner_stop_requested"]=False
        publish("owner-session-stopped-retained" if status["owner_stop_requested"] else "owner-session-failed-retained")
        raise

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="mode",required=True)
    m=sub.add_parser("example-manifest",help="create exact manifest for included sample Agent")
    m.add_argument("--output",type=Path,required=True)
    p=sub.add_parser("prepare")
    p.add_argument("--session",type=Path)
    p.add_argument("--seed",type=int,required=True)
    p.add_argument("--policy-manifest",type=Path,required=True)
    for mode in ("run","host","request-stop"):
        p=sub.add_parser(mode)
        p.add_argument("--session",type=Path,required=True)
        p.add_argument("--precommit-sha256",required=True)
        p.add_argument("--activation-sha256",required=True)
    a=parser.parse_args()
    try:
        h=launch_helpers()
        if a.mode=="example-manifest":
            h.native()
            executable=Path(sys.executable).absolute();sample=HERE/"owner_agent_example.py"
            manifest={"version":"marketworld-owner-agent-command-v1",
                "argv":[str(executable),"-I","-B","-X","utf8",str(sample)],
                "files":{str(p):h.file_sha(p) for p in (executable,sample)}}
            h.record(a.output,manifest)
            print(str(a.output),flush=True)
            return 0
        {"prepare":prepare,"run":run,"host":host,"request-stop":request_stop}[a.mode](a,h)
        return 0
    except BaseException as exc:
        # Retained private progress/logs for diagnostics; no arbitrary exception content.
        print("owner-local product command failed:",type(exc).__name__,file=sys.stderr,flush=True)
        return 1

if __name__=="__main__":
    raise SystemExit(main())

"""Inert, source-capable native H-mask driver; Stage A cannot create an exchange.
Stage B requires a separate exact owner envelope and the actual frozen Stage A ZIP.
Only a single known public H-mask diagnostic, never H0 rerun, blind/HTTP/LLM/rank.
"""
from __future__ import annotations
import argparse, ast, hashlib, importlib.util, json, os, subprocess, sys, zipfile
from dataclasses import asdict
from pathlib import Path

from marketworld.scenarios.public_known_hold_pair import (
    KNOWN_STIMULUS_SHA256, PublicKnownHoldPairV1, build_public_known_hold_pair_bytes,
    prepare_known_hold_pair_genesis, regenerate_known_hold_pair_fee_bytes,
)
from marketworld.scenarios.public_known_maker_center_ablation import (
    build_maker_center_plan_bytes, VerifiedMakerCenterPlan,
)
from marketworld.scenarios.public_known_hold_runtime import run_public_known_maker_center_ablation
from marketworld.scenarios.runtime_source_lock_v1 import (
    ExpectedRuntimeArtifactsV1, RuntimeArtifactsV1, build_runtime_source_lock_v1,
    verify_runtime_source_lock_v1,
)

HOST="f807da5a6dd4ced4bc87ba3072a43de9f44025eb"
TREE="be9041189658aaed17ef486aa34cc4adf4676b17"
PREREG="e14a341710bf877e3ee0f7511cee369b967a3204"
BASE_HARNESS="6f9b9641207cb543e5f12ef4c88cec7a3af5e9da"
BASE_HELPER_SHA="30d1b703cb388b6766f1f2516db0370c027d8544403c4a7c9fdae9b3096f466f"
BASE_VERIFIER_COMMIT="d8efc22f025a0b284e99881e8191161573e13c37"
VERIFIER_COMMIT="261d1f2fb9ed26157495c6f7c113f6591c5f33e8"
VERIFIER_TREE="941ae8264c89b6fe7d5bae3434858a8b6b7f92ed"
BASE_METRICS_SHA="72b23955ef336167e39181b87328d5b7dad46dde28adc215e92e9f88c702a770"
BASE_VERIFIER_SHA="2ba88b5efaea90ab69f8aede64e6e13e8a821ce2986e01cdde8fed935481712a"
METRICS_SHA="5f1bccd0bba171f1dae4ca8b5ebb05f395485c9b254a7816320bf4a143e8212e"
VERIFIER_SHA="1df4d42398564341d7f067fad644bbf66efda8d4ec9b3cb151bc2571470a29ae"
ARCHIVE_COMMIT="2c3abb8aee46d7b3b2122abca17ad810bfd5c34f"
ARCHIVE_ZIP_SHA="dcd5d09508a0921e0f0bb4da1c339ae977846fe69f30becd91a2ee992902e093"
ARCHIVE_RESULT_SHA="95839f7f34f8c042f1a37be975b817a16bc387b776eb2a8b0c57efe12f6f84f8"
OLD_PAIR_SHA="32b127f5cbc991a3132c4d37250041f88de9324bf545e73d06328990bd9bce18"
OLD_NOMINAL_SHA="7b3681025f4f760c1d92d27f996c0952dc092f8fc19cadbe3918a667e5586b79"
OLD_ROWS_SHA="bbb958563ca174db1d13587ec1edf0b35da059e49b4a278bb94c7cc5d281269d"
OLD_MANIFEST_SHA="70621476b460f55141a40c5ad78130200cdda01b9788170d5ed62c1b4bf350f7"
OLD_H_EDITION_SHA="64862c5455e9257c032d12bd4537b42e8ee3e4ca83783c2b8b16b552d0567eb2"
RUNTIME_LOCK_SHA="e71afbb5bab082075688fc431eed842754dd49a8b94c2ce3146357d0fa2ad0af"
PRIOR_ZIP_SHA="28283a2cf8e4794644bbd335c1b908c98da4d6b7dd7cf714bfe465ad57e8f41d"
PRIOR_MANIFEST_SHA="f3621d58d392dd39ed14d160e4dc5aa6a8050ed27ca76abe9ffb5b6a00e410f0"
PRECOMMIT="marketworld-public-known-maker-center-ablation-external-precommit-v1"
INVENTORY="marketworld-public-known-maker-center-ablation-retained-inventory-v1"
STAGE_A="marketworld-public-known-maker-center-native-stage-a-approval-v1"
ACTIVATION="marketworld-public-known-maker-center-native-activation-v1"
SCOPE="one-public-known-accelerated-H-mask-only-no-H0-rerun-no-blind-HTTP-LLM-rank"
HOST_TIMEOUT=1800
VERIFIER_TIMEOUT=1200
LIMIT=2**30
MEMBERS={
 "safe/safe-native-pair-status.json":(1493,"c28827c611a23abb41009861439d226e5557fc039171c4a72738a1e4fbddc1cb"),
 "safe/safe-independent-causal-result.json":(76891,ARCHIVE_RESULT_SHA),
 "safe/safe-prelaunch-nominal-record.json":(13352,OLD_NOMINAL_SHA),
 "safe-preimport.json":(148,"123ced8d14dad8ecc17b6b905378c5bb3b02367a3a133da10339ad9e1789ed87"),
}
MODULES=(
 ("public_known_hold_pair_metrics_v1.py","public_known_hold_pair_metrics_v1",BASE_METRICS_SHA),
 ("verify_public_known_hold_pair_v1.py","public_known_hold_pair_verifier_v1",BASE_VERIFIER_SHA),
 ("public_known_maker_center_metrics_v1.py","public_known_maker_center_metrics_v1",METRICS_SHA),
 ("verify_public_known_maker_center_ablation_v1.py","public_known_maker_center_verifier_v1",VERIFIER_SHA),
)
VERIFIER_BOOTSTRAP="""import ast,hashlib,importlib.util,json,pathlib,sys,traceback
def require(ok,msg):
    if not ok: raise ValueError(msg)
require(sys.flags.isolated and sys.dont_write_bytecode and sys.flags.optimize==0,'actual isolated no-bytecode verifier required')
directory=pathlib.Path(sys.argv[1]); module_spec=json.loads(sys.argv[2]); reasons=set(); names=set()
require(len(module_spec)==4 and len({x[0] for x in module_spec})==4,'four fixed independent sources required')
for filename,name,expected in module_spec:
    p=directory/filename; names.add(filename)
    require(p.is_file() and not p.is_symlink() and not p.is_junction(),'exact regular external source required')
    raw=p.read_bytes(); require(hashlib.sha256(raw).hexdigest()==expected,'external source hash differs')
    for node in ast.walk(ast.parse(raw)):
        if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in ('require','ValueError','RuntimeError','_require'):
            for arg in node.args:
                if isinstance(arg,ast.Constant) and type(arg.value) is str and 0<len(arg.value)<=300:reasons.add(arg.value)
    spec=importlib.util.spec_from_file_location(name,p);require(spec is not None,'exact source module spec absent')
    mod=importlib.util.module_from_spec(spec);sys.modules[name]=mod
    exec(compile(raw,str(p),'exec'),mod.__dict__)
v=module_spec[-1];sys.argv=[str(directory/v[0]),*sys.argv[3:]]
try:sys.modules[v[1]].main()
except Exception as exc:
    if '--output' in sys.argv:
        out=pathlib.Path(sys.argv[sys.argv.index('--output')+1]); frames=[f for f in traceback.extract_tb(exc.__traceback__) if pathlib.Path(f.filename).name in names]
        last=frames[-1] if frames else None;kind=type(exc).__name__
        if len(kind)>80 or not kind.replace('_','').isalnum():kind='unmapped-exception'
        row={'version':'public-known-mask-verifier-safe-red-v1','failure_class':kind,'source_module':pathlib.Path(last.filename).name if last else None,'source_line':last.lineno if last else None,'controlled_reason':str(exc) if str(exc) in reasons else None}
        with (out.parent/'independent-verifier-failure.json').open('xb') as f:f.write(json.dumps(row,sort_keys=True,separators=(',',':')).encode())
    raise
"""
VERIFIER_ARGS=("pair-root","precommit","expected-precommit-sha256","inventory","expected-inventory-sha256","source-zip","host-wheel","wheelhouse","runtime-hash-lock","archived-safe-result","maker-center-plan","output")
ARTIFACT_ARGS=("source_zip","host_wheel","wheelhouse","runtime_hash_lock","verifier_dir","prior_helper","archived_safe_zip","stage_b_script")
COMMON_ARGS=("freeze_root","expected_precommit_sha256","activation","expected_activation_sha256","freeze_bundle",*ARTIFACT_ARGS,"pair_root")
def require(ok,reason):
    if not ok:raise ValueError(reason)
def canon(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def sha(x):return hashlib.sha256(x).hexdigest()
def raw(p):
    require(p.is_file() and not p.is_symlink() and not p.is_junction(),"regular exact artifact required")
    return p.read_bytes()
def check(p,h):
    b=raw(p);require(sha(b)==h,"exact raw artifact SHA differs");return b
def record(p,row):write(p,canon(row))
def write(p,b):
    with p.open("xb") as f:f.write(b)
def read(p,h):
    b=check(p,h);x=json.loads(b);require(type(x) is dict and canon(x)==b,"noncanonical external record");return x
def prior(a):
    b=check(a.prior_helper,BASE_HELPER_SHA)
    spec=importlib.util.spec_from_file_location("prior_native_hold_pair_helper_v1",a.prior_helper)
    require(spec is not None,"prior helper module spec failed")
    m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m
    exec(compile(b,str(a.prior_helper),"exec"),m.__dict__)
    m._native_target()
    return m
def expected(x):
    require(type(x) is dict and set(x)=={"source_commit","source_tree","source_zip_sha256","host_wheel_sha256","runtime_hash_lock_sha256"},"source artifact schema")
    r=ExpectedRuntimeArtifactsV1(**x)
    require(r.source_commit==HOST and r.source_tree==TREE and r.runtime_hash_lock_sha256==RUNTIME_LOCK_SHA,"new host and trusted exact runtime lock")
    return r
def artifacts(a):return RuntimeArtifactsV1(a.source_zip,a.host_wheel,a.wheelhouse,a.runtime_hash_lock)
def source_checks(a):
    for f,_,h in MODULES:check(a.verifier_dir/f,h)
    check(a.prior_helper,BASE_HELPER_SHA)
def invocation():
    return {"version":"public-known-mask-native-invocation-v1","runtime":"Windows-CPython3.12.10-x64-isolated-no-bytecode",
        "prior_helper_sha256":BASE_HELPER_SHA,"verifier_bootstrap_sha256":sha(VERIFIER_BOOTSTRAP.encode()),
        "verifier_module_specs":MODULES,"verifier_cli_roles":VERIFIER_ARGS,
        "common_host_supervisor_argument_roles":COMMON_ARGS,"arm_order":["H"],"logical_windows":720,
        "trusted_process_job":"create-suspended-bind-kill-on-close-resume","scope":SCOPE}
def code_bindings(a):
    return {"native_driver_sha256":sha(raw(Path(__file__))),"prior_helper_sha256":BASE_HELPER_SHA,
        "native_stage_b_script_sha256":sha(raw(a.stage_b_script)),
        "verifier_bootstrap_sha256":sha(VERIFIER_BOOTSTRAP.encode()),"invocation_contract_sha256":sha(canon(invocation())),
        "verifier_sha256":VERIFIER_SHA,"metrics_sha256":METRICS_SHA,
        "base_verifier_sha256":BASE_VERIFIER_SHA,"base_metrics_sha256":BASE_METRICS_SHA}
def stage_a_approval(a):
    p=read(a.stage_a_approval,a.expected_stage_a_approval_sha256)
    want={"version":STAGE_A,"scope":"known-public-H-mask-no-exchange-no-DB-freeze-only", "stage_b_authorized":False,
        "no_exchange_no_DB":True,"host_source_commit":HOST,"host_source_tree":TREE,"prereg_commit":PREREG,
        "external_verifier_commit":VERIFIER_COMMIT,"external_verifier_tree":VERIFIER_TREE,
        "base_verifier_commit":BASE_VERIFIER_COMMIT,"prior_runtime_zip_sha256":PRIOR_ZIP_SHA,
        "prior_runtime_manifest_sha256":PRIOR_MANIFEST_SHA,"runtime_hash_lock_sha256":RUNTIME_LOCK_SHA,
        "archived_safe_commit":ARCHIVE_COMMIT,"archived_safe_zip_sha256":ARCHIVE_ZIP_SHA,
        "archived_safe_result_sha256":ARCHIVE_RESULT_SHA,"native_stage_a_script_sha256":sha(raw(a.stage_a_script)),**code_bindings(a)}
    require(p==want,"separately approved exact Stage A nonexchange envelope differs")
def old_safe(a):
    b=check(a.archived_safe_zip,ARCHIVE_ZIP_SHA);require(len(b)==14557,"old raw safe archive bytes")
    import io
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        require(len(z.namelist())==4 and set(z.namelist())==set(MEMBERS) and z.testzip() is None,"old safe archive member scope")
        out={}
        for n,(size,digest) in MEMBERS.items():
            v=z.read(n);require(len(v)==size and sha(v)==digest,"old exact independent safe member");out[n]=v
    return out["safe/safe-independent-causal-result.json"],out["safe/safe-prelaunch-nominal-record.json"]
def verifier_cmd(a):
    return [sys.executable,"-I","-B","-c",VERIFIER_BOOTSTRAP,str(a.verifier_dir),canon(MODULES).decode()]
def freeze(a):
    h=prior(a);source_checks(a);stage_a_approval(a)
    ex=expected(read(a.artifact_spec,a.expected_artifact_spec_sha256));at=artifacts(a)
    require(len(list(a.wheelhouse.iterdir()))==20,"exact runtime wheel set")
    lock=build_runtime_source_lock_v1(at,ex,tooling_metadata_only=())
    admitted=verify_runtime_source_lock_v1(lock,sha(lock),artifacts=at,expected_artifacts=ex)
    require(admitted.runtime_wheels_checked==20,"native source/runtime verification incomplete")
    help_actual=subprocess.run([*verifier_cmd(a),"--help"],capture_output=True,check=False,timeout=30)
    require(help_actual.returncode==0 and all(("--"+k).encode() in help_actual.stdout for k in VERIFIER_ARGS),"actual isolated verifier CLI help refused")
    old_result,old_nominal=old_safe(a)
    stim=check(a.known_stimulus,KNOWN_STIMULUS_SHA256)
    plan=build_maker_center_plan_bytes(stim);VerifiedMakerCenterPlan(plan,sha(plan))
    vp=json.loads(plan)
    pair_raw=build_public_known_hold_pair_bytes(stim,expected_source_lock_sha256=sha(lock),expected_artifacts=ex,maker_center_plan_sha256=sha(plan))
    pair=PublicKnownHoldPairV1(pair_raw,sha(pair_raw),stim,sha(lock),ex,maker_center_plan_sha256=sha(plan))
    nominal,rows=h._prelaunch_nominal(pair,a.verifier_dir/MODULES[0][0])
    n=json.loads(nominal);n["pair_sha256"]=OLD_PAIR_SHA
    require(canon(n)==old_nominal and sha(rows)==OLD_ROWS_SHA,"true nominal physical contrast or reference changed")
    arm=pair.arm("H");manifest,edition=regenerate_known_hold_pair_fee_bytes(arm)
    require(sha(manifest)==OLD_MANIFEST_SHA and sha(edition)!=OLD_H_EDITION_SHA,"unchanged genesis and distinct diagnostic fee edition")
    files={"source-lock.json":lock,"public-known-pair.json":pair_raw,"known-stimulus.json":stim,"maker-center-plan.json":plan,
        "H-manifest.json":manifest,"H-edition.json":edition,"prelaunch-nominal-record.json":nominal,
        "prelaunch-nominal-rows.json":rows,"archived-safe-result.json":old_result}
    p={"version":PRECOMMIT,"pair_sha256":sha(pair_raw),"stimulus_sha256":sha(stim),"source_lock_sha256":sha(lock),
        "source_artifacts":asdict(ex),"arm":{"arm_commitment":arm.commitment,"manifest_sha256":sha(manifest),"fee_edition_sha256":sha(edition)},
        "maker_center_plan_sha256":sha(plan),"archived_safe_result_sha256":ARCHIVE_RESULT_SHA,
        "verifier_sha256":VERIFIER_SHA,"metrics_sha256":METRICS_SHA,"base_verifier_sha256":BASE_VERIFIER_SHA,"base_metrics_sha256":BASE_METRICS_SHA}
    a.freeze_root.mkdir(mode=0o700)
    for k,b in files.items():write(a.freeze_root/k,b)
    record(a.freeze_root/"external-precommit.json",p)
    record(a.freeze_root/"safe-freeze-summary.json",{"version":"public-known-mask-native-freeze-summary-v1",
        "source_admission":asdict(admitted),"precommit_sha256":sha(canon(p)),"actual_stage_a_approval_sha256":a.expected_stage_a_approval_sha256,
        "code_bindings":code_bindings(a),"invocation_contract":invocation(),"actual_verifier_cli_help_exit_code":help_actual.returncode,
        "actual_verifier_cli_help_stdout_sha256":sha(help_actual.stdout),"frozen_inputs_sha256":{k:sha(b) for k,b in files.items()},
        "true_H_reference_sha256":vp["H_reference_sha256"],"shadow_reference_sha256":vp["H0_reference_sha256"],
        "actual_pre_effect_nominal_vector_equal":vp["H_rows"][:192]==vp["H0_rows"][:192],"old_actual_safe_result_anchor_sha256":ARCHIVE_RESULT_SHA,
        "nominal_matches_old_after_pair_identity_only":True,"scope":"no-exchange-no-market-no-DB-H-mask-preparation-only"})
def precommit(a):
    p=read(a.freeze_root/"external-precommit.json",a.expected_precommit_sha256)
    require(set(p)=={"version","pair_sha256","stimulus_sha256","source_lock_sha256","source_artifacts","arm",
        "maker_center_plan_sha256","archived_safe_result_sha256","verifier_sha256","metrics_sha256","base_verifier_sha256","base_metrics_sha256"}
        and p["version"]==PRECOMMIT and p["stimulus_sha256"]==KNOWN_STIMULUS_SHA256 and p["archived_safe_result_sha256"]==ARCHIVE_RESULT_SHA
        and (p["verifier_sha256"],p["metrics_sha256"],p["base_verifier_sha256"],p["base_metrics_sha256"])==(VERIFIER_SHA,METRICS_SHA,BASE_VERIFIER_SHA,BASE_METRICS_SHA)
        and set(p["arm"])=={"arm_commitment","manifest_sha256","fee_edition_sha256"} and p["arm"]["manifest_sha256"]==OLD_MANIFEST_SHA and p["arm"]["fee_edition_sha256"]!=OLD_H_EDITION_SHA,"exact precommit differs")
    for x in [p["pair_sha256"],p["maker_center_plan_sha256"],p["source_lock_sha256"],*p["arm"].values()]:
        require(type(x) is str and len(x)==64 and all(c in "0123456789abcdef" for c in x),"invalid precommit digest")
    return p,expected(p["source_artifacts"])
def activation(a,p):
    # The raw ZIP is hashed BEFORE actual execution, and PS verifies sealed bundle manifest.
    ac=read(a.activation,a.expected_activation_sha256)
    freeze_summary_raw=check(a.freeze_root/"safe-freeze-summary.json",ac["actual_stage_a_freeze_summary_sha256"])
    f=json.loads(freeze_summary_raw)
    require(canon(f)==freeze_summary_raw and f["precommit_sha256"]==a.expected_precommit_sha256 and f["code_bindings"]==code_bindings(a)
        and f["actual_verifier_cli_help_exit_code"]==0 and f["nominal_matches_old_after_pair_identity_only"] is True and f["actual_pre_effect_nominal_vector_equal"] is True,"actual Stage A summary invariant")
    archive_result,old_nominal=old_safe(a)
    require(raw(a.freeze_root/"archived-safe-result.json")==archive_result,"old archived result raw differs")
    for k,v in f["frozen_inputs_sha256"].items():
        require(k in {"source-lock.json","public-known-pair.json","known-stimulus.json","maker-center-plan.json","H-manifest.json","H-edition.json","prelaunch-nominal-record.json","prelaunch-nominal-rows.json","archived-safe-result.json"},"unapproved frozen file role")
        check(a.freeze_root/k,v)
    require(set(f["frozen_inputs_sha256"])=={"source-lock.json","public-known-pair.json","known-stimulus.json","maker-center-plan.json","H-manifest.json","H-edition.json","prelaunch-nominal-record.json","prelaunch-nominal-rows.json","archived-safe-result.json"},"incomplete frozen inputs")
    manifest=a.freeze_root.parent/"freeze-manifest.json"
    want={"version":ACTIVATION,"scope":SCOPE,"one_H_mask_only":True,"no_H0_actual_rerun":True,"no_reroll":True,
        "raw_market_artifact_upload_authorized":False,"arm_order":["H"],"host_timeout_seconds":HOST_TIMEOUT,
        "independent_verifier_timeout_seconds":VERIFIER_TIMEOUT,"max_arm_workspace_bytes":LIMIT,"max_arm_db_bytes":LIMIT,"max_sampled_tree_rss_bytes":LIMIT,
        "actual_stage_a_approval_sha256":f["actual_stage_a_approval_sha256"],"actual_stage_a_freeze_summary_sha256":sha(freeze_summary_raw),
        "freeze_bundle_sha256":prior(a).file_sha(a.freeze_bundle),"freeze_bundle_manifest_sha256":sha(raw(manifest)),
        "external_precommit_sha256":a.expected_precommit_sha256,"pair_sha256":p["pair_sha256"],"maker_center_plan_sha256":p["maker_center_plan_sha256"],
        "source_lock_sha256":p["source_lock_sha256"],"source_artifacts":p["source_artifacts"],"archived_safe_zip_sha256":ARCHIVE_ZIP_SHA,
        "archived_safe_result_sha256":ARCHIVE_RESULT_SHA,"prelaunch_nominal_record_sha256":f["frozen_inputs_sha256"]["prelaunch-nominal-record.json"],
        "prelaunch_nominal_rows_sha256":OLD_ROWS_SHA,"true_H_reference_sha256":f["true_H_reference_sha256"],"shadow_reference_sha256":f["shadow_reference_sha256"],
        **code_bindings(a)}
    require(ac==want,"separate exact root activation differs")
    return f
def inputs(a,p,ex):
    plan=check(a.freeze_root/"maker-center-plan.json",p["maker_center_plan_sha256"]);VerifiedMakerCenterPlan(plan,p["maker_center_plan_sha256"])
    pair=PublicKnownHoldPairV1(check(a.freeze_root/"public-known-pair.json",p["pair_sha256"]),p["pair_sha256"],
        check(a.freeze_root/"known-stimulus.json",p["stimulus_sha256"]),p["source_lock_sha256"],ex,maker_center_plan_sha256=p["maker_center_plan_sha256"])
    lock=check(a.freeze_root/"source-lock.json",p["source_lock_sha256"]);m=p["arm"]
    require(pair.arm("H").commitment==m["arm_commitment"],"frozen arm differs")
    prepared=prepare_known_hold_pair_genesis(pair,"H",source_lock_bytes=lock,source_artifacts=artifacts(a),
        manifest_bytes=check(a.freeze_root/"H-manifest.json",m["manifest_sha256"]),manifest_sha256=m["manifest_sha256"],
        edition_bytes=check(a.freeze_root/"H-edition.json",m["fee_edition_sha256"]),edition_sha256=m["fee_edition_sha256"])
    return prepared,plan
def host(a):
    prior(a);source_checks(a);p,ex=precommit(a);activation(a,p)
    require(not a.pair_root.exists(),"one fresh actual H-mask root only")
    prepared,plan=inputs(a,p,ex)
    run_public_known_maker_center_ablation(a.pair_root,prepared,plan,p["maker_center_plan_sha256"])
def common(a):
    return [x for k in COMMON_ARGS for x in ("--"+k.replace("_","-"),str(getattr(a,k)))]
def inventory(h,root,p,exit_code):
    inv=h._inventory(root,p["pair_sha256"],exit_code);inv["version"]=INVENTORY
    require(not (root/"H0").exists() and not any(k.startswith("H0/") for k in inv["files"]),"H0 actual rerun forbidden")
    return inv
def process_status(row,root):
    require(not (root/"H0").exists() and row["peak_per_arm_workspace_bytes"]["H0"]==row["peak_per_arm_db_bytes"]["H0"]==0,"unexpected second actual arm")
    return {**{k:v for k,v in row.items() if k not in {"peak_pair_workspace_bytes","peak_per_arm_workspace_bytes","peak_per_arm_db_bytes"}},
        "peak_single_arm_run_root_bytes":row["peak_pair_workspace_bytes"],"peak_H_mask_arm_workspace_bytes":row["peak_per_arm_workspace_bytes"]["H"],
        "peak_H_mask_db_bytes":row["peak_per_arm_db_bytes"]["H"]}
def overlap(a):
    roots=(a.pair_root,a.private_retention_root,a.safe_output_root)
    resolved=[v.resolve(strict=False) for v in roots]
    require(all(not v.exists() and v.parent.is_dir() and not v.parent.is_symlink() and not v.parent.is_junction() for v in roots),"fresh actual roots")
    for i,l in enumerate(resolved):
        for r in [*resolved[i+1:],*[getattr(a,k).resolve(strict=True) for k in ("freeze_root","freeze_bundle","activation",*ARTIFACT_ARGS)]]:
            require(not l.is_relative_to(r) and not r.is_relative_to(l),"actual private/safe roots overlap")
def controlled_failure(a,path):
    if not path.is_file():return None
    try:
        b=raw(path);require(len(b)<=65536,"bounded diagnostic");v=json.loads(b)
        reasons=set()
        for f,_,hashval in MODULES:
            for n in ast.walk(ast.parse(check(a.verifier_dir/f,hashval))):
                if isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id in ("require","ValueError","RuntimeError","_require"):
                    reasons.update(x.value for x in n.args if isinstance(x,ast.Constant) and type(x.value) is str and 0<len(x.value)<=300)
        require(canon(v)==b and set(v)=={"version","failure_class","source_module","source_line","controlled_reason"} and v["version"]=="public-known-mask-verifier-safe-red-v1"
            and type(v["failure_class"]) is str and len(v["failure_class"])<=80 and v["failure_class"].replace("_","").replace("-","").isalnum()
            and v["source_module"] in (None,*[x[0] for x in MODULES]) and (v["source_line"] is None or type(v["source_line"]) is int and v["source_line"]>0)
            and (v["controlled_reason"] is None or v["controlled_reason"] in reasons),"safe diagnostic")
        return v
    except (ValueError,OSError,TypeError,KeyError):return {"invalid_neutral_verifier_diagnostic":True}
def host_failure(a,p):
    result={"actual_root_exists":a.pair_root.is_dir(),"neutral_host_failure_class":None,"neutral_arm_failure_phase":None}
    for path,arm in ((a.pair_root/"private-known-maker-center-failure.json",False),(a.pair_root/"H"/"private-known-arm-failure.json",True)):
        if not path.is_file():continue
        try:
            b=raw(path);require(len(b)<=65536,"bounded neutral failure");v=json.loads(b);k=v["exception_type"]
            require(canon(v)+b"\n"==b and type(k) is str and 0<len(k)<=80 and k.replace("_","").isalnum() and v["ranking_eligible"] is False,"neutral failure schema")
            if arm:
                require(v["pair_sha256"]==p["pair_sha256"] and v["arm_kind"]=="H" and v["phase"] in {"frozen-prepared-known-arm","actual-bound-genesis","actual-bound-history","actual-formal-hold-windows","seal-and-independent-recovery","independent-actual-fee-proof"},"arm neutral phase")
                result["neutral_arm_failure_phase"]=v["phase"]
            else:
                require(v["attempt"]["pair_sha256"]==p["pair_sha256"] and v["attempt"]["arm_kind"]=="H" and v["attempt"]["maker_center_plan_sha256"]==p["maker_center_plan_sha256"],"host neutral attempt")
            result["neutral_host_failure_class"]=k
        except (ValueError,OSError,TypeError,KeyError):result["invalid_neutral_host_failure"]=True
    return result
def safe_result(a,p,f,inv_sha,path):
    b=raw(path);require(len(b)<=2**20,"bounded independently generated safe report");d=json.loads(b)
    require(canon(d)+b"\n"==b and set(d)=={"version","status","pair_sha256","precommit_sha256","inventory_sha256","maker_center_plan_sha256",
        "shadow_reference_sha256","true_H_reference_sha256","actual_H_mask","actual_maker_intervention_evidence","anchored_paid_market_contrast",
        "actual_true_nominal_physical_contrast","public_known_seed","old_raw_H_H0_replayed","ranking_eligible","score_eligible",
        "HTTP_session","terminal_HTTP_ACK","LLM_participant","full_hour_completed","scope"},"exact safe result shape")
    require(d["version"]=="marketworld-public-known-maker-center-ablation-independent-evidence-v1"
        and d["status"]=="independent-actual-public-known-H-mask-verified-unranked" and d["pair_sha256"]==p["pair_sha256"]
        and d["precommit_sha256"]==a.expected_precommit_sha256 and d["inventory_sha256"]==inv_sha and d["maker_center_plan_sha256"]==p["maker_center_plan_sha256"]
        and d["shadow_reference_sha256"]==f["shadow_reference_sha256"] and d["true_H_reference_sha256"]==f["true_H_reference_sha256"]
        and d["public_known_seed"]==314159265 and d["terminal_HTTP_ACK"] is None and all(d[k] is False for k in ("old_raw_H_H0_replayed","ranking_eligible","score_eligible","HTTP_session","LLM_participant","full_hour_completed")),"safe result immutable scope/identity")
    h=d["actual_H_mask"];m=d["actual_maker_intervention_evidence"];c=d["anchored_paid_market_contrast"];old=json.loads(raw(a.freeze_root/"archived-safe-result.json"))
    require(h["arm_kind"]=="H" and h["actual_market_windows"]==720 and h["actual_completed_tick"]==841 and h["actual_explicit_hold_applications"]==180
        and h["verified_paid_cut_count"]==181 and h["full_projection_verified"] is True and h["H_accepted_physical_branch"] is True
        and h["H0_verified_actual_null_boundary"] is False and h["actual_cash_minor"]==100000000 and all(h[k]==0 for k in ("actual_own_actions","actual_own_fills","actual_paid_fee_minor"))
        and all(h[k]==old["H"][k] for k in ("semantic_pre_effect_actor_sha256","semantic_pre_effect_paid_accounts_sha256","semantic_pre_effect_public_sha256","independently_verified_history_bars_sha256","history_counts")),"actual independent hold and prefix proof")
    require(m["actual_masked_windows"]==528 and m["maker_roster_count"]>0 and m["actual_maker_generations_verified"]==528*m["maker_roster_count"]
        and m["actual_maker_submissions_verified"]==m["actual_maker_accepted_submissions"]+m["actual_maker_rejected_submissions"],"actual changed maker seam replay")
    require(c["archived_actual_H_H0_safe_result_sha256"]==ARCHIVE_RESULT_SHA and c["old_raw_H_H0_replayed"] is False and c["ranking_eligible"] is False
        and c["semantic_pre_effect_equal_to_archived"] is True and c["true_H_reference_period_means_equal_to_archived"] is True
        and c["true_H_nominal_physical_contrast_equal_to_archived"] is True and set(c["periods"])=={"effective_before_public","after_public","whole_effective","recovery"}
        and d["actual_true_nominal_physical_contrast"]==old["actual_nominal_physical_flow_contrast"],"actual safe anchored causal contrast")
    return b
def supervise(a):
    h=prior(a);source_checks(a);p,ex=precommit(a);f=activation(a,p);overlap(a)
    private=a.private_retention_root;safe=a.safe_output_root;private.mkdir(mode=0o700);safe.mkdir(mode=0o700)
    status={"version":"public-known-native-H-mask-supervision-v1","scope":SCOPE,"pair_sha256":p["pair_sha256"],"maker_center_plan_sha256":p["maker_center_plan_sha256"],
        "activation_sha256":a.expected_activation_sha256,"external_precommit_sha256":a.expected_precommit_sha256,"actual_host":None,"actual_verifier":None,
        "retained_inventory_sha256":None,"verifier_result_sha256":None,"external_independent_verification":False,"ranking_eligible":False,"full_hour_completed":False,
        "no_H0_actual_rerun":True}
    try:
        record(private/"native-attempt.json",{"scope":SCOPE,"pair_sha256":p["pair_sha256"],"activation_sha256":a.expected_activation_sha256,"no_reroll":True})
        write(safe/"safe-prelaunch-nominal-record.json",raw(a.freeze_root/"prelaunch-nominal-record.json"))
        row=h._run_native_child([sys.executable,"-I","-B",str(Path(__file__).resolve()),"host",*common(a)],cwd=private,private_logs=private,label="host",pair_root=a.pair_root,timeout=HOST_TIMEOUT)
        status["actual_host"]=process_status(row,a.pair_root)
        if a.pair_root.is_dir():
            inv=inventory(h,a.pair_root,p,row["actual_process_exit_code"]);inv_path=private/"retained-inventory.json";record(inv_path,inv);status["retained_inventory_sha256"]=sha(canon(inv))
        require(row["actual_process_exit_code"]==0 and row["failure"] is None and status["retained_inventory_sha256"] is not None,"actual H-mask host RED")
        result=private/"independent-verifier-result.json"
        args=(a.pair_root,a.freeze_root/"external-precommit.json",a.expected_precommit_sha256,inv_path,status["retained_inventory_sha256"],a.source_zip,a.host_wheel,a.wheelhouse,a.runtime_hash_lock,a.freeze_root/"archived-safe-result.json",a.freeze_root/"maker-center-plan.json",result)
        cmd=[*verifier_cmd(a),*[x for key,v in zip(VERIFIER_ARGS,args,strict=True) for x in ("--"+key,str(v))]]
        row=h._run_native_child(cmd,cwd=private,private_logs=private,label="independent-verifier",pair_root=a.pair_root,timeout=VERIFIER_TIMEOUT)
        status["actual_verifier"]=process_status(row,a.pair_root)
        require(row["actual_process_exit_code"]==0 and row["failure"] is None and result.is_file(),"actual independent H-mask verifier RED")
        require(inventory(h,a.pair_root,p,0)==inv,"verifier changed retained actual files")
        b=safe_result(a,p,f,status["retained_inventory_sha256"],result);write(safe/"safe-independent-mask-result.json",b)
        status["verifier_result_sha256"]=sha(b);status["external_independent_verification"]=True
    except BaseException as exc:
        status["failure_class"]=type(exc).__name__;status["actual_host_failure"]=host_failure(a,p)
        status["actual_independent_verifier_failure"]=controlled_failure(a,private/"independent-verifier-failure.json")
        raise
    finally:record(safe/"safe-native-mask-status.json",status)
def add_args(parser,names):
    for n in names:parser.add_argument("--"+n.replace("_","-"),required=True,type=str if n.startswith("expected_") else lambda v:Path(v).absolute())
def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="mode",required=True)
    a=sub.add_parser("freeze");add_args(a,(*ARTIFACT_ARGS,"artifact_spec","expected_artifact_spec_sha256","known_stimulus","stage_a_script","stage_a_approval","expected_stage_a_approval_sha256","freeze_root"))
    b=sub.add_parser("host");add_args(b,COMMON_ARGS)
    c=sub.add_parser("supervise");add_args(c,(*COMMON_ARGS,"private_retention_root","safe_output_root"))
    n=p.parse_args()
    {"freeze":freeze,"host":host,"supervise":supervise}[n.mode](n)
if __name__=="__main__":main()

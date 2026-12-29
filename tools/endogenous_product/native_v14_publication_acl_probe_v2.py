"""Tiny native original V14 publication ACL regression, no actual market run."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import sys
from tempfile import TemporaryDirectory

RUNNER_SHA="ad6c63741221a63f1969d69a22205af47ea295b518abe5db75da42e89b67add4"


def need(ok,label):
    if not ok:
        raise ValueError(label)


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def summary(acl_dict, sid):
    # Sanitized native DACL shape: no actual SID, user, machine or path exposed.
    def role(x):
        return "owner" if x==sid else "system" if x=="S-1-5-18" else "administrators" if x=="S-1-5-32-544" else "other"
    return {
        "owner_is_current":acl_dict["owner"]==sid,"protected":acl_dict["protected"],
        "rules":sorted([{**{k:v for k,v in r.items() if k!="sid"},"role":role(r["sid"])}
                        for r in acl_dict["rules"]],key=lambda v:(v["role"],v["access"],v["rights"])),
    }


def main():
    runner_file, root, sibling, proof, bridge = (Path(p).absolute() for p in sys.argv[1:])
    progress={"version":"marketworld-original-native-v14-publication-acl-observations-v2","status":"incomplete","actual_market_windows":0}
    def mark(phase,**fields):
        progress.update(phase=phase,**fields)
        proof.write_text(json.dumps(progress,sort_keys=True,separators=(",",":"),allow_nan=False),encoding="utf8")
    need(os.name=="nt" and sha(runner_file)==RUNNER_SHA,"exact native original runner required")
    mark("exact-runtime-validated")
    runner=runpy.run_path(str(runner_file))
    h=runner["launch_helpers"]()
    runner["checked_package"](h)
    acl=runner["acl_helper"](h)
    root,sid=runner["make_root"](h,acl,root)
    sibling,ss=runner["make_root"](h,acl,sibling)
    need(sid==ss,"owner differs")
    operator=root/"operator"
    h._prepare_local_operator_root(operator,root,acl,sid)
    # Same exact protected root as original host; ordinary direct file control.
    direct=operator/"direct-control.bin"
    direct.write_bytes(b"engineering ACL control")
    ordinary=acl.read_acl(direct,sid,file=True)
    need(acl.inherited_file_acl_ok(ordinary,sid),"ordinary inherited control fails")
    mark("owner-system-parent-direct-control",direct_acl_shape=summary(ordinary,sid))

    # Mirror exact TemporaryDirectory(mode 0700)+hard link publication semantics.
    from marketworld.storage.archive import _publish
    with TemporaryDirectory(prefix=".acl-mimic-",dir=operator) as temp:
        stage=Path(temp)/"candidate.bin"; dest=operator/"hardlink-control.bin"
        stage.write_bytes(b"native hardlink engineering control")
        source_acl=acl.read_acl(stage,sid,file=True)
        _publish(stage,dest)
        dest_acl=acl.read_acl(dest,sid,file=True)
        samefile=os.path.samefile(stage,dest)
        source_after=acl.read_acl(stage,sid,file=True)
        mark("hardlink-mimic-observed",hardlink_samefile=samefile,
             hardlink_source_before_acl_shape=summary(source_acl,sid),
             hardlink_source_after_acl_shape=summary(source_after,sid),
             hardlink_destination_acl_shape=summary(dest_acl,sid),
             hardlink_source_destination_same_normalized_acl_after=summary(source_after,sid)==summary(dest_acl,sid))
    hardlink_after=acl.read_acl(dest,sid,file=True)
    mark("hardlink-cleanup-observed",hardlink_after_cleanup_acl_shape=summary(hardlink_after,sid))

    # The actual original fee-bound V14 initializer (genesis only; no market
    # advance/order, no historical/formal windows, arbitrary local test seed).
    from marketworld.storage.fee_execution_init import PreparedFeeExecution,initialize_fee_execution_v2,verify_fee_execution_recovery
    from marketworld.storage.fee_policy_manifest import FeePolicyInitManifestV2,build_fee_execution_edition,canonical_edition,canonical_manifest
    from marketworld.storage.v10_init import InitManifest
    m=FeePolicyInitManifestV2(schema_version=2,fee_policy="account-carry-fee-v1",
        genesis=InitManifest.model_validate({
            "run_id":"native-acl-publication-v14","seed":13,"duration_ticks":5,"fee_bps":5,
            "equity_sample_interval_ticks":1,
            "instruments":[{"instrument_id":"F01","name":"fixture","initial_price_ticks":100}],
            "participants":[{"participant_id":"entrant","cash_minor":1000000}],
        }))
    raw=canonical_manifest(m)
    source=hashlib.sha256(b"native ACL genesis engineering source").hexdigest()
    plan=hashlib.sha256(b"native ACL genesis engineering plan").hexdigest()
    edition=canonical_edition(build_fee_execution_edition(m,economic_plan_sha256=plan,actual_source_sha256=source))
    args=dict(manifest_bytes=raw,edition_bytes=edition,expected_edition_sha256=hashlib.sha256(edition).hexdigest(),
              expected_economic_plan_sha256=plan,expected_actual_source_sha256=source)
    db=operator/"full.sqlite3"
    initialize_fee_execution_v2(db,**args)
    orig_sha=sha(db)
    orig_acl=acl.read_acl(db,sid,file=True)
    source_ok=acl.inherited_file_acl_ok(orig_acl,sid)
    mark("actual-v14-genesis-published",native_original_v14_db_inherited_checker_passes=source_ok,
         original_v14_acl_shape=summary(orig_acl,sid),db_sha256=orig_sha,db_bytes=db.stat().st_size)

    # Actual exact v2 helper, not a mimic: authorization, exclusive copy, cleanup.
    B=runpy.run_path(str(bridge))
    iv={"files":{"full.sqlite3":{"bytes":db.stat().st_size,"sha256":orig_sha}}}
    independent={"sealed_database_sha256":orig_sha}
    actual_copy, v2copy=B["copy_verified_db"](h,acl,sid,ss,root,sibling,iv,independent)
    v2first=verify_fee_execution_recovery(db,**args)
    v2second=verify_fee_execution_recovery(actual_copy,**args)
    need(v2first==v2second and v2first["verified"] is True and v2first["current_tick"]==0
         and sha(actual_copy)==sha(db)==orig_sha,"exact v2 copied genesis mismatch")
    B["remove_owned_copy"](acl,actual_copy)
    need(not actual_copy.exists() and sha(db)==orig_sha,"exact v2 copied genesis cleanup failed")
    mark("exact-v2-copy-verified",exact_v2_copy_guard=True,exact_v2_copy_cleanup=True,
         v2_copy_report=v2copy, exact_v2_copy_recovery_equal=True)

    # Demonstrate a clean same-owner/sibling copy created exclusively with the
    # exact verified parent inheritance. This is a proof fixture, not a bypass
    # or authorization of arbitrary source ACLs in the product bridge.
    cp=sibling/"copy.sqlite3"
    with db.open("rb") as src, cp.open("xb") as dst:
        shutil.copyfileobj(src,dst,length=1<<20)
        dst.flush();os.fsync(dst.fileno())
    acl.no_reparse(cp)
    copy_acl=acl.read_acl(cp,sid,file=True)
    mark("exclusive-sibling-copy-observed",copy_acl_shape=summary(copy_acl,sid),
         exclusive_sibling_copy_inherited_checker_passes=acl.inherited_file_acl_ok(copy_acl,sid),
         copy_bytes_match=sha(cp)==orig_sha,source_bytes_match=sha(db)==orig_sha)
    need(acl.inherited_file_acl_ok(copy_acl,sid) and sha(cp)==orig_sha and sha(db)==orig_sha
         and not os.path.samefile(cp,db),"exclusive sibling inherited exact copy differs")
    first=verify_fee_execution_recovery(db,**args)
    second=verify_fee_execution_recovery(cp,**args)
    need(first==second and first["current_tick"]==0 and first["verified"] is True
         and sha(db)==sha(cp)==orig_sha,"unchanged genesis copy replay differs")
    actual={
        "version":"marketworld-original-native-v14-publication-acl-probe-v1",
        "scope":"short no-market genesis-only original V14 publication; no prior full protected database",
        "exact_original_runtime":True,"owner_system_root_protected":acl.directory_acl_ok(acl.read_acl(root,sid),sid),
        "owner_system_operator_protected":acl.directory_acl_ok(acl.read_acl(operator,sid),sid),
        "owner_system_sibling_protected":acl.directory_acl_ok(acl.read_acl(sibling,sid),sid),
        "direct_inherited_checker_passes":True,
        "native_staging_hardlink_samefile":samefile,
        "hardlink_source_before_acl_shape":summary(source_acl,sid),
        "hardlink_source_after_acl_shape":summary(source_after,sid),
        "hardlink_destination_acl_shape":summary(dest_acl,sid),
        "hardlink_after_cleanup_acl_shape":summary(hardlink_after,sid),
        "hardlink_inherited_checker_passes":acl.inherited_file_acl_ok(dest_acl,sid),
        "native_original_v14_db_inherited_checker_passes":source_ok,
        "v14_matches_mimic_acl_shape":summary(orig_acl,sid)==summary(dest_acl,sid),
        "direct_acl_shape":summary(ordinary,sid),
        "hardlink_acl_shape":summary(dest_acl,sid),
        "original_v14_acl_shape":summary(orig_acl,sid),
        "exclusive_sibling_copy_inherited_checker_passes":True,
        "copy_acl_shape":summary(copy_acl,sid),
        "copy_distinct_identity":True,
        "db_sha256":orig_sha,"db_bytes":db.stat().st_size,
        "original_db_unchanged":True,"copy_exact_bytes_and_independent_head_state_equal":True,
        "recovered_head_sequence":first["head_sequence"],"recovered_state_fingerprint":first["state_fingerprint"],
        "current_tick":first["current_tick"],"actual_market_windows":0,"actual_market_trade_count":0,
        "ranking_eligible":False,"score_eligible":False,
    }
    mark("complete",status="observed-no-market-genesis-and-copy",**actual)


if __name__=="__main__":
    main()

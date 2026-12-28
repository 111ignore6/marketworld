"""Native no-market regression for Windows ctime-domain source admission fix.

Bind exact old/new source bytes, original actual native stat evidence and
retained original actual ZIP by SHA256. Import standalone modules only
(stdlib), no DB/exchange/SDK creation. No fabricated timestamp-mismatch fixture.
Run with CPython3.12.10 -I -B on Windows. Raw artifact never modified.
"""
from __future__ import annotations

import argparse
import errno
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def need(ok,label):
    if not ok:
        raise RuntimeError(label)

PRIOR_NATIVE_STAT_SHA256="8c39767cd533639c70bc23ed668280661c1cccb6117fb2e85e78eea72d6dccbd"
PRIOR_RAW_ZIP_SHA256="9682244f4a170dfd1076894aa6064edb8c71aad7359278651e25afa0c5b029f5"
ORIGINAL_SOURCE_SHA256="0f2b1acf24fd0e0d6585e37067179bfcd7a0507868719b751a6e826d060b46d8"
CORRECTED_SOURCE_SHA256="72f305aacf16c6b63bcce0b49f6fe1d0c190e2203e24be8522fc63577b22503c"

def verify_recorded_original(args):
    """Read exact immutable actual native diagnostic, not synthetic stat input."""
    need(args.diagnostic_evidence_sha256==PRIOR_NATIVE_STAT_SHA256
         and sha(args.diagnostic_evidence)==PRIOR_NATIVE_STAT_SHA256,
         "prior actual diagnostic raw evidence digest mismatch")
    prior=json.loads(args.diagnostic_evidence.read_bytes())
    need(prior["source_lock_module_sha256"]==args.original_sha256==ORIGINAL_SOURCE_SHA256
         and args.corrected_sha256==CORRECTED_SOURCE_SHA256
         and args.artifact_sha256==PRIOR_RAW_ZIP_SHA256,
         "prior actual diagnostic source/artifact linkage")
    z=prior["source_zip"]
    need(z["sha256"]==z["second_content_sha256"]==args.artifact_sha256
         and z["content_stable"] is True and z["path_stamp_stable"] is True
         and z["same_handle_stamp_stable"] is True and z["native_ids_same"] is True
         and z["actual_strict_gate"]=={"accepted":False,"error":"file changed before read","error_type":"ValueError"},
         "prior actual old source RED not proven")
    keys=("st_dev","st_ino","st_mode","st_size","st_mtime_ns","st_ctime_ns")
    def stamp(r):
        return tuple(r[k] for k in keys)
    path_before=stamp(z["lstat_before"])
    fd_before=stamp(z["fstat_before"])
    need(path_before==stamp(z["lstat_after"])==stamp(z["stat_nofollow_before"])==stamp(z["stat_nofollow_after"])
         and fd_before==stamp(z["fstat_after"]) and path_before[:-1]==fd_before[:-1]
         and path_before[0]!=0 and path_before[1]!=0 and path_before[3]==4655790
         and path_before[-1]!=fd_before[-1]
         and z["path_fd_stamp_differences"]==z["nofollower_fd_stamp_differences"]==
             {"st_ctime_ns":[path_before[-1],fd_before[-1]]},
         "prior actual native sole cross-domain mismatch not proven")
    need(z["native_handle_before"]==z["native_handle_after"]==z["native_reopened_path"]
         and z["native_handle_before"]["size"]==path_before[3]
         and z["native_handle_before"]["file_index"]==path_before[1],
         "prior actual native handle identity mismatch")
    return {"native_run_id":52359771650,"exact_diagnostic_sha256":PRIOR_NATIVE_STAT_SHA256,
            "exact_source_zip_sha256":PRIOR_RAW_ZIP_SHA256,"old_gate_actual_rejected":True,
            "only_cross_source_stamp_mismatch":"st_ctime_ns","native_same_identity_and_bytes":True,
            "prior_original_path_ctime_ns":path_before[-1],"prior_original_fd_ctime_ns":fd_before[-1]}

def load_source(path, expected, name):
    need(sha(path)==expected,"source byte commitment mismatch")
    spec=importlib.util.spec_from_file_location(name,path)
    need(spec is not None and spec.loader is not None,"source import unavailable")
    mod=importlib.util.module_from_spec(spec)
    sys.modules[name]=mod
    spec.loader.exec_module(mod)
    return mod

def mismatch(path,mod):
    before=mod._stamp(path.lstat())
    with path.open("rb") as f:
        fd=mod._stamp(os.fstat(f.fileno()))
        content=f.read()
        need(mod._stamp(os.fstat(f.fileno()))==fd,"same-handle stat moved")
    need(mod._stamp(path.lstat())==before,"same-path stat moved")
    need(before[:-1]==fd[:-1] and before[0]!=0 and before[1]!=0,"other stat mismatch or invalid identity")
    return before[-1]!=fd[-1],hashlib.sha256(content).hexdigest()

def exact_rejection(callback,expected):
    try:
        callback()
    except ValueError as e:
        need(str(e)==expected,"different guard failure")
        return
    raise RuntimeError("expected security guard absent")

def mutate_during_read(mod,path,mutator,expected):
    attempted=False
    blocked=False
    try:
        with mod._regular(path,4096) as f:
            need(f.read(1)==expected[:1],"fixture read differs")
            attempted=True
            try:
                mutator()
            except OSError as e:
                need(getattr(e,"winerror",None) in (5,32,33) or e.errno in (errno.EACCES,errno.EPERM),
                     "unexpected Windows mutation failure")
                blocked=True
    except ValueError:
        need(attempted and not blocked,"spurious stable-file rejection")
        return "observed-mutation-rejected"
    need(attempted and blocked and path.read_bytes()==expected,"mutation not rejected or blocked")
    return "native-sharing-blocked"

def run(args):
    need(sys.platform=="win32" and sys.version_info[:3]==(3,12,10)
         and sys.flags.isolated and sys.flags.dont_write_bytecode,"wrong native regression runtime")
    prior=verify_recorded_original(args)
    old=load_source(args.original_source,args.original_sha256,"_old_runtime_lock")
    new=load_source(args.corrected_source,args.corrected_sha256,"_new_runtime_lock")
    actual=args.artifact
    need(sha(actual)==args.artifact_sha256,"original retained ZIP SHA mismatch")
    actual_diff,actual_hash=mismatch(actual,old)
    need(actual_hash==args.artifact_sha256,"retained ZIP bytes differ")
    # Old native RED already retained. Re-extracted byte-identical ZIP may have
    # different filesystem birth/write histories; require old rejection iff
    # this exact copy still has the diagnosed cross-source difference.
    if actual_diff:
        try:
            old._file_sha(actual)
        except ValueError as e:
            need(str(e)=="file changed before read","different old source failure")
        else:
            raise RuntimeError("old source unexpectedly accepted ctime mismatch")
    else:
        need(old._file_sha(actual)==args.artifact_sha256,"old stable ZIP changed")
    need(new._file_sha(actual)==args.artifact_sha256,"corrected retained ZIP rejected or changed")
    result={"version":"marketworld-runtime-source-lock-native-ctime-regression-v2",
            "recorded_original_native_counterexample":prior,
            "original_source_sha256":args.original_sha256,"corrected_source_sha256":args.corrected_sha256,
            "retained_artifact_sha256":args.artifact_sha256,"retained_artifact_bytes":actual.stat().st_size,
            "retained_copy_cross_ctime_differs":actual_diff,"corrected_retained_sha_match":True,
            "old_gate_on_transferred_copy":"rejected-actual-ctime-difference" if actual_diff else "accepted-copy-with-normalized-times",
            "actual_cross_domain_mismatch_directly_reproduced_in_this_run":actual_diff,
            "market_started":False,"database_created":False}
    # Preserve the measured actual prefix even if a later guard fails; no raw
    # source/path/credential, only immutable public evidence and booleans.
    print(json.dumps({"stage":"actual-original-evidence-and-corrected-copy",**result},sort_keys=True),flush=True)
    with tempfile.TemporaryDirectory() as d:
        root=Path(d)
        fresh=root/"fresh.txt"; fresh.write_bytes(b"committed")
        need(new._file_bytes(fresh,4096)==b"committed","new fresh file read differs")
        # Ordinary stable file only: no assertion that an unrelated os.utime
        # operation reproduces the already captured native ZIP stat anomaly.
        sample=root/"stable.txt"; sample.write_bytes(b"stable-content")
        sample_sha=sha(sample)
        need(new._file_sha(sample)==sample_sha,"stable file read differs")
        exact_rejection(lambda:new._file_bytes(sample,1),"not a bounded regular file")
        result.update({"fresh_file_exact":True,"stable_file_exact":True,"size_guard_rejected":True})
        link=root/"leaf-link.txt"
        os.symlink(sample,link)
        exact_rejection(lambda:new._file_sha(link),"symlink/reparse path refused")
        target=root/"nested-target";target.mkdir()
        real=target/"member";real.write_bytes(b"read-no-link")
        junction=root/"junction"
        subprocess.run(["cmd.exe","/d","/c","mklink","/J",str(junction),str(target)],
                       check=True,capture_output=True)
        exact_rejection(lambda:new._file_sha(junction/"member"),"symlink/reparse/non-directory ancestor refused")
        result.update({"leaf_symlink_rejected":True,"ancestor_junction_rejected":True})
        edit=root/"mutable.txt";edit.write_bytes(b"old")
        def append():
            with edit.open("ab") as f:
                f.write(b"changed")
        result["append_while_reading"]=mutate_during_read(new,edit,append,b"old")
        rsp=root/"replace-target.txt";rsp.write_bytes(b"orig")
        replacement=root/"replacement.txt";replacement.write_bytes(b"other")
        result["replace_while_reading"]=mutate_during_read(new,rsp,lambda:os.replace(replacement,rsp),b"orig")
        stamp=root/"mtime-change.txt";stamp.write_bytes(b"unchanged-bytes")
        def retime():
            st=stamp.stat();os.utime(stamp,ns=(st.st_atime_ns,st.st_mtime_ns-3_000_000_000))
        result["metadata_change_while_reading"]=mutate_during_read(new,stamp,retime,b"unchanged-bytes")
        # Content only: stable-but-wrong bytes must remain distinguishable by
        # retained external SHA. This is a SHA observation, not a fake runtime.
        wrong=root/"wrong.txt"; wrong.write_bytes(b"not-committed")
        need(new._file_sha(wrong)!=sample_sha,"stable content substitution indistinguishable")
        result["external_content_hash_distinguishes_mutation"]=True
    need(sha(actual)==args.artifact_sha256,"retained artifact changed during probe")
    return result

def main():
    p=argparse.ArgumentParser()
    for n in ("original-source","corrected-source","artifact","diagnostic-evidence","output"):
        p.add_argument("--"+n,type=Path,required=True)
    for n in ("original-sha256","corrected-sha256","artifact-sha256","diagnostic-evidence-sha256"):
        p.add_argument("--"+n,required=True)
    a=p.parse_args()
    r=run(a)
    raw=json.dumps(r,sort_keys=True,separators=(",",":"),allow_nan=False).encode()+b"\n"
    with a.output.open("xb") as f:
        f.write(raw)
    print("native exact ctime regression succeeded; no market")

if __name__=="__main__":
    main()

"""Owner-trusted Agent JSONL bridge. No entrant policy code runs in the market host."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

VERSION = "marketworld-owner-agent-command-v1"
PROTOCOL = "marketworld-owner-agent-jsonl-v1"
MAX_REPLY = 256 * 1024

def need(ok, label):
    if not ok:
        raise ValueError(label)

def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=True).encode("ascii")

def parse(raw):
    def unique(pairs):
        out = {}
        for key, value in pairs:
            need(key not in out, "duplicate JSON key")
            out[key] = value
        return out
    def bad(_):
        raise ValueError("nonfinite JSON")
    return json.loads(raw, object_pairs_hook=unique, parse_constant=bad)

def checked_path(value):
    need(type(value) is str and 0 < len(value) <= 4096, "invalid command path")
    path = Path(value)
    need(path.is_absolute() and path.is_file(), "existing absolute executable/file required")
    for parent in (path, *path.parents):
        need(not parent.is_symlink() and not getattr(parent.lstat(), "st_file_attributes", 0) & 0x400,
             "reparse command file refused")
    return path

def sha_file(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def validate_manifest(raw):
    need(0 < len(raw) <= MAX_REPLY, "manifest byte limit")
    obj = parse(raw)
    need(type(obj) is dict and set(obj) == {"version", "argv", "files"} and obj["version"] == VERSION,
         "invalid owner Agent manifest fields")
    argv, files = obj["argv"], obj["files"]
    need(type(argv) is list and 1 <= len(argv) <= 64 and
         all(type(a) is str and 0 < len(a) <= 4096 and "\x00" not in a for a in argv),
         "invalid argument vector")
    exe = checked_path(argv[0])
    need(exe.suffix.lower() == ".exe" and type(files) is dict and 1 <= len(files) <= 64 and argv[0] in files,
         "absolute exe and hashed declared files required; batch/shell dispatch is not supported")
    for path, sha in files.items():
        need(type(sha) is str and len(sha) == 64 and sha_file(checked_path(path)) == sha,
             "declared Agent file identity differs")
    return obj

def env_for_agent():
    # No market bearer or expected transport/admission values are handed to
    # the decision process. It receives only entrant-visible JSONL frames.
    return {k:v for k,v in os.environ.items() if not k.upper().startswith("MW_PRODUCT_")
            and not k.upper().startswith("MW_LOCAL_")}

def send(proc, kind, value):
    proc.stdin.write(canonical({"version":PROTOCOL,"kind":kind,"value":value}) + b"\n")
    proc.stdin.flush()

def read_actions(proc, number):
    raw = proc.stdout.readline(MAX_REPLY+1)
    need(0 < len(raw) <= MAX_REPLY and raw.endswith(b"\n"), "missing/oversized/malformed Agent reply")
    obj = parse(raw)
    need(type(obj) is dict and set(obj) == {"version","round","actions"}
         and obj["version"] == PROTOCOL and type(obj["round"]) is int and obj["round"] == number
         and type(obj["actions"]) is list and len(obj["actions"]) <= 16
         and all(type(a) is dict for a in obj["actions"]), "invalid Agent reply for decision round")
    return obj["actions"]

def main():
    # Executed from independently pinned bootstrap with this directory on sys.path.
    from participant_client import exact_file, load_exact, TraceWriter
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("manifest","sdk-adapter","base-sdk","trace","status"):
        p.add_argument("--"+name,type=Path,required=True)
    for name in ("manifest-sha256","sdk-adapter-sha256","base-sdk-sha256"):
        p.add_argument("--"+name,required=True)
    a=p.parse_args()
    obj=validate_manifest(exact_file(a.manifest,a.manifest_sha256))
    adapter=exact_file(a.sdk_adapter,a.sdk_adapter_sha256)
    base=exact_file(a.base_sdk,a.base_sdk_sha256)
    SDK=load_exact("_mw_owner_exact_sdk",adapter,a.sdk_adapter).load_sdk_bytes(base)
    bearer=os.environ.get("MW_PRODUCT_ENTRANT_TOKEN","").encode()
    need(bool(bearer),"missing scoped bearer")
    trace=TraceWriter(a.trace,[bearer])
    proc=None
    completed=0
    ack=False
    phase="source"
    error=None
    code=1
    try:
        with (a.trace.parent/"private-agent-stderr.log").open("xb") as stderr:
            proc=subprocess.Popen(obj["argv"],shell=False,cwd=a.trace.parent,env=env_for_agent(),
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=stderr,close_fds=True)
            def logger(kind,**data):
                trace.write({"kind":kind,**data})
            phase="open"
            with SDK.from_env(logger=logger) as sdk:
                send(proc,"open",sdk.open())
                for n in range(1,181):
                    phase="window"
                    frame=sdk.next_window()
                    send(proc,"window",frame)
                    phase="select"
                    actions=read_actions(proc,n)
                    phase="submit"
                    sdk.submit(actions,reason="owner-agent-command")
                    completed=n
                phase="terminal"
                terminal=sdk.finish()
                ack=terminal["ack"]["status"]=="acknowledged"
                need(ack,"actual terminal ACK absent")
                send(proc,"terminal",terminal)
                proc.stdin.close()
                need(proc.wait(timeout=30)==0,"Agent process failed")
            need(validate_manifest(exact_file(a.manifest,a.manifest_sha256))==obj,"Agent file identity changed")
        phase="complete"
        code=0
    except BaseException as exc:
        error=type(exc).__name__
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill();proc.wait(timeout=5)
        trace.close()
        with a.status.open("xb") as f:
            f.write(canonical({"version":"marketworld-owner-agent-gateway-status-v1",
                "status":"complete" if code==0 else "failed","phase":phase,
                "failure_class":error,"sdk_trace_sha256":trace.sha(),"admitted_decisions":completed,
                "terminal_ack":ack,"agent_exit_code":proc.returncode if proc is not None else None,
                "policy_manifest_sha256":a.manifest_sha256,"selector_verified":False,"ranking_eligible":False}))
    return code

if __name__=="__main__":
    raise SystemExit(main())

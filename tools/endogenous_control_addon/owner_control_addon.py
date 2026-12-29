"""Optional owner-local ControlServer add-on for the delivered Windows product.

This is not installed into the pinned market runtime or existing run registry.
The product runner owns the actual Windows Job, stop/attempt gate and evidence.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import types
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field

RUNNER_SHA = "ad6c63741221a63f1969d69a22205af47ea295b518abe5db75da42e89b67add4"
GATEWAY_SHA = "acdf128ce2c5e971fc6821dc0c4ad3ac5e53fa31abc1a7ef7c50ca3aa1741551"
INDEX_VERSION = "marketworld-owner-control-index-v1"
PREFIX = "/control/endogenous-sessions"
ID = re.compile(r"^[0-9a-f]{32}$")
HASH = re.compile(r"^[0-9a-f]{64}$")
TERMINAL = frozenset({"completed-unranked","stopped-retained","failed-retained",
                      "interrupted-unverified","prepare-failed-retained","prepare-interrupted"})
ACTIVE = frozenset({"preparing","starting","running","independent-replay-running","unowned-active-observation"})
INDEX_FIELDS = {"version","session_id","request_sha256","manifest_sha256","seed","phase",
                "precommit_sha256","activation_sha256"}
INDEX_PHASES = {"preparing","prepared","prepare-failed","prepare-interrupted","start-issued"}

class BridgeError(Exception):
    def __init__(self,code:int,label:str):
        self.code=code
        self.label=label
        super().__init__(label)

def require(ok:object,code:int,label:str)->None:
    if not ok:raise BridgeError(code,label)

def sha(raw:bytes)->str:return hashlib.sha256(raw).hexdigest()

def session_id(request_id:str)->str:
    return sha(b"marketworld-owner-control-request-v1\0"+request_id.encode("utf-8"))[:32]

def local_absolute(path:Path)->bool:
    """A local drive path, not UNC, relative, alternate stream or traversal."""
    return (path.is_absolute() and re.fullmatch(r"[A-Za-z]:",path.drive) is not None
            and ".." not in path.parts and all(":" not in p for p in path.parts[1:]))

def local_disk(path:Path)->bool:
    if sys.platform!="win32" or not local_absolute(path):return False
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(path.anchor)) in (2,3)

def load_exact_runner(package_root:Path):
    require(sys.platform=="win32" and sys.version_info[:3]==(3,12,10)
            and sys.flags.isolated and sys.dont_write_bytecode and sys.flags.optimize==0,
            503,"exact-windows-product-runtime-required")
    require(local_disk(package_root) and package_root.is_dir(),400,"local-product-folder-required")
    runtime=package_root/"endogenous-runtime"/"python.exe"
    require(Path(sys.executable).absolute()==runtime,503,"run-with-exact-product-runtime")
    path=package_root/"endogenous"/"operator_local_product.py"
    for p in (path,*path.parents):
        st=p.lstat()
        require(not p.is_symlink() and not getattr(st,"st_file_attributes",0)&0x400,400,"reparse-product-path-refused")
    raw=path.read_bytes()
    require(sha(raw)==RUNNER_SHA,503,"exact-delivered-runner-required")
    m=types.ModuleType("_mw_owner_control_runner")
    m.__file__=str(path);sys.modules[m.__name__]=m
    exec(compile(raw,str(path),"exec"),m.__dict__)
    h=m.launch_helpers();m.checked_package(h)
    h.check(path.parent/"owner_agent_gateway.py",GATEWAY_SHA)
    return m,h,path

class Prepare(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True,frozen=True)
    request_id:str=Field(min_length=1,max_length=128)
    seed:int=Field(ge=1,lt=2**31)
    manifest_path:str=Field(min_length=1,max_length=4096)

class Activation(BaseModel):
    model_config=ConfigDict(extra="forbid",strict=True,frozen=True)
    precommit_sha256:str=Field(pattern=r"^[0-9a-f]{64}$")
    activation_sha256:str=Field(pattern=r"^[0-9a-f]{64}$")

def new_view(sid:str,state:str,record:dict[str,Any])->dict[str,Any]:
    return {"session_id":sid,"state":state,"scope":"owner-local-accelerated-unranked",
        "actual_decision_budget_seconds":2,"ranking_eligible":False,"score_eligible":False,
        "selector_verified":False,"seed":record["seed"],"precommit_sha256":record["precommit_sha256"],
        "activation_sha256":record["activation_sha256"],"actual_terminal_ack_verified":False,
        "independent_actual_settlement_verified":False,"credential_cleanup_verified":False,
        "progress":None,"result_available":False,"stop_requested":False}

def validate_index(record:dict[str,Any],sid:str)->None:
    require(set(record)==INDEX_FIELDS and record["version"]==INDEX_VERSION and record["session_id"]==sid
            and HASH.fullmatch(record["request_sha256"]) is not None
            and HASH.fullmatch(record["manifest_sha256"]) is not None and type(record["seed"]) is int
            and 1<=record["seed"]<2**31 and record["phase"] in INDEX_PHASES,409,"invalid-owner-session-record")
    prepared=record["phase"] in {"prepared","start-issued"}
    require((prepared and all(type(record[k]) is str and HASH.fullmatch(record[k])
                for k in ("precommit_sha256","activation_sha256")))
            or (not prepared and record["precommit_sha256"] is None and record["activation_sha256"] is None),
            409,"invalid-owner-session-activation")

def validate_activation(record:dict[str,Any],activation:Activation)->None:
    require(record["precommit_sha256"]==activation.precommit_sha256 and
            record["activation_sha256"]==activation.activation_sha256,409,"activation-identity-mismatch")

def classify_safe_state(safe:dict[str,Any],record:dict[str,Any],owned:bool,exit_code:int|None)->str:
    require(safe.get("version")=="marketworld-owner-local-participant-status-v1"
        and safe.get("precommit_sha256")==record["precommit_sha256"]
        and safe.get("activation_sha256")==record["activation_sha256"]
        and safe.get("scope")=="owner-local-trusted-process-not-hostile-sandbox"
        and all(safe.get(k) is False for k in ("ranking_eligible","score_eligible","blind_seed","selector_verified"))
        and safe.get("independent_policy_selection")=="not-verified-arbitrary-owner-agent",409,"owner-safe-status-identity")
    status=safe.get("status")
    if status=="owner-session-independently-replayed-unranked":
        require(safe.get("actual_terminal_ack") is True and safe.get("independent_actual_settlement_verified") is True
            and safe.get("credential_cleanup_verified") is True
            and type(safe.get("independent_result_sha256")) is str and HASH.fullmatch(safe["independent_result_sha256"]),
            409,"incomplete-owner-completion-proof")
        return "completion-proof-pending"
    if status in {"owner-session-stopped-retained","owner-session-failed-retained"}:
        require(safe.get("actual_terminal_ack") is False and safe.get("independent_actual_settlement_verified") is False,
                409,"unexpected-failed-completion-claim")
        if status=="owner-session-stopped-retained":
            require(safe.get("owner_stop_requested") is True,409,"unverified-owner-stop")
            return "stopped-retained"
        return "failed-retained"
    require(status in {"owner-session-running","owner-session-independent-replay-running"},409,"unknown-owner-status")
    if not owned:return "unowned-active-observation"
    if exit_code is not None:return "interrupted-unverified"
    return "running" if status=="owner-session-running" else "independent-replay-running"

class OwnerControl:
    """One trusted local owner; this adapter never owns a second Windows Job."""
    def __init__(self,package_root:Path):
        self.runner,self.h,self.runner_path=load_exact_runner(package_root)
        self.acl=self.runner.acl_helper(self.h)
        self.local=Path(os.environ["LOCALAPPDATA"]).absolute()
        self.index=self.local/"MarketWorld-owner-control-index-v1"
        if not self.index.exists():
            self.runner.make_root(self.h,self.acl,self.index)
        self.sid=self.runner.check_root(self.acl,self.index)
        # Dedicated index lock; existing generic RunRegistry and supervisor lock unchanged.
        from marketworld.control.isolation import WorkspaceLock
        self.index_lock=WorkspaceLock(self.index,reclaim_dead_owner=True)
        self.index_lock.acquire()
        self.lock=threading.RLock()
        self.processes:dict[str,tuple[str,subprocess.Popen[bytes]]]={}
        self.closed=False
    def root(self,sid:str)->Path:
        require(type(sid) is str and ID.fullmatch(sid),404,"owner-session-not-found")
        return self.local/("MarketWorld-owner-control-"+sid)
    def index_path(self,sid:str)->Path:
        self.root(sid)
        return self.index/(sid+".json")
    def protected(self,path:Path,*,max_bytes:int=16<<20,expected:str|None=None)->bytes:
        self.acl.no_reparse(path)
        require(path.is_file(),409,"owner-evidence-not-found")
        require(self.acl.inherited_file_acl_ok(self.acl.read_acl(path,self.sid,file=True),self.sid),409,"owner-evidence-acl-differs")
        before=path.lstat()
        require(0<before.st_size<=max_bytes,409,"owner-evidence-size-invalid")
        raw=path.read_bytes()
        after=path.lstat()
        require((before.st_ino,before.st_size,before.st_mtime_ns)==(after.st_ino,after.st_size,after.st_mtime_ns)
            and len(raw)==before.st_size,409,"owner-evidence-changed")
        if expected is not None:require(sha(raw)==expected,409,"owner-evidence-digest-differs")
        return raw
    def get_record(self,sid:str)->dict[str,Any]:
        p=self.index_path(sid)
        require(p.is_file(),404,"owner-session-not-found")
        record=self.h.parse(self.protected(p,max_bytes=4096))
        validate_index(record,sid)
        return record
    def write_record(self,record:dict[str,Any],*,fresh:bool=False)->None:
        sid=record["session_id"];validate_index(record,sid)
        p=self.index_path(sid)
        if fresh:self.h.record(p,record)
        else:self.h.replace_status(p,record)
    def args(self,record:dict[str,Any])->types.SimpleNamespace:
        return types.SimpleNamespace(session=self.root(record["session_id"]),
            precommit_sha256=record["precommit_sha256"],activation_sha256=record["activation_sha256"])
    def command(self,mode:str,*args:str)->list[str]:
        self.h.check(self.runner_path,RUNNER_SHA)
        self.h.check(self.runner_path.parent/"owner_agent_gateway.py",GATEWAY_SHA)
        return [sys.executable,"-I","-B","-X","utf8",str(self.runner_path),mode,*args]
    def spawn(self,mode:str,*args:str)->subprocess.Popen[bytes]:
        # Deliberately NOT the legacy Supervisor: runner owns its own native Job.
        return subprocess.Popen(self.command(mode,*args),cwd=self.index,env=self.h._clean_env(),
            shell=False,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True)
    def _own_root(self,sid:str)->Path:
        root=self.root(sid)
        require(self.runner.check_root(self.acl,root)==self.sid,409,"owner-session-acl-differs")
        return root
    def _bind_preparation(self,record:dict[str,Any])->dict[str,Any]:
        root=self._own_root(record["session_id"])
        pre_raw=self.protected(root/"private-precommit.json",max_bytes=16384)
        seal_raw=self.protected(root/"private-activation-seal.json",max_bytes=16384)
        pre=self.h.parse(pre_raw)
        seal=self.h.parse(seal_raw)
        require(pre["policy_sha256"]==record["manifest_sha256"] and seal["precommit_sha256"]==sha(pre_raw),
                409,"prepared-owner-manifest-or-seal-differs")
        prepared={**record,"phase":"prepared","precommit_sha256":sha(pre_raw),"activation_sha256":sha(seal_raw)}
        # Same exact runner verifier of installed source/runtime, inputs and admission.
        self.runner.load(self.args(prepared),self.h)
        require(not (root/"private-attempt.json").exists() and not (root/"operator").exists(),
                409,"preparation-created-market-or-attempt")
        self.write_record(prepared)
        return prepared
    def _prepared_refresh(self,record:dict[str,Any])->dict[str,Any]:
        sid=record["session_id"]
        if record["phase"]!="preparing":return record
        known=self.processes.get(sid)
        if known is None:
            # Never re-run or assume a server-crash preparation is complete.
            record={**record,"phase":"prepare-interrupted"};self.write_record(record);return record
        mode,p=known
        if p.poll() is None:return record
        del self.processes[sid]
        try:
            require(mode=="prepare" and p.returncode==0,409,"owner-preparation-process-failed")
            return self._bind_preparation(record)
        except Exception:
            record={**record,"phase":"prepare-failed"};self.write_record(record);return record
    def _ids(self)->list[str]:
        out=[]
        for p in self.index.iterdir():
            if p.suffix==".json" and ID.fullmatch(p.stem):out.append(p.stem)
        require(len(out)<=1000,503,"owner-control-index-limit")
        return sorted(out)
    def _idle(self,except_sid:str|None=None)->None:
        # A previous start issued without confirmed terminal evidence is not
        # silently re-adopted or overlapped. Request a stop or reconcile locally.
        for sid in self._ids():
            if sid==except_sid:continue
            record=self._prepared_refresh(self.get_record(sid))
            if record["phase"]=="preparing":raise BridgeError(409,"owner-session-busy")
            if record["phase"]=="start-issued":
                view=self._view(record)
                require(view["state"] in {"completed-unranked","stopped-retained","failed-retained"}
                        and view["credential_cleanup_verified"],409,"prior-owner-attempt-not-confirmed-terminal")
    def prepare(self,payload:Prepare)->dict[str,Any]:
        with self.lock:
            require(not self.closed,503,"owner-control-stopping")
            sid=session_id(payload.request_id)
            record_path=self.index_path(sid)
            require(not record_path.exists() and not self.root(sid).exists(),409,"duplicate-owner-request")
            self._idle()
            path=Path(payload.manifest_path)
            require(local_disk(path) and path.is_file(),400,"local-owner-manifest-file-required")
            self.acl.no_reparse(path)
            # Snapshot the authorized manifest bytes under owner-only ACL.
            manifest=self.runner.manifest_bytes(self.h,path)
            snapshot=self.index/(sid+".manifest.json")
            self.h.write(snapshot,manifest)
            record={"version":INDEX_VERSION,"session_id":sid,"request_sha256":sha(payload.request_id.encode("utf-8")),
                "manifest_sha256":sha(manifest),"seed":payload.seed,"phase":"preparing",
                "precommit_sha256":None,"activation_sha256":None}
            self.write_record(record,fresh=True)
            try:
                process=self.spawn("prepare","--session",str(self.root(sid)),"--seed",str(payload.seed),
                    "--policy-manifest",str(snapshot))
                self.processes[sid]=("prepare",process)
            except Exception:
                self.write_record({**record,"phase":"prepare-failed"})
                raise BridgeError(409,"owner-prepare-spawn-failed") from None
            return new_view(sid,"preparing",record)
    def start(self,sid:str,activation:Activation)->dict[str,Any]:
        with self.lock:
            require(not self.closed,503,"owner-control-stopping")
            record=self._prepared_refresh(self.get_record(sid))
            require(record["phase"]=="prepared",409,"owner-session-not-freshly-prepared")
            validate_activation(record,activation);self._idle(except_sid=sid)
            root=self._own_root(sid)
            # No restart/recovery of a launched session, even after crash.
            self.runner.load(self.args(record),self.h)
            require(not (root/"private-attempt.json").exists() and not (root/"operator").exists(),409,"owner-attempt-already-exists")
            issued={**record,"phase":"start-issued"}
            self.write_record(issued)
            try:
                p=self.spawn("run",*self.runner.child_args(self.args(issued)))
                self.processes[sid]=("run",p)
            except Exception:
                # start-issued is intentionally durable, never retry after an ambiguous launch.
                raise BridgeError(409,"owner-start-spawn-failed-retained") from None
            return new_view(sid,"starting",issued)
    def _progress(self,root:Path,pre:dict[str,Any])->dict[str,Any]|None:
        _,progress=self.h._protected_record(root/"private-operator-progress.json",self.acl,self.sid,
            lambda r:self.h._operator_progress_diagnostic(r,pre["admission_commitment"]))
        return progress
    def _safe_and_pre(self,record:dict[str,Any])->tuple[Path,dict[str,Any],dict[str,Any]|None]:
        root=self._own_root(record["session_id"])
        pre=self.h.parse(self.protected(root/"private-precommit.json",expected=record["precommit_sha256"]))
        self.protected(root/"private-activation-seal.json",expected=record["activation_sha256"])
        require(pre["policy_sha256"]==record["manifest_sha256"],409,"owner-manifest-identity-differs")
        state,safe=self.h._protected_record(root/"safe-local-product-status.json",self.acl,self.sid,lambda r:r)
        require(state!="invalid-or-unreadable",409,"invalid-owner-safe-status")
        if safe is not None:
            attempt=self.h.parse(self.protected(root/"private-attempt.json",max_bytes=4096))
            require(attempt=={"precommit_sha256":record["precommit_sha256"],
                "activation_sha256":record["activation_sha256"],"ranking_eligible":False},
                409,"owner-attempt-identity-differs")
        return root,pre,safe
    def _verified_result(self,record,root,pre,safe)->dict[str,Any]:
        require(self.runner.gate_decision(self.args(record),self.h,root,self.acl,self.sid)=="complete"
                and not any((root/n).exists() for n in ("private-session.json","private-session.json.tmp")),
                409,"owner-completion-gate-or-cleanup-differs")
        inv_raw=self.protected(root/"private-local-external-inventory.json",max_bytes=1<<20)
        iv=self.h.parse(inv_raw)
        require(iv["precommit_sha256"]==record["precommit_sha256"]
                and iv["actual_host_exit_code"]==0 and iv["actual_participant_exit_code"]==0,
                409,"owner-retained-inventory-identity-differs")
        raw=self.protected(root/"safe-independent-local-result.json",max_bytes=1<<20,
            expected=safe["independent_result_sha256"])
        # Exact already-independent primary proof, not merely process exit.
        return self.h.verify_safe_result(raw,pre,record["precommit_sha256"],iv,sha(inv_raw))
    def _view(self,record)->dict[str,Any]:
        sid=record["session_id"]
        record=self._prepared_refresh(record)
        if record["phase"]!="start-issued":
            states={"preparing":"preparing","prepared":"prepared","prepare-failed":"prepare-failed-retained",
                    "prepare-interrupted":"prepare-interrupted"}
            return new_view(sid,states[record["phase"]],record)
        root,pre,safe=self._safe_and_pre(record)
        known=self.processes.get(sid)
        owned=known is not None and known[0]=="run"
        code=known[1].poll() if owned else None
        if safe is None:
            state="starting" if owned and code is None else "interrupted-unverified"
            return new_view(sid,state,record)
        state=classify_safe_state(safe,record,owned,code)
        view=new_view(sid,state,record)
        view["progress"]=self._progress(root,pre)
        view["credential_cleanup_verified"]=(safe.get("credential_cleanup_verified") is True and
            not any((root/n).exists() for n in ("private-session.json","private-session.json.tmp")))
        view["stop_requested"]=(self.runner.gate_decision(self.args(record),self.h,root,self.acl,self.sid)=="stop")
        if state=="completion-proof-pending":
            proof=self._verified_result(record,root,pre,safe)
            view.update(state="completed-unranked",actual_terminal_ack_verified=proof["actual_terminal_ack"],
                independent_actual_settlement_verified=True,result_available=True,
                independent_result_sha256=safe["independent_result_sha256"])
        if view["state"]=="stopped-retained":
            require(view["stop_requested"] and view["credential_cleanup_verified"],409,"owner-stop-cleanup-unverified")
        if state in TERMINAL or state=="completion-proof-pending":
            if code is not None:self.processes.pop(sid,None)
        return view
    def status(self,sid:str)->dict[str,Any]:
        with self.lock:return self._view(self.get_record(sid))
    def list(self)->list[dict[str,Any]]:
        with self.lock:return [self._view(self.get_record(sid)) for sid in self._ids()]
    def result(self,sid:str)->dict[str,Any]:
        with self.lock:
            record=self.get_record(sid)
            require(record["phase"]=="start-issued",409,"verified-owner-result-not-available")
            root,pre,safe=self._safe_and_pre(record)
            require(safe is not None and classify_safe_state(safe,record,False,None)=="completion-proof-pending",
                    409,"verified-owner-result-not-available")
            return self._verified_result(record,root,pre,safe)
    def stop(self,sid:str,activation:Activation)->dict[str,Any]:
        with self.lock:
            record=self.get_record(sid)
            require(record["phase"]=="start-issued",409,"owner-attempt-not-started")
            validate_activation(record,activation)
            view=self._view(record)
            if view["state"] in {"completed-unranked","stopped-retained","failed-retained"}:return view
            require(view["state"] in {"running","independent-replay-running","unowned-active-observation"},
                    409,"owner-attempt-not-yet-stoppable-or-unverified")
            # Fixed runner's native protected stop/complete arbitration only.
            p=self.spawn("request-stop",*self.runner.child_args(self.args(record)))
            try:code=p.wait(timeout=45)
            except subprocess.TimeoutExpired:
                p.terminate();p.wait(timeout=10);raise BridgeError(409,"owner-stop-request-unconfirmed") from None
            require(code==0,409,"owner-stop-request-unconfirmed")
            return self._view(record)
    def shutdown(self)->None:
        with self.lock:
            self.closed=True
            active=list(self.processes.items())
        for sid,(mode,proc) in active:
            if proc.poll() is not None:continue
            try:
                if mode=="prepare":
                    # Preparation creates no exchange or market database.
                    proc.terminate();proc.wait(timeout=15)
                    with self.lock:
                        record=self.get_record(sid)
                        self.write_record({**record,"phase":"prepare-interrupted"})
                    continue
                deadline=time.monotonic()+75
                while proc.poll() is None and time.monotonic()<deadline:
                    try:
                        r=self.get_record(sid)
                        self.stop(sid,Activation(precommit_sha256=r["precommit_sha256"],
                            activation_sha256=r["activation_sha256"]))
                        break
                    except (BridgeError,ValueError,OSError):time.sleep(.5)
                # If not confirmed, do not hard-kill the runner and bypass its
                # own native cleanup. It remains bounded by its Job/wall limits.
                if proc.poll() is None:
                    try:proc.wait(timeout=30)
                    except subprocess.TimeoutExpired:pass
            except Exception:pass
        self.index_lock.release()

class OwnerRoute(APIRoute):
    """Do not echo malformed owner manifest paths or other request values."""
    def get_route_handler(self):
        handler=super().get_route_handler()
        async def redacted(request):
            try:return await handler(request)
            except RequestValidationError:
                return JSONResponse({"detail":"invalid-owner-request"},status_code=422,
                    headers={"Cache-Control":"no-store"})
            except HTTPException as exc:
                return JSONResponse({"detail":exc.detail},status_code=exc.status_code,
                    headers={**(exc.headers or {}),"Cache-Control":"no-store"})
        return redacted

def build_owner_router(bridge,token:str)->APIRouter:
    from marketworld.control.api import MIN_OPERATOR_TOKEN_LENGTH,operator_guard
    require(len(token)>=MIN_OPERATOR_TOKEN_LENGTH and token.isascii() and all(33<=ord(c)<=126 for c in token),
            503,"operator-bearer-required")
    def loopback_only(request:Request):
        if request.client is None or request.client.host!="127.0.0.1":
            raise HTTPException(status_code=403,detail="local-loopback-only")
    router=APIRouter(prefix=PREFIX,tags=["owner-endogenous"],
        dependencies=[Depends(loopback_only),Depends(operator_guard(token))],route_class=OwnerRoute)
    def call(fn,*args):
        try:return fn(*args)
        except BridgeError as exc:raise HTTPException(status_code=exc.code,detail=exc.label) from None
        except Exception:raise HTTPException(status_code=409,detail="owner-proof-or-operation-rejected") from None
    def no_store(response:Response):response.headers["Cache-Control"]="no-store"
    @router.get("")
    def list_sessions(response:Response):
        no_store(response);return call(bridge.list)
    @router.post("",status_code=202)
    def prepare(payload:Prepare,response:Response):
        no_store(response);return call(bridge.prepare,payload)
    @router.get("/{sid}")
    def status(sid:str,response:Response):
        no_store(response);return call(bridge.status,sid)
    @router.post("/{sid}/start",status_code=202)
    def start(sid:str,payload:Activation,response:Response):
        no_store(response);return call(bridge.start,sid,payload)
    @router.post("/{sid}/stop",status_code=202)
    def stop(sid:str,payload:Activation,response:Response):
        no_store(response);return call(bridge.stop,sid,payload)
    @router.get("/{sid}/artifacts")
    def artifacts(sid:str,response:Response):
        no_store(response);v=call(bridge.status,sid)
        return {"session_id":sid,"status":PREFIX+"/"+sid,
                "verified_result":PREFIX+"/"+sid+"/result" if v["result_available"] else None}
    @router.get("/{sid}/result")
    def result(sid:str,response:Response):
        no_store(response);return call(bridge.result,sid)
    return router

def extend_app(app:FastAPI,bridge,token:str)->FastAPI:
    original=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(a):
        async with original(a):
            try:yield
            finally:await asyncio.to_thread(bridge.shutdown)
    app.router.lifespan_context=lifespan
    app.include_router(build_owner_router(bridge,token))
    return app

def main()->int:
    from marketworld.control.api import control_app
    from marketworld.control.registry import RunRegistry
    from marketworld.control.worker import Supervisor
    from marketworld.control.cli import _serve_control_app,_worker_spec
    from marketworld.control.isolation import WorkspaceLock
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package-root",type=Path,required=True)
    parser.add_argument("--control-root",type=Path,required=True)
    parser.add_argument("--port",type=int,default=8766)
    parser.add_argument("--supervise",action="store_true")
    parser.add_argument("--max-parallel",type=int,choices=range(1,9),default=1)
    a=parser.parse_args()
    token=os.environ.get("MARKETWORLD_CONTROL_TOKEN","")
    try:
        require(local_disk(a.control_root) and 1<=a.port<=65535,400,"local-control-root-and-port-required")
        require(len(token)>=16 and token.isascii() and all(33<=ord(c)<=126 for c in token),400,"operator-token-required")
        bridge=OwnerControl(a.package_root)
        try:
            bridge.acl.no_reparse(a.control_root)
            with RunRegistry(a.control_root) as registry:
                if a.supervise:
                    with WorkspaceLock(a.control_root,reclaim_dead_owner=True):
                        registry.recover(stale_after_seconds=300.0)
                        supervisor=Supervisor(registry,spec_for=_worker_spec(None),max_parallel=a.max_parallel)
                        _serve_control_app(extend_app(control_app(registry,token=token,supervisor=supervisor),bridge,token),a.port)
                else:
                    registry.recover(stale_after_seconds=300.0)
                    _serve_control_app(extend_app(control_app(registry,token=token),bridge,token),a.port)
        finally:
            if not bridge.closed:bridge.shutdown()
        return 0
    except Exception as exc:
        # No path, payload, manifest, token or private exception body.
        print("owner control add-on failed:",type(exc).__name__,file=sys.stderr,flush=True)
        return 1

if __name__=="__main__":raise SystemExit(main())

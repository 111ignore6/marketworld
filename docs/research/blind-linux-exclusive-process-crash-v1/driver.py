"""Linux real disposable filesystem diagnostic, fictional typed roster only.

Invoke with verified exact combined source tree root; does not instantiate a
real cohort, material burn store, private seed, generator, market or DB.
Actual journal constructor is intentionally bypassed; original reserve/snapshot/
claim/seal methods and real original exclusive filesystem writer are used.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import sys
import tempfile
import time

SOURCE_COMMIT="3c957954f161088ff759214ed07c674510b982af"
CENSUS_SOURCE_SHA="834c79a7054640f57c451070564c0f20a751addc22f0b1e0b5fa4330670413a2"
FIXTURE_SHA="60702b7470de2c6ce2b667aeac0308bd64b71fee0aae70837250833500508026"

def sha(b):return hashlib.sha256(b).hexdigest()
def require(ok,msg):
    if not ok:raise AssertionError(msg)

def no_write_reject(fn,accepted,label):
    try:fn()
    except accepted as e:
        # ValueError messages in actual source are fixed diagnostic strings.
        # Avoid reporting filesystem exception path or synthetic root names.
        return {"label":label,"exception_type":type(e).__name__,
                "detail":str(e) if type(e) is ValueError else None}
    raise AssertionError("unexpected acceptance: "+label)

def race_real_exclusive(cc,make_journal,operation,target):
    """Two distinct processes, each exact original operation, same target.
    Synchronize at the call boundary only; call actual original xb/fsync
    unmodified. Successful writer self-SIGKILLs before operation returns."""
    real=cc._exclusive
    ready_r,ready_w=os.pipe();go_r,go_w=os.pipe()
    spawned=[];statuses={};deadline=time.monotonic()+15
    try:
        for _ in range(2):
            child=os.fork()
            if child==0:
                os.close(ready_r);os.close(go_w)
                def crash_after_real_fsync(path,raw):
                    require(path==target,"unexpected target at actual write boundary")
                    os.write(ready_w,b"r")
                    require(os.read(go_r,1)==b"g","race release absent")
                    real(path,raw)
                    # Real exclusive file write + flush + os.fsync completed
                    # before self-SIGKILL. No fake return or acknowledged call.
                    os.kill(os.getpid(),signal.SIGKILL)
                    os._exit(99)
                cc._exclusive=crash_after_real_fsync
                try:operation(make_journal())
                except FileExistsError:os._exit(74)
                except BaseException:os._exit(90)
                os._exit(91)
            spawned.append(child)
        os.close(ready_w);ready_w=None;os.close(go_r);go_r=None
        count=0
        while count<2:
            remaining=deadline-time.monotonic();require(remaining>0,"children did not both reach actual write")
            readable,_,_=select.select([ready_r],[],[],remaining)
            require(bool(readable),"actual write race timeout")
            b=os.read(ready_r,2-count);require(bool(b),"child exited before write boundary")
            count+=len(b)
        os.write(go_w,b"gg");os.close(go_w);go_w=None
        while len(statuses)<2:
            for child in spawned:
                if child in statuses:continue
                pid,status=os.waitpid(child,os.WNOHANG)
                if pid:statuses[pid]=os.waitstatus_to_exitcode(status)
            require(time.monotonic()<deadline,"child did not settle after release")
            time.sleep(.005)
        require(sorted(statuses.values())==[-signal.SIGKILL,74],"actual exclusive one winner/one EEXIST failed")
        actual=target.read_bytes();require(bool(actual),"retained exclusive file empty")
        return {"children_reached_actual_write":count,"statuses_sorted":sorted(statuses.values()),
                "crashed_writer_pid":next(k for k,v in statuses.items() if v==-signal.SIGKILL),
                "retained_sha256":sha(actual),"retained_bytes":len(actual)},actual
    finally:
        for fd in (ready_r,ready_w,go_r,go_w):
            if fd is not None:
                try:os.close(fd)
                except OSError:pass
        for child in spawned:
            if child not in statuses:
                try:
                    pid,_=os.waitpid(child,os.WNOHANG)
                    if not pid:
                        os.kill(child,signal.SIGKILL);os.waitpid(child,0)
                except ProcessLookupError:pass
                except ChildProcessError:pass

def main(source_root):
    src=source_root/"src";fixture=source_root/"tools/blind_cohort_census/check_prelaunch_contract.py"
    census_path=src/"marketworld/scenarios/blind_cohort_census.py"
    require(sha(census_path.read_bytes())==CENSUS_SOURCE_SHA,"census source SHA differs")
    fixture_raw=fixture.read_bytes()
    require(sha(fixture_raw)==FIXTURE_SHA,"typed fixture source SHA differs")
    sys.path.insert(0,str(src))
    import marketworld.scenarios.blind_cohort_census as cc
    require(Path(cc.__file__).resolve()==census_path.resolve(),"not exact actual source import")
    # Only the exact published fictional typed roster setup, ending BEFORE
    # the pure replay tests, fixed seed example, and emulated claim probe.
    prefix,sep,_=fixture_raw.decode().partition("\ndef payload(r):")
    require(bool(sep),"fixture exact setup boundary absent")
    ns={"__name__":"fixture_roster_only"};exec(compile(prefix,str(fixture),"exec"),ns)
    roster=ns["roster"];h=ns["h"];arm="seed-01:H"
    require(type(roster) is cc.BlindCohortRosterV1,"actual typed fictional roster")
    require(len(roster.record()["expected_arms"])==40,"fixture roster count")
    result={"version":"marketworld-linux-real-exclusive-process-crash-fixture-v1",
            "source_commit":SOURCE_COMMIT,"census_source_sha256":CENSUS_SOURCE_SHA,
            "synthetic_typed_roster_fixture_sha256":FIXTURE_SHA,"os":sys.platform,
            "python":list(sys.version_info[:3]),"no_market_or_seed":True,
            "global_constructor_reservation_bypassed":True,
            "power_loss_directory_fsync_or_external_custody_proved":False}
    with tempfile.TemporaryDirectory(prefix="mw-fictional-census-exclusive-",dir="/tmp") as temp:
        box=Path(temp);root=box/"journal";root.mkdir(mode=0o700)
        events=root/"events";events.mkdir(mode=0o700)
        claims=root/"host-entry-claims";claims.mkdir(mode=0o700)
        output=box/"fictional-arm-output-not-created"
        burn=h("fictional per-lane burn receipt");raw_burn=h("fictional global material burn receipt")
        def journal():
            # Actual class and methods, only bypass global constructor that
            # would require private material and nominal generator.
            j=object.__new__(cc.BlindCohortJournalV1);j.root=root;j.roster=roster
            j.reservation_sha256=burn;j.raw_material_reservation_sha256=raw_burn
            return j
        def make_intent(arm_id,head):
            row=roster.row(arm_id)
            return {"version":cc.ATTEMPT_VERSION,"roster_sha256":roster.expected_sha256,
                "burn_reservation_sha256":burn,"raw_material_reservation_sha256":raw_burn,
                "previous_census_head_sha256":head,"arm_id":arm_id,
                **{k:row[k] for k in ("execution_sha256","client_binding_sha256","admission_commitment")},
                "private_artifact_root_sha256":cc._census_path_commitment(output),
                "supervisor_artifact_sha256":h("fictional supervisor carrier")}
        intent=make_intent(arm,cc.ZERO_HEAD);intent_raw=cc.canonical(intent);intent_sha=cc.digest(intent_raw)
        actual_event=events/"000001.json"
        res,event_raw=race_real_exclusive(cc,journal,
            lambda j:j.reserve_attempt(cc.ZERO_HEAD,intent_raw,intent_sha),actual_event)
        result["reserve_attempt_race"]=res
        require(actual_event.read_bytes()==event_raw and len(list(events.iterdir()))==1,"event record replaced or extra")
        result["stale_head_after_crashed_reservation"]=no_write_reject(
            lambda:journal().snapshot(cc.ZERO_HEAD),(ValueError,RuntimeError),"stale external pre-attempt head")
        # Synthetic continuation ONLY: explicitly choose retained exact event
        # hash as external fixture anchor; actual external owner/authority
        # acknowledgement is not simulated or claimed.
        head=cc.digest(event_raw)
        state=journal().snapshot(head)
        require(state.attempts=={arm:(intent,intent_sha)} and not state.launches and not state.verified,
                "actual replayed reserved-not-launched state differs")
        result["explicit_fixture_anchor"]={"event_sha256":head,"actual_attempt_sha256":intent_sha,
               "reserved_arms":len(state.attempts),"launched_arms":len(state.launches)}
        claim_file=claims/"seed-01-H.json"
        claim,claim_raw=race_real_exclusive(cc,journal,
            lambda j:j.claim_host_entry(head,arm_id=arm,attempt_intent_sha256=intent_sha,output=output),claim_file)
        result["host_entry_claim_race"]=claim
        value=json.loads(claim_raw)
        expected={"version":"bound-blind-one-use-host-entry-claim-v1",
                  "roster_sha256":roster.expected_sha256,"arm_id":arm,
                  "attempt_intent_sha256":intent_sha,"externally_anchored_attempt_head":head,
                  "private_artifact_root_sha256":intent["private_artifact_root_sha256"],
                  "host_pid":claim["crashed_writer_pid"]}
        require(value==expected and cc.canonical(value)==claim_raw,"actual retained claim identity/PID")
        # New, independent process with original writer (no hook), retry the
        # actual host entry on unchanged rooted file. It must fail by EEXIST.
        pid=os.fork()
        if pid==0:
            try:journal().claim_host_entry(head,arm_id=arm,attempt_intent_sha256=intent_sha,output=output)
            except FileExistsError:os._exit(74)
            except BaseException:os._exit(90)
            os._exit(91)
        _,status=os.waitpid(pid,0);got=os.waitstatus_to_exitcode(status)
        require(got==74,"fresh process host retry did not reject")
        result["fresh_process_retry"]={"exit":got,"exception_type":"FileExistsError"}
        den=[]
        den.append(no_write_reject(lambda:journal().claim_host_entry(cc.ZERO_HEAD,arm_id=arm,
                   attempt_intent_sha256=intent_sha,output=output),(ValueError,RuntimeError),"stale external head host entry"))
        for aid in (arm,"seed-01:H0"):
            next_intent=cc.canonical(make_intent(aid,head))
            den.append(no_write_reject(lambda:journal().reserve_attempt(head,next_intent,cc.digest(next_intent)),
                   (ValueError,RuntimeError),"reserve same outstanding arm" if aid==arm else "reserve sibling while outstanding"))
        den.append(no_write_reject(lambda:journal().seal(head),(ValueError,RuntimeError),"seal incomplete attempted arm"))
        result["readback_replay_rejects"]=den
        require(actual_event.read_bytes()==event_raw and claim_file.read_bytes()==claim_raw
             and len(list(events.iterdir()))==len(list(claims.iterdir()))==1 and not output.exists(),
             "attempt/claim changed, invented launch or created output")
        require(journal().snapshot(head).attempts==state.attempts and not journal().snapshot(head).launches,
                "final real immutable replay differs")
        result["exact_retained_records_unchanged"]=True
        result["fictional_output_created"]=False
    require(not box.exists(),"disposable fixture not cleaned")
    result["temporary_fixture_removed"]=True
    print(json.dumps(result,sort_keys=True,separators=(",",":")))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--source-root",type=Path,required=True)
    main(p.parse_args().source_root.absolute())

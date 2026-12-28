"""Public seed-42 actual source engineering sealed-world adoption after kill."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from contextlib import closing
import sqlite3

from marketworld.scenarios.research_edition_contract import resolve_profile
from marketworld.scenarios.run_unified_research import run_unified_research
from marketworld.scenarios.unified_research_profiles import profile_version_proof
from marketworld.evaluation.unified_research_scoring import (
    unified_artifact_commitment, verify_unified_edition,
)

PLAN=resolve_profile("canonical-normal-v2", seed=42)
REPO=Path(__file__).resolve().parent.parent

def raw(x):
    return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def sha(x):
    return hashlib.sha256(x).hexdigest()

def worker(root):
    cmd=[sys.executable,"-I","-S","-B",str(REPO/"examples/entrants/economic_baseline.py"),
         "--strategy","cash","--policy-seed","0"]
    run_unified_research(PLAN,root/"world",cmd)
    commitment=unified_artifact_commitment(root/"world",PLAN.profile)
    with (root/"seal.json").open("xb") as f:
        f.write(raw(commitment))
        f.flush()
        os.fsync(f.fileno())
    print(sha(raw(commitment)),flush=True)
    time.sleep(600)

def verify(root, held):
    payload=(root/"seal.json").read_bytes()
    if sha(payload)!=held:
        raise ValueError("externally held seal differs")
    frozen=json.loads(payload)
    proof=verify_unified_edition(root/"world",PLAN,frozen,version_proof=profile_version_proof(PLAN))
    if not proof["provenance"]["ledger_and_tape_replayed"] or proof["ranking_eligible"]:
        raise ValueError("actual replay fails")
    return {"seal_sha256":held,"proof_sha256":sha(raw(proof)),
            "durable_actions":proof["provenance"]["durable_action_count"],
            "trades":proof["provenance"]["complete_tape_trade_count"],
            "periods":proof["research_report"]["marked_curve_diagnostic"]["period_count"],
            "database_bytes":(root/"world"/"market.sqlite3").stat().st_size,
            "rank":False}

def orchestrate(root):
    root.mkdir(exist_ok=False,mode=0o700)
    dbpath=root/"receipt.sqlite3"
    with closing(sqlite3.connect(dbpath)) as db,db:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("CREATE TABLE arm(state TEXT NOT NULL,receipt BLOB)")
        db.execute("INSERT INTO arm VALUES('running',NULL)")
    child=subprocess.Popen([sys.executable,__file__,"worker",str(root)],stdout=subprocess.PIPE,text=True)
    try:
        held=child.stdout.readline().strip()
        if len(held)!=64:
            raise RuntimeError("no completed sealed commitment")
        child.kill()
        child.wait(timeout=10)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        child.stdout.close()
    # Held digest is retained by surviving operator, not taken from disk after kill.
    # Reopen journal; only complete independently reproduced sealed evidence is adopted.
    result=verify(root,held)
    with closing(sqlite3.connect(dbpath)) as db,db:
        if db.execute("SELECT state,receipt FROM arm").fetchall()!=[("running",None)]:
            raise ValueError("unexpected state")
        db.execute("UPDATE arm SET state='completed',receipt=?",(raw(result),))
    again=verify(root,held)
    if again!=result:
        raise ValueError("independent repeat differs")
    try:
        verify(root,"0"*64)
    except ValueError:
        pass
    else:
        raise ValueError("invalid commitment admitted")
    print(json.dumps({**result,"killed_postseal_prereceipt":True,
                      "repeat_verified":True,"bad_external_commitment_rejected":True}))

if __name__=="__main__":
    (worker if sys.argv[1]=="worker" else orchestrate)(Path(sys.argv[2]).resolve())

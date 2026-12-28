"""Public known-seed process-crash prototype. Not an actual tournament runner."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from contextlib import contextmanager, closing

SOURCE = "f516b1805401a6e2ae4f43676f887b4afdbdd415"
PLAN = {"source": SOURCE, "schema": "public-dummy-crash-v1",
        "arms": [{"id": f"a{i}", "known_seed": 42+i} for i in range(4)]}


def raw(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(v):
    return hashlib.sha256(v).hexdigest()


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def receipt(arm):
    # Dummy deterministic "artifact", not economic evidence.
    return raw({"arm": arm["id"], "manifest": sha(raw(PLAN)),
                "artifact": sha(raw({"seed": arm["known_seed"], "dummy": True}))})


@contextmanager
def exclusive(root):
    p = root / "operator.lock"
    with p.open("a+b") as f:
        f.seek(0, 2)
        if not f.tell():
            f.write(b"0")
            f.flush()
        f.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def open_db(root):
    db = sqlite3.connect(root / "journal.sqlite3", timeout=5)
    db.execute("PRAGMA journal_mode=DELETE")
    db.execute("PRAGMA synchronous=FULL")
    return db


def init(root):
    root.mkdir(mode=0o700, exist_ok=False)
    with (root / "manifest.json").open("xb") as f:
        f.write(raw(PLAN))
        f.flush()
        os.fsync(f.fileno())
    with closing(open_db(root)) as db, db:
        db.execute("CREATE TABLE arm(id TEXT PRIMARY KEY,state TEXT NOT NULL,receipt BLOB,digest TEXT)")
        db.execute("CREATE TABLE meta(commitment TEXT NOT NULL)")
        db.execute("INSERT INTO meta VALUES(?)", (sha(raw(PLAN)),))
        db.executemany("INSERT INTO arm VALUES(?,'pending',NULL,NULL)",
                       [(a["id"],) for a in PLAN["arms"]])


def verify(root, db):
    require((root / "manifest.json").read_bytes() == raw(PLAN), "manifest differs")
    require(db.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "SQLite corrupt")
    require(db.execute("SELECT commitment FROM meta").fetchall() == [(sha(raw(PLAN)),)],
            "commitment differs")
    rows = db.execute("SELECT id,state,receipt,digest FROM arm ORDER BY id").fetchall()
    require([r[0] for r in rows] == [a["id"] for a in PLAN["arms"]], "arm set differs")
    for arm, (_, state, payload, digest) in zip(PLAN["arms"], rows, strict=True):
        require(state in ("pending", "running", "completed", "interrupted"), "unknown state")
        if state == "completed":
            require(payload == receipt(arm) and digest == sha(payload), "invalid receipt")
        else:
            require(payload is None and digest is None, "partial or mismatched receipt")
    return rows


def checkpoint(rows):
    return sha(raw({"manifest": sha(raw(PLAN)), "states": [
        {"id": i, "state": s, "receipt_sha256": d} for i,s,_,d in rows]}))


def run(root, stop, expected_checkpoint=None):
    with exclusive(root), closing(open_db(root)) as db:
        rows = verify(root, db)
        if expected_checkpoint is not None:
            require(checkpoint(rows) == expected_checkpoint, "external checkpoint differs")
        # Claim committed before any work; ambiguous in-flight attempts remain
        # interrupted, cannot be rerun, even if process died before first action.
        with db:
            db.execute("UPDATE arm SET state='interrupted' WHERE state='running'")
        for arm, (_, state, _, _) in zip(PLAN["arms"], rows, strict=True):
            if state != "pending":
                continue
            with db:
                require(db.execute("UPDATE arm SET state='running' WHERE id=? AND state='pending'",
                                   (arm["id"],)).rowcount == 1, "claim lost")
            if stop == arm["id"] + ":claim":
                print("FAULT_READY", flush=True)
                time.sleep(60)
            payload = receipt(arm)
            # Terminal receipt and status share one fully synchronous transaction.
            with db:
                require(db.execute("UPDATE arm SET state='completed',receipt=?,digest=? "
                                   "WHERE id=? AND state='running'",
                                   (payload,sha(payload),arm["id"])).rowcount == 1, "finish lost")
                if stop == arm["id"] + ":uncommitted":
                    print("FAULT_READY", flush=True)
                    time.sleep(60)
            if stop == arm["id"] + ":committed":
                print("FAULT_READY", flush=True)
                time.sleep(60)
        return [{"id": i,"state": s} for i,s,_,_ in verify(root, db)]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["init","run","inspect","checkpoint"])
    p.add_argument("root", type=Path)
    p.add_argument("--fault-ready", default="")
    p.add_argument("--expected-checkpoint")
    a = p.parse_args()
    if a.action == "init":
        init(a.root)
    elif a.action == "run":
        print(json.dumps(run(a.root,a.fault_ready,a.expected_checkpoint)))
    else:
        with exclusive(a.root), closing(open_db(a.root)) as db:
            rows=verify(a.root,db)
            print(json.dumps(checkpoint(rows) if a.action=="checkpoint" else
                             [{"id":i,"state":s} for i,s,_,_ in rows]))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        print("RECOVERY_REJECTED",file=sys.stderr)
        raise SystemExit(1) from None

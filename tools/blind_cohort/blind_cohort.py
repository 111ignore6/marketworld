"""Research-only arm capability and durable two-phase cohort reveal barrier.

No automatic launch, no official score, no assertion of OS isolation.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Awaitable, Callable, Mapping
from contextlib import closing, contextmanager
from pathlib import Path
from secrets import compare_digest
from typing import Any, Iterator

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

from marketworld.scenarios.blind_operator_plan import canonical_reveal, validate
from marketworld.scenarios.paced_http_product import ProductPacedSessionBridge

VERSION = "blind-cohort-research-v1"
ENTRANT_ROUTES = frozenset({
    ("GET", "/contract"), ("GET", "/history"), ("GET", "/market-feed"),
    ("GET", "/public"), ("GET", "/status"), ("GET", "/window"),
    ("POST", "/ready"), ("POST", "/decision"), ("GET", "/terminal"),
    ("POST", "/terminal-ack"),
})


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def hex64(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


class ScopedBlindArmBridge(ProductPacedSessionBridge):
    """Distinct capability for *every* entrant route, including public feed.

    Dedicated process/port per arm. Only this wrapped app may listen; raw sibling
    transport/other proxies must not be exposed. Legacy product unaffected.
    """
    def _app(self) -> FastAPI:
        app = super()._app()

        @app.middleware("http")
        async def isolate_arm(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
            auth = request.headers.getlist("authorization")
            if len(auth) != 1 or not auth[0].isascii() or len(auth[0]) > 136 or not compare_digest(auth[0], "Bearer " + self.token):
                return JSONResponse({"detail": "arm credential required"}, status_code=401,
                                    headers={"Cache-Control": "no-store"})
            if (request.method, request.url.path) not in ENTRANT_ROUTES:
                return JSONResponse({"detail": "route not available in blind arm"}, status_code=404,
                                    headers={"Cache-Control": "no-store"})
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
            return response

        return app


def validate_registration(raw: bytes, expected: str) -> dict[str, Any]:
    require(hex64(expected) and digest(raw) == expected, "external cohort commitment mismatch")
    reg = json.loads(raw)
    require(type(reg) is dict and canonical(reg) == raw, "noncanonical registration")
    require(set(reg) == {"version", "plan_commitment", "source_sha256", "arms",
                         "fact_entitlement", "budget", "ranking_eligible"}
            and reg["version"] == VERSION and reg["ranking_eligible"] is False, "invalid registration")
    require(hex64(reg["plan_commitment"]) and hex64(reg["source_sha256"]), "bad commitments")
    require(reg["fact_entitlement"] == "same-authorized-fact" and
            reg["budget"] == {"market_windows":720,"decisions":180,"decision_seconds":2},
            "unequal/unrecognized cohort entitlement or budget")
    arms = reg["arms"]
    require(type(arms) is list and 2 <= len(arms) <= 16, "need 2–16 frozen arms")
    ids = set()
    capabilities = set()
    for arm in arms:
        require(type(arm) is dict and set(arm) == {"arm_id","artifact_sha256","invocation_sha256","capability_sha256"}, "invalid arm registration")
        aid = arm["arm_id"]
        require(isinstance(aid,str) and 1 <= len(aid) <= 64 and aid.isascii() and aid.replace("-","").isalnum() and aid not in ids, "invalid/duplicate arm")
        require(all(hex64(arm[k]) for k in ("artifact_sha256","invocation_sha256","capability_sha256")) and arm["capability_sha256"] not in capabilities, "invalid/duplicate arm capabilities")
        ids.add(aid)
        capabilities.add(arm["capability_sha256"])
    return reg


class CohortBarrier:
    """Operator-private durable ledger; no HTTP/API exposing private evidence.

    Independent replay/failed-prefix verifier is mandatory operator callback,
    not an entrant assertion. This module is a barrier prototype, not a replay
    implementation or operator-vs-operator security boundary.
    """
    def __init__(self, path: Path, expected: str, registration: bytes | None = None):
        self.path, self.expected = path, expected
        if registration is not None:
            reg = validate_registration(registration, expected)
            require(not path.exists(), "cohort cannot be reinitialized")
            # Single writer and exclusive operator directory are preconditions.
            with self._transaction() as db:
                db.execute("CREATE TABLE cohort (registration BLOB NOT NULL, commitment TEXT NOT NULL, status TEXT NOT NULL, released BLOB)")
                db.execute("CREATE TABLE arm (id TEXT PRIMARY KEY, state TEXT NOT NULL, evidence BLOB, proof BLOB)")
                db.execute("INSERT INTO cohort VALUES (?,?,'PRECOMMITTED',NULL)",(registration,expected))
                db.executemany("INSERT INTO arm VALUES (?,'PENDING',NULL,NULL)",[(a["arm_id"],) for a in reg["arms"]])
        require(path.is_file(), "cohort ledger missing")
        with self._transaction() as db:
            self._registration(db)

    @contextmanager
    def _transaction(self) -> Iterator[sqlite3.Connection]:
        with closing(sqlite3.connect(self.path, isolation_level=None)) as db:
            db.execute("PRAGMA synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

    def _registration(self, db: sqlite3.Connection) -> dict[str, Any]:
        rows = db.execute("SELECT registration,commitment FROM cohort").fetchall()
        require(len(rows)==1 and rows[0][1]==self.expected,"persisted cohort differs")
        return validate_registration(rows[0][0],self.expected)

    def start(self, arm_id: str, capability: str, artifact_sha256: str, invocation_sha256: str) -> None:
        with self._transaction() as db:
            reg = self._registration(db)
            require(len(capability) >= 32 and capability.isascii(), "invalid capability")
            require(any(a == {"arm_id":arm_id,"artifact_sha256":artifact_sha256,"invocation_sha256":invocation_sha256,"capability_sha256":digest(capability.encode())} for a in reg["arms"]),"unregistered launch identity")
            require(db.execute("SELECT status FROM cohort").fetchone()[0] in ("PRECOMMITTED","RUNNING"),"cohort already sealed")
            n = db.execute("UPDATE arm SET state='RUNNING' WHERE id=? AND state='PENDING'",(arm_id,)).rowcount
            require(n==1,"arm cannot restart")
            db.execute("UPDATE cohort SET status='RUNNING'")

    def seal(self, arm_id: str, result: str, evidence: bytes) -> None:
        require(result in ("TERMINAL","FAILED"),"must record terminal or failure")
        require(type(evidence) is bytes and 0<len(evidence)<=65536,"invalid sealed evidence descriptor")
        with self._transaction() as db:
            self._registration(db)
            require(db.execute("SELECT status FROM cohort").fetchone()[0]=="RUNNING","cohort not running")
            n=db.execute("UPDATE arm SET state=?, evidence=? WHERE id=? AND state='RUNNING'",(result,evidence,arm_id)).rowcount
            require(n==1,"arm cannot be changed or removed")
            if not db.execute("SELECT 1 FROM arm WHERE state NOT IN ('TERMINAL','FAILED')").fetchone():
                db.execute("UPDATE cohort SET status='ALL_SEALED'")

    def verify(self, verifier: Callable[[str,str,bytes,Mapping[str,Any]], Mapping[str,Any]]) -> None:
        # Hold the write lock across all verification for atomic admission;
        # operator callback must read only sealed artifacts, not this DB.
        with self._transaction() as db:
            reg=self._registration(db)
            require(db.execute("SELECT status FROM cohort").fetchone()[0]=="ALL_SEALED","all arms must seal before independent verification")
            rows = db.execute("SELECT id,state,evidence FROM arm ORDER BY id").fetchall()
            require({r[0] for r in rows}=={a["arm_id"] for a in reg["arms"]},"arm roster differs")
            for aid,state,evidence in rows:
                proof=dict(verifier(aid,state,evidence,reg))
                require(proof.get("arm_id")==aid and proof.get("evidence_sha256")==digest(evidence) and proof.get("plan_commitment")==reg["plan_commitment"] and proof.get("independent_verification") is True and proof.get("full_replay") is (state=="TERMINAL") and proof.get("failure_prefix_verified") is (state=="FAILED"),"independent replay/failure evidence differs")
                db.execute("UPDATE arm SET proof=? WHERE id=?",(canonical(proof),aid))
            db.execute("UPDATE cohort SET status='VERIFIED'")

    def reveal(self, manifest: bytes) -> bytes:
        """Return the one research disclosure only after every arm is verified.
        Canonical secret plan opening and exact runtime provenance are rechecked.
        """
        with self._transaction() as db:
            reg=self._registration(db)
            require(db.execute("SELECT status FROM cohort").fetchone()[0]=="VERIFIED","early or repeated reveal forbidden")
            validate(canonical_reveal(manifest,reg["plan_commitment"]))
            rows=db.execute("SELECT id,state,evidence,proof FROM arm ORDER BY id").fetchall()
            require({r[0] for r in rows}=={a["arm_id"] for a in reg["arms"]} and all(r[3] is not None for r in rows),"unverified or omitted arm")
            publication=canonical({"version":VERSION,"cohort_commitment":self.expected,"plan_commitment":reg["plan_commitment"],"manifest":json.loads(manifest),"arms":[{"arm_id":aid,"status":state,"evidence_sha256":digest(evidence),"proof_sha256":digest(proof)} for aid,state,evidence,proof in rows],"ranking_eligible":False,"score_eligible":False,"research_only":True,"all_terminal":all(r[1]=="TERMINAL" for r in rows)})
            db.execute("UPDATE cohort SET status='REVEALED',released=?",(publication,))
        return publication

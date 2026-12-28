"""Research-only director journal; authenticates receipts supplied by trusted adapters.

No market mutation, HTTP admission, official score or rank. External operator
authorization, clock, and release/apply collectors are mandatory trust inputs.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from typing import Any

VERSION = "director-intervention-journal-v1"
SOURCE = "f516b1805401a6e2ae4f43676f887b4afdbdd415"
KINDS = {"truth", "rumor", "correction", "macro"}
ZERO = "0"*64


def canonical(value: Any) -> bytes:
    return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False,
                      ensure_ascii=True).encode("ascii")


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise ValueError(reason)


def keys(obj: Any, fields: set[str]) -> dict[str, Any]:
    require(type(obj) is dict and set(obj)==fields,"unknown or missing fields")
    return obj


def uint(x: Any) -> int:
    require(type(x) is int and x>=0,"invalid integer coordinate")
    return x


def sha(x: Any) -> str:
    require(type(x) is str and re.fullmatch("[0-9a-f]{64}",x) is not None,"invalid digest")
    return x


def identifier(x: Any) -> str:
    require(type(x) is str and re.fullmatch("[A-Za-z0-9:_-]{1,80}",x) is not None,"invalid ID")
    return x


def event(raw: Any, participants: list[str], mode: str) -> dict[str, Any]:
    e=keys(raw,{"event_id","version","kind","target","admitted_tick","admitted_revision",
                "apply_tick","release_tick","audience","correction_of",
                "economic_payload_sha256","release_payload_sha256"})
    require(identifier(e["event_id"]).startswith("director-") and e["version"]==VERSION
            and e["kind"] in KINDS,"unsupported event identity")
    identifier(e["target"])
    a=uint(e["admitted_tick"])
    uint(e["admitted_revision"])
    require(a<uint(e["apply_tick"])<=uint(e["release_tick"]),"retroactive or premature event")
    sha(e["economic_payload_sha256"]); sha(e["release_payload_sha256"])
    audience=e["audience"]
    require(audience=="public" or (type(audience) is str and audience in participants),
            "unknown recipient scope")
    if mode=="scripted-paired":
        require(audience=="public","targeted intervention cannot enter paired scripted scope")
    if e["kind"]=="correction":
        identifier(e["correction_of"])
    else:
        require(e["correction_of"] is None,"non-correction has correction target")
    return json.loads(canonical(e))


def manifest(raw: Any) -> dict[str, Any]:
    m=keys(raw,{"version","source","run_id","world_sha256","mode","participants","start_tick",
                "start_revision","end_tick","script","script_sha256"})
    require(m["version"]==VERSION and m["source"]==SOURCE,"unsupported journal version/source")
    identifier(m["run_id"])
    sha(m["world_sha256"])
    require(m["mode"] in ("scripted-paired","interactive-unranked"),"invalid mode")
    p=m["participants"]
    require(type(p) is list and bool(p) and all(identifier(x).startswith("entrant:") for x in p)
            and p==sorted(set(p)),"invalid frozen recipient roster")
    require(uint(m["end_tick"])>uint(m["start_tick"]),"invalid horizon")
    uint(m["start_revision"])
    script=m["script"]
    if m["mode"]=="scripted-paired":
        require(type(script) is list and digest(script)==sha(m["script_sha256"]),"script digest differs")
        seen=set()
        for e in script:
            e=event(e,p,m["mode"])
            require(e["event_id"] not in seen and m["start_tick"]<=e["admitted_tick"]
                    and e["release_tick"]<=m["end_tick"],"invalid script event")
            seen.add(e["event_id"])
    else:
        require(script is None and m["script_sha256"] is None,"interactive run cannot assert script")
    return json.loads(canonical(m))


class Journal:
    def __init__(self, m: dict[str,Any], expected_manifest_sha256: str):
        self.m=manifest(m)
        require(digest(self.m)==sha(expected_manifest_sha256),"untrusted manifest")
        self.manifest_sha256=expected_manifest_sha256
        self.head=digest({"manifest_sha256":expected_manifest_sha256})
        self.rows: list[dict[str,Any]]=[]
        self.events: dict[str,dict[str,Any]]={}
        self.released:set[str]=set()
        self.corrected:set[str]=set()
        self.claims:set[tuple[str,int]]=set()
        self.tick=self.m["start_tick"]
        self.revision=self.m["start_revision"]
        self.closed=False

    def _append(self, record: dict[str,Any]) -> None:
        row={"sequence":len(self.rows)+1,"previous":self.head,"record":record}
        self.head=digest(row)
        self.rows.append(json.loads(canonical({**row,"sha256":self.head})))

    def admit(self, raw: Any, trusted_admission: Mapping[str,Any]) -> None:
        """Coordinator must supply independent authenticated admission witness."""
        require(not self.closed,"journal sealed")
        e=event(raw,self.m["participants"],self.m["mode"])
        require(e["admitted_tick"]==self.tick and e["admitted_revision"]==self.revision
                and e["release_tick"]<=self.m["end_tick"],"stale or out-of-range admission")
        require(dict(trusted_admission)=={"actor":"operator","tick":self.tick,
                "revision":self.revision,"event_sha256":digest(e),
                "manifest_sha256":self.manifest_sha256},"untrusted admission witness")
        eid=e["event_id"]
        require(eid not in self.events,"duplicate immutable event ID")
        # Conservative: no two interventions share same affected target/apply slot.
        claim=(e["target"],e["apply_tick"])
        require(claim not in self.claims,"conflicting intervention slot")
        if self.m["mode"]=="scripted-paired":
            script=self.m["script"]
            require(len(self.events)<len(script) and script[len(self.events)]==e,
                    "event differs from precommitted script")
        if e["kind"]=="correction":
            prior=e["correction_of"]
            require(prior in self.released and prior not in self.corrected and
                    self.events[prior]["kind"]=="rumor" and
                    self.events[prior]["release_tick"]<=self.tick and
                    self.events[prior]["audience"]==e["audience"] and
                    self.events[prior]["target"]==e["target"],"invalid correction")
            self.corrected.add(prior)
        self.events[eid]=e
        self.claims.add(claim)
        self._append({"type":"admit","event":e})

    def close_tick(self,tick:int,revision:int,receipts:list[dict[str,Any]]) -> None:
        """Receipts from actual apply/release collectors, never entrant-reported."""
        require(not self.closed and uint(tick)==self.tick+1 and uint(revision)>=self.revision,
                "nonsequential tick/revision")
        expected=[]
        for phase in ("apply","release"):
            for eid,e in self.events.items():
                if e[phase+"_tick"]==tick:
                    expected.append((phase,eid,e))
        require(type(receipts) is list and len(receipts)==len(expected),"missing/extra event receipt")
        released=[]
        for raw,(phase,eid,e) in zip(receipts,expected,strict=True):
            r=keys(raw,{"phase","event_id","version","tick","event_sha256","payload_sha256",
                        "effect_sha256","recipients","manifest_sha256"})
            require(r["phase"]==phase and r["event_id"]==eid and r["version"]==VERSION
                    and uint(r["tick"])==tick and r["event_sha256"]==digest(e)
                    and r["manifest_sha256"]==self.manifest_sha256,"receipt identity differs")
            if phase=="apply":
                require(r["payload_sha256"]==e["economic_payload_sha256"] and r["recipients"]==[],
                        "application payload or recipient leak")
                sha(r["effect_sha256"])
            else:
                audience=e["audience"]
                recipients=self.m["participants"] if audience=="public" else [audience]
                require(r["payload_sha256"]==e["release_payload_sha256"] and
                        r["effect_sha256"] is None and r["recipients"]==recipients,
                        "release content/recipient leak or omission")
                released.append(eid)
        self.released.update(released)
        self.tick,self.revision=tick,revision
        self._append({"type":"close","tick":tick,"revision":revision,"receipts":receipts})

    def seal(self)->dict[str,Any]:
        require(not self.closed and self.tick==self.m["end_tick"] and
                set(self.events)==self.released,"incomplete event horizon")
        if self.m["mode"]=="scripted-paired":
            require(list(self.events.values())==self.m["script"],"missing scripted events")
        self.closed=True
        self._append({"type":"seal","ranking_eligible":False})
        return {"schema":VERSION,"manifest_sha256":digest(self.m),"head":self.head,
                "events":len(self.events),"mode":self.m["mode"],
                "script_sha256":self.m["script_sha256"],"run_id":self.m["run_id"],
                "pair_context_sha256":digest({k:v for k,v in self.m.items() if k!="run_id"}),
                "ranking_eligible":False,
                "score_eligible":False}


def replay(m:dict[str,Any], expected_manifest_sha256:str, rows:list[dict[str,Any]],
           expected_head:str, trusted_witnesses:list[dict[str,Any]])->dict[str,Any]:
    """Exact independent audit; caller owns external commitment and trusted witness stream."""
    j=Journal(m,expected_manifest_sha256)
    require(len(rows)==len(trusted_witnesses)+1,"incomplete witness coverage")
    for row,witness in zip(rows[:-1],trusted_witnesses,strict=True):
        rec=row["record"]
        if rec["type"]=="admit":
            require(witness.get("type")=="admit","witness phase mismatch")
            j.admit(rec["event"],witness["admission"])
        elif rec["type"]=="close":
            require(witness==rec,"actual tick/apply/release witness differs")
            j.close_tick(rec["tick"],rec["revision"],rec["receipts"])
        else:
            raise ValueError("unexpected record type")
    result=j.seal()
    require(j.rows==rows and j.head==sha(expected_head),"chain or externally retained head differs")
    return result


def paired_script_compatible(a:tuple[Any,...],b:tuple[Any,...])->bool:
    """Require independent replay of both worlds; reject a caller's claimed result."""
    x,y=replay(*a),replay(*b)
    return (x["mode"]==y["mode"]=="scripted-paired" and
            x["run_id"]!=y["run_id"] and
            x["pair_context_sha256"]==y["pair_context_sha256"] and
            x["script_sha256"]==y["script_sha256"])

"""One source-attested public-known H maker-center diagnostic; no default or rank."""
from __future__ import annotations
from collections.abc import Mapping
from dataclasses import dataclass, field
import json
from typing import Any
from marketworld.scenarios.bound_policy_core import canonical, digest, fixed_world_config
from marketworld.scenarios.network_world import generate_nominal_physical_world
from marketworld.scenarios.public_known_hold_pair import (
    _authored, _require, KNOWN_SEED, KNOWN_BASELINE_LEDGER_SHA256,
    KNOWN_STIMULUS_SHA256, PreparedPublicKnownHoldGenesisV1,
)
from marketworld.scenarios.public_known_hold_formal import PublicKnownHoldFormalEngineV1

VERSION = "marketworld-public-known-maker-center-plan-v1"
ARM_VERSION = "marketworld-public-known-maker-center-runtime-v1"
BASE_SAFE_SHA256 = "95839f7f34f8c042f1a37be975b817a16bc387b776eb2a8b0c57efe12f6f84f8"
BASE_H_LEDGER_SHA256 = "674a5e8d4adc20c12149cb1bceafcbea08504f33cb140b72dd210e53a5fc67bb"
BASE_PAIR_SHA256 = "32b127f5cbc991a3132c4d37250041f88de9324bf545e73d06328990bd9bce18"
PREREG_COMMIT = "e14a341710bf877e3ee0f7511cee369b967a3204"
PRE_EFFECT = 192
SYMBOLS = tuple(f"F{i:02}" for i in range(1,21))

def _vectors(public_rows: tuple) -> list[dict[str, Any]]:
    _require(len(public_rows) == 720, "exact 720 nominal windows required")
    result=[]
    for w, row in enumerate(public_rows,1):
        refs=tuple(sorted(row.reference_ticks))
        _require((row.day,row.window)==divmod(w-1,24)
                 and tuple(s for s,_ in refs)==SYMBOLS
                 and all(type(v) is int and v>0 for _,v in refs),
                 "invalid nominal reference coordinates/universe")
        result.append({"market_window":w,"logical_tick":w+120,"reference_ticks":refs})
    return result

def build_maker_center_plan_bytes(stimulus_bytes: bytes) -> bytes:
    """Independent fixed-seed nominal projection, no exchange or seed draw."""
    authored = _authored(stimulus_bytes)
    command=authored.physical_command
    assert command is not None
    cfg=fixed_world_config(KNOWN_SEED)
    h0=generate_nominal_physical_world(cfg)
    h=generate_nominal_physical_world(cfg,physical_shock=command)
    _require(h0.ledger_sha256==KNOWN_BASELINE_LEDGER_SHA256 and h.ledger_sha256==BASE_H_LEDGER_SHA256,
             "nominal ledger differs from prior verified public-known pair")
    h0_rows,h_rows=_vectors(h0.trading),_vectors(h.trading)
    _require(h0_rows[:PRE_EFFECT]==h_rows[:PRE_EFFECT],"maker research preeffect nominal reference differs")
    return canonical({"version":VERSION,"prereg_commit":PREREG_COMMIT,
        "original_safe_sha256":BASE_SAFE_SHA256,"original_pair_sha256":BASE_PAIR_SHA256,
        "known_seed":KNOWN_SEED,"stimulus_sha256":KNOWN_STIMULUS_SHA256,
        "H0_nominal_ledger_sha256":KNOWN_BASELINE_LEDGER_SHA256,"H_nominal_ledger_sha256":BASE_H_LEDGER_SHA256,
        "H0_reference_sha256":digest(canonical(h0_rows)),"H_reference_sha256":digest(canonical(h_rows)),
        "H0_rows":h0_rows,"H_rows":h_rows,"active_market_windows":[193,720],
        "scope":"maker-midpoint-reference-coefficient-only","no_H0_actual_rerun":True,"ranking_eligible":False})

def _row_references(row: Mapping[str, Any], w: int, tick: int) -> dict[str,int]:
    refs=row.get("reference_ticks")
    _require(type(w) is int and type(tick) is int and 1<=w<=720 and tick==120+w
             and set(row)=={"market_window","logical_tick","reference_ticks"}
             and row["market_window"]==w and row["logical_tick"]==tick
             and type(refs) is list and all(type(x) is list and len(x)==2 for x in refs),
             "invalid exact current maker-reference row")
    assert isinstance(refs,list)
    _require(tuple(x[0] for x in refs)==SYMBOLS and all(type(x[1]) is int and x[1]>0 for x in refs),
             "invalid exact maker-reference universe")
    return dict(refs)

@dataclass(frozen=True, slots=True)
class VerifiedMakerCenterPlan:
    raw: bytes
    expected_sha256: str
    _true_rows: tuple[tuple[tuple[str,int],...],...] = field(init=False, repr=False)
    _shadow_rows: tuple[tuple[tuple[str,int],...],...] = field(init=False, repr=False)
    def __post_init__(self) -> None:
        _require(type(self.raw) is bytes and digest(self.raw)==self.expected_sha256,
                 "maker-center plan raw commitment differs")
        doc=json.loads(self.raw)
        _require(canonical(doc)==self.raw and doc["version"]==VERSION and doc["prereg_commit"]==PREREG_COMMIT
                 and doc["original_safe_sha256"]==BASE_SAFE_SHA256
                 and doc["original_pair_sha256"]==BASE_PAIR_SHA256
                 and doc["known_seed"]==KNOWN_SEED and doc["stimulus_sha256"]==KNOWN_STIMULUS_SHA256
                 and doc["active_market_windows"]==[193,720] and doc["ranking_eligible"] is False
                 and doc["no_H0_actual_rerun"] is True and doc["scope"]=="maker-midpoint-reference-coefficient-only"
                 and doc["H0_nominal_ledger_sha256"]==KNOWN_BASELINE_LEDGER_SHA256
                 and doc["H_nominal_ledger_sha256"]==BASE_H_LEDGER_SHA256,
                 "invalid exact maker-center research plan")
        _require(set(doc)=={"version","prereg_commit","original_safe_sha256","original_pair_sha256",
            "known_seed","stimulus_sha256","H0_nominal_ledger_sha256","H_nominal_ledger_sha256",
            "H0_reference_sha256","H_reference_sha256","H0_rows","H_rows","active_market_windows",
            "scope","no_H0_actual_rerun","ranking_eligible"},"unexpected maker-center plan fields")
        for name in ("H0","H"):
            rows=doc[name+"_rows"]
            _require(type(rows) is list and len(rows)==720 and digest(canonical(rows))==doc[name+"_reference_sha256"],
                     "invalid maker plan vector")
            for w,row in enumerate(rows,1):
                refs=_row_references(row,w,120+w)
                if (w-1)%24:
                    _require(refs==previous,"intraday maker reference differs")
                previous=refs
            object.__setattr__(self, "_shadow_rows" if name=="H0" else "_true_rows",
                               tuple(tuple((x[0],x[1]) for x in row["reference_ticks"]) for row in rows))
        _require(doc["H0_rows"][:PRE_EFFECT]==doc["H_rows"][:PRE_EFFECT],"maker plan preeffect mismatch")
    def references(self,w:int,tick:int,true_references: Mapping[str,int]) -> dict[str,int] | None:
        _require(type(w) is int and type(tick) is int and 1<=w<=720 and tick==120+w,
                 "invalid current maker-center window")
        true=dict(self._true_rows[w-1])
        shadow=dict(self._shadow_rows[w-1])
        _require(true==dict(true_references),"actual public true H reference differs from frozen vector")
        return shadow if w>PRE_EFFECT else None

def verify_maker_center_plan(prepared: PreparedPublicKnownHoldGenesisV1, raw:bytes,
                             expected_sha256:str) -> VerifiedMakerCenterPlan:
    _require(type(prepared) is PreparedPublicKnownHoldGenesisV1 and prepared.arm.kind=="H"
             and prepared.arm.pair.maker_center_plan_sha256==expected_sha256,
             "single H maker-center plan must bind exact arm/fee source identity")
    plan=VerifiedMakerCenterPlan(raw,expected_sha256)
    _require(build_maker_center_plan_bytes(prepared.arm.pair.stimulus_bytes)==raw,
             "independently regenerated known nominal reference vectors differ")
    return plan

class MakerCenterHoldFormalEngine(PublicKnownHoldFormalEngineV1):
    """Private explicit H-only engine; no HTTP or default dispatch."""
    def __init__(self,*args:Any,plan:VerifiedMakerCenterPlan,**kwargs:Any)->None:
        self._maker_plan=plan
        super().__init__(*args,**kwargs)
        _require(self._known_arm.kind=="H" and self._known_arm.pair.maker_center_plan_sha256==plan.expected_sha256,
                 "actual H maker-center engine not bound to committed plan")
    def _maker_center_plan_sha256(self) -> str:
        return self._maker_plan.expected_sha256
    def _maker_center_references(self,market_window:int,logical_tick:int,
                                 true_references:Mapping[str,int])->Mapping[str,int]|None:
        return self._maker_plan.references(market_window,logical_tick,true_references)
    def _maker_center_evidence(self,market_window:int,logical_tick:int,shadow:Mapping[str,int]|None,
                              makers:list[dict[str,Any]]|None)->bytes:
        _require((shadow is None)==(market_window<=PRE_EFFECT)==(makers is None),
                 "actual maker-center scope mismatch")
        if makers is not None:
            _require(len(makers)==sum(t.role=="maker" for t in self._roster)
                     and {x["participant_id"] for x in makers}=={t.participant_id for t in self._roster if t.role=="maker"},
                     "maker audit population differs")
        rows=sorted(shadow.items()) if shadow is not None else None
        return canonical({"market_window":market_window,"logical_tick":logical_tick,
            "shadow_reference_ticks":rows,"shadow_reference_sha256":digest(canonical(rows)) if rows is not None else None,
            "makers":makers if makers is not None else []})


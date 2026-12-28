"""Actual sealed H/H0 control evidence and semantic pre-effective pairing.

No market launch, no ranking. Hold evidence needs real authenticated decisions,
not an operator-injected empty list. Prefix comparison deliberately ignores
per-arm hash-chain/config/nonce differences and compares actual economic and
exchange semantics at matched time coordinates.
"""
from __future__ import annotations

import json
from contextlib import closing
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from marketworld.evaluation.fee_settlement_trace_v2 import FeeSettlementTraceV2
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import RunStatus
from marketworld.scenarios.blind_control_plan import PreparedBlindArmGenesisV1
from marketworld.scenarios.blind_control_projection import validate_blind_arm_decision
from marketworld.scenarios.bound_policy_core import canonical, digest
from marketworld.scenarios.continuous_history import audit_fee_bound_continuous_prefix
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.hybrid_recovery import _HybridReadStore

PRE_EFFECT_MARKET_WINDOWS = 192
PRE_EFFECT_LOGICAL_TICK = 312
MAX_ROW = 512 * 1024


def _require(ok: object, detail: str) -> None:
    if not ok:
        raise ValueError(detail)


def _sha(path: Path) -> str:
    result = sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def _record(path: Path, expected_sha256: str) -> dict[str, Any]:
    raw = path.read_bytes()
    _require(len(raw) <= MAX_ROW * 4 and digest(raw) == expected_sha256,
             "externally frozen control evidence bytes differ")
    result = json.loads(raw)
    _require(type(result) is dict and canonical(result) + b"\n" == raw,
             "control evidence must be exact canonical record")
    return result


@dataclass(frozen=True, slots=True)
class ControlArtifacts:
    database: Path
    database_sha256: str
    decision_applications: Path
    decision_applications_sha256: str
    terminal_evidence: Path
    terminal_evidence_sha256: str
    public_frames: Path
    public_frames_sha256: str


@dataclass(frozen=True, slots=True)
class ActualControlHoldProof:
    execution_commitment: str
    pair_commitment: str
    arm_kind: str
    database_sha256: str
    terminal_head_sequence: int
    terminal_head_sha256: str
    explicit_hold_decisions: int
    entrant_actions: int
    entrant_party_fills: int
    entrant_paid_fee_minor: int
    terminal_cash_minor: int
    terminal_ack: bool
    private_fact_received_count: int
    hold_decision_sha256: str
    ranking_eligible: bool = False
    score_eligible: bool = False


def _bound_control(prepared: PreparedBlindArmGenesisV1, artifacts: ControlArtifacts) -> None:
    _require(type(prepared) is PreparedBlindArmGenesisV1 and prepared.arm.is_control
             and type(artifacts) is ControlArtifacts
             and prepared.fee.expected_economic_plan_sha256 == prepared.arm.commitment
             and _sha(artifacts.database) == artifacts.database_sha256,
             "actual hold control requires exact sealed per-arm bound database")


def _actual_head_at(store: _HybridReadStore, run_id: str, sequence: int, tick: int) -> str:
    row = store.timeline_record(run_id, sequence, include_trades=False)
    _require(row is not None and row["tick"] == tick and type(row["event_hash"]) is bytes
             and len(row["event_hash"]) == 32, "actual control durable coordinate differs")
    assert row is not None
    return row["event_hash"].hex()


def _verify_fact_request(
    prepared: PreparedBlindArmGenesisV1, request: dict[str, Any], round_number: int,
    cut: dict[str, Any],
) -> bool:
    fact = request.get("private_physical_fact")
    expected = prepared.arm.kind == "H" and round_number == 37
    if not expected:
        _require(fact is None and "private_physical_fact" not in request,
                 "unexpected private physical fact in explicit control request")
        return False
    command = prepared.arm.physical
    grant = prepared.arm.grant
    _require(command is not None and grant is not None and type(fact) is dict,
             "shocked hold control missing exact authorized own D6 fact")
    assert command is not None and grant is not None
    body = {
        "version": "marketworld-paced-precommitted-physical-fact-v2-research",
        "issuer": "committed-script-operator", "kind": "committed_future_physical_action",
        "recipient_id": ENTRANT, "release_day": grant.release_day, "release_window": grant.release_window,
        "origin": {"market_window": 145, "logical_tick": 265, "decision_round": 37,
                   "revision": cut["revision"]},
        "action": {
            "target_kind": command.target_kind, "target": command.target,
            "effective_day": command.effective_day, "duration_days": command.duration_days,
            "capacity_bps": command.capacity_bps, "demand_bps": command.demand_bps,
            "service_bps": command.service_bps, "public_release_day": command.release_day,
            "public_release_window": command.release_window,
        },
    }
    _require(fact == {**body, "content_sha256": digest(canonical(body))},
             "actual own physical fact differs from frozen control command/origin")
    return True


def verify_actual_control_hold(
    prepared: PreparedBlindArmGenesisV1, artifacts: ControlArtifacts,
) -> ActualControlHoldProof:
    """Sealed actual 180 explicit empty decision applications + zero ledger effect.

    The caller's external verifier still checks actual client process and
    authenticated HTTP transcript against independently retained host evidence.
    This gate never accepts a claimed hold count, no-action strategy label,
    zero-paid noncontrol or operator-synthesized empty decision in lieu of
    actual accepted request/decision/application evidence.
    """
    _bound_control(prepared, artifacts)
    context = prepared.fee
    run_id = context.config.run_id
    evidence = _record(artifacts.terminal_evidence, artifacts.terminal_evidence_sha256)
    ack = evidence.get("actual_server_terminal_ack")
    _require(evidence.get("terminal_ack") is True and evidence.get("recovery_verified") is True
             and evidence.get("full_logical_session_completed") is True
             and type(ack) is dict and ack.get("actual_terminal_acknowledged") is True
             and ack.get("completed_rounds") == 180
             and ack.get("terminal_served_sha256") == ack.get("expected_terminal_receipt_sha256")
             and evidence.get("terminal_receipt_sha256") == ack.get("terminal_served_sha256")
             and type(ack.get("terminal_served_sha256")) is str,
             "actual hold control missing verified terminal receipt")
    actual_end = evidence["actual_final_head"]
    decision_digest = sha256()
    facts = 0
    with closing(_HybridReadStore(artifacts.database)) as store:
        context.verify_store_opening(store)
        _require(store.verify_hash_chain(run_id), "sealed control hash chain invalid")
        recovered = RunManager(store).get_run(run_id)
        head = store.timeline_head_sequence(run_id)
        head_sha = _actual_head_at(store, run_id, head, 841)
        _require(recovered.current_tick == 841 and recovered.status is RunStatus.COMPLETED
                 and actual_end == {"logical_tick": 841, "head_sequence": head,
                                    "head_sha256": head_sha, "revision": recovered.market_revision},
                 "actual control terminal receipt does not bind sealed completed exchange")
        with artifacts.decision_applications.open("rb") as log:
            for n in range(1, 181):
                raw = log.readline(MAX_ROW + 1)
                _require(0 < len(raw) <= MAX_ROW, "actual explicit hold receipt missing")
                row = json.loads(raw)
                _require(type(row) is dict and canonical(row) + b"\n" == raw
                         and set(row) == {"request", "decision", "origin", "apply", "receipts", "proof"},
                         "noncanonical actual hold application record")
                request, cut, proof = row["request"], row["origin"], row["proof"]
                tick = 121 + 4 * (n - 1)
                market_window = 1 + 4 * (n - 1)
                decision = validate_blind_arm_decision(
                    prepared.arm, canonical(row["decision"]),
                    expected_round=n, expected_revision=cut["revision"],
                )
                _require(not decision.actions and row["receipts"] == [] and row["apply"] == cut
                         and cut["logical_tick"] == tick
                         and _actual_head_at(store, run_id, cut["head_sequence"], tick) == cut["head_sha256"]
                         and request["round"] == n and request["tick"] == tick
                         and request["market_window"] == market_window
                         and request["observation"]["market_revision"] == cut["revision"]
                         and proof["round"] == n and proof["origin_tick"] == tick
                         and proof["origin_revision"] == cut["revision"]
                         and proof["origin_market_window"] == market_window
                         and proof["apply_market_window"] == market_window
                         and proof["frozen_request_sha256"] == digest(canonical(request))
                         and proof["decision_sha256"] == digest(canonical(row["decision"]))
                         and proof["budget_ns"] == 2_000_000_000
                         and proof["exchange_begin_ns"] <= proof["accepted_ns"] <= proof["exchange_return_ns"]
                         and proof["accepted_ns"] < proof["exchange_begin_ns"] + proof["budget_ns"],
                         "actual accepted hold decision origin/receipt/deadline differs")
                facts += int(_verify_fact_request(prepared, request, n, cut))
                decision_digest.update(raw)
            _require(not log.read(1) and decision_digest.hexdigest() == artifacts.decision_applications_sha256,
                     "actual hold decision coverage/digest differs")
        own_actions = own_fills = 0
        for event in store.iter_timeline(run_id, include_trades=True):
            if event["event_type"] in ("submit_order", "cancel_order") and event["participant_id"] == ENTRANT:
                own_actions += 1
            own_fills += sum(ENTRANT in (t["buyer_id"], t["seller_id"]) for t in event["trades"])
        _require(own_actions == own_fills == 0, "hold control changed actual own exchange state")
    with FeeSettlementTraceV2(artifacts.database, context) as trace:
        terminal = trace.cut_at(head)
        own = next(a for a in terminal.accounts if a.account_id == ENTRANT)
        genesis = next(p for p in context.genesis().participants if p.participant_id == ENTRANT)
        _require(trace.identity.verified_head_sha256 == head_sha
                 and own.cash_minor == genesis.cash_minor and own.positions == ()
                 and own.reserved_cash_minor == 0 and own.reserved_positions == ()
                 and own.cumulative_paid_fee_minor == own.cumulative_turnover_minor == own.fee_remainder == 0,
                 "independent actual control settled cash/carry/zero-paid gate differs")
    _require(facts == (1 if prepared.arm.kind == "H" else 0), "conditional control fact coverage differs")
    _require(_sha(artifacts.database) == artifacts.database_sha256, "control replay modified sealed DB")
    return ActualControlHoldProof(
        prepared.arm.commitment, prepared.arm.pair.commitment, prepared.arm.kind,
        artifacts.database_sha256, head, head_sha, 180, own_actions, own_fills,
        own.cumulative_paid_fee_minor, own.cash_minor, True, facts, decision_digest.hexdigest(),
    )


def _semantic_prefix(
    prepared: PreparedBlindArmGenesisV1, artifacts: ControlArtifacts, proof: ActualControlHoldProof,
) -> dict[str, Any]:
    _bound_control(prepared, artifacts)
    _require(type(proof) is ActualControlHoldProof
             and proof.execution_commitment == prepared.arm.commitment
             and proof.database_sha256 == artifacts.database_sha256
             and proof.explicit_hold_decisions == 180 and proof.entrant_actions == 0
             and proof.entrant_party_fills == 0 and proof.entrant_paid_fee_minor == 0
             and proof.terminal_ack is True, "actual independently checked hold proof required")
    context = prepared.fee
    run_id = context.config.run_id
    frame_hash, semantic_market = sha256(), sha256()
    actor_digest = sha256()
    market_count, actions, trades = 0, 0, 0
    pre_effect_head = 0
    with closing(_HybridReadStore(artifacts.database)) as store:
        _require(store.verify_hash_chain(run_id), "control prefix chain invalid")
        history = audit_fee_bound_continuous_prefix(store, context, ENTRANT).prefix
        with artifacts.public_frames.open("rb") as source:
            for w in range(1, 721):
                raw = source.readline(MAX_ROW + 1)
                _require(0 < len(raw) <= MAX_ROW, "actual control market frame missing")
                row = json.loads(raw)
                _require(type(row) is dict and canonical(row) + b"\n" == raw,
                         "noncanonical actual control market frame")
                payload, cut = row["payload"], row["cut"]
                _require(payload["market_window"] == w and payload["logical_tick"] == 120 + w
                         and cut["logical_tick"] == 120 + w and payload["market_revision"] == cut["revision"]
                         and row["public_sha256"] == digest(canonical(payload)),
                         "actual control frame coordinate/digest differs")
                frame_hash.update(raw)
                if w <= PRE_EFFECT_MARKET_WINDOWS:
                    _require(_actual_head_at(store, run_id, cut["head_sequence"], 120 + w)
                             == cut["head_sha256"], "actual control frame not bound to durable cut")
                    # Compare canonical actual market/depth/world/anchor payload
                    # only, never raw chain hashes or per-arm admission identity.
                    semantic_market.update(canonical(payload) + b"\n")
                    market_count += 1
                announced = any(
                    n["event_id"].startswith("physical-director-") for n in payload["world"]["news"]
                )
                _require(announced == (prepared.arm.kind == "H" and w == 241),
                         "control physical announcement timing/absence differs")
            _require(not source.read(1) and frame_hash.hexdigest() == artifacts.public_frames_sha256,
                     "actual control full frame evidence digest differs")
        for event in store.iter_timeline(run_id, include_trades=True):
            tick = event["tick"]
            if tick > PRE_EFFECT_LOGICAL_TICK:
                break
            pre_effect_head = event["sequence"]
            if tick < 1 or event["event_type"] not in ("advance", "submit_order", "cancel_order"):
                continue
            if event["event_type"] != "advance":
                _require(event["participant_id"] != ENTRANT, "own action in hold pair prefix")
                actions += 1
            trades += len(event["trades"])
            # Actual normalized order and trade chronology, no raw identity
            # binding, checkpoint segmentation, token hash or event hash.
            actor_digest.update(canonical({
                "tick": tick, "event_type": event["event_type"],
                "participant_id": event["participant_id"], "action_id": event["action_id"],
                "payload": event["payload"], "accepted": event["accepted"],
                "response": event["response"], "trades": event["trades"],
            }) + b"\n")
        _require(market_count == PRE_EFFECT_MARKET_WINDOWS and pre_effect_head > 0
                 and store.timeline_record(run_id, pre_effect_head, include_trades=False)["tick"]
                 == PRE_EFFECT_LOGICAL_TICK, "actual pre-effective control boundary missing")
    with FeeSettlementTraceV2(artifacts.database, context) as trace:
        cut = trace.cut_at(pre_effect_head)
        _require(cut.tick == PRE_EFFECT_LOGICAL_TICK, "independent actual account pre-effective cut differs")
        accounts = [asdict(a) for a in cut.accounts]
        account_sha = digest(canonical({
            "accounts": accounts, "system_fee_revenue_minor": cut.system_fee_revenue_minor,
            "trade_count": cut.trade_count, "journal_entries": cut.journal_entries,
        }))
    _require(_sha(artifacts.database) == artifacts.database_sha256, "control prefix read modified DB")
    return {
        "historical_bars_sha256": history.bars_sha256,
        "historical_background_counts": history.counts,
        "actual_pre_effect_market_windows": market_count,
        "actual_pre_effect_logical_tick": PRE_EFFECT_LOGICAL_TICK,
        "semantic_public_tape_sha256": semantic_market.hexdigest(),
        "semantic_actor_action_trade_sha256": actor_digest.hexdigest(),
        "actual_background_actions": actions, "actual_trades": trades,
        "independent_semantic_paid_accounts_sha256": account_sha,
    }


def verify_actual_control_pair_prefix(
    shocked: PreparedBlindArmGenesisV1, shocked_artifacts: ControlArtifacts,
    shocked_proof: ActualControlHoldProof,
    baseline: PreparedBlindArmGenesisV1, baseline_artifacts: ControlArtifacts,
    baseline_proof: ActualControlHoldProof,
) -> dict[str, Any]:
    """Actual H/H0 semantic equality through pre-effect D7; no rank or score.

    This is not proof of full future blind admission or post-effect nontrivial
    strategy value. Public/depth/stimulus tapes also require independent full
    pre-action replay in the future blind operator, not merely host hashes.
    """
    _require(type(shocked) is PreparedBlindArmGenesisV1 and type(baseline) is PreparedBlindArmGenesisV1
             and shocked.arm.kind == "H" and baseline.arm.kind == "H0"
             and shocked.arm.pair.commitment == baseline.arm.pair.commitment
             and shocked.arm.commitment != baseline.arm.commitment,
             "semantic control comparison requires exact same paired seed H/H0 only")
    treatment = _semantic_prefix(shocked, shocked_artifacts, shocked_proof)
    control = _semantic_prefix(baseline, baseline_artifacts, baseline_proof)
    _require(treatment == control, "actual H/H0 semantic history/pre-effect public/actor/account prefix differs")
    return {
        "version": "actual-bound-blind-control-semantic-prefix-v1",
        "pair_commitment": shocked.arm.pair.commitment,
        "semantic_pre_effect_equal": True,
        "raw_per_arm_chain_identity_equivalence_claimed": False,
        "private_fact_receipt_equality_claimed": False,
        "semantic_prefix": treatment,
        "ranking_eligible": False, "score_eligible": False,
    }

"""Trusted operator read-only verification before opening a blind research commitment."""

from __future__ import annotations

import json
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any, cast

from marketworld.evaluation.intraday_research_scoring import _match_action
from marketworld.participants.service import RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.blind_operator_plan import (
    VERSION,
    BlindPlan,
    canonical_reveal,
    load_manifest,
    require,
    sha,
)
from marketworld.scenarios.continuous_history import audit_continuous_prefix
from marketworld.scenarios.economic_trial import RUN_ID, _init_manifest
from marketworld.scenarios.intraday_audit import audit_market_tape
from marketworld.scenarios.network_world import NetworkWorld, verify_network_ledger
from marketworld.scenarios.paced_http_full_research import WINDOWS
from marketworld.scenarios.paced_http_full_runtime import HISTORY, ROLE
from marketworld.scenarios.paced_http_research import OFFSET
from marketworld.scenarios.physical_research_world import verify_physical_ledger
from marketworld.scenarios.physical_shock_contract import PhysicalShock
from marketworld.scenarios.product_research import canonical, digest
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.hybrid_recovery import _HybridReadStore


def read(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_bytes())
    require(type(value) is dict, "expected object")
    return cast(dict[str, Any], value)


def verify_completed(
    private_path: Path,
    expected: str,
    market_path: Path,
) -> tuple[bytes, dict[str, Any]]:
    """No reveal until all durable and actual completion gates pass.
    The operator is trusted; this does not authenticate a malicious host's transcript.
    """
    public = read(market_path / "public-result.json")
    evidence = read(market_path / "full-evidence.json")
    require(
        public.get("complete_logical_session") is True
        and public.get("terminal_ack") is True
        and public.get("independent_market_replay") is True
        and evidence.get("full_logical_session_completed") is True
        and evidence.get("terminal_ack") is True
        and evidence.get("recovery_verified") is True
        and public.get("actual_decisions") == 180
        and public.get("actual_market_windows") == 720
        and public.get("ranking_eligible") is False
        and evidence.get("ranking_eligible") is False
        and public.get("score_eligible") is False
        and evidence.get("score_eligible") is False,
        "actual completed independent market and terminal acknowledgement required",
    )
    manifest = load_manifest(private_path, expected, private=True)
    plan = BlindPlan("v2-scripted", private_path, expected)
    raw = private_path.read_bytes()
    require(canonical_reveal(raw, expected) == manifest, "invalid exact reveal")
    require(
        read(market_path / "private-accelerated-plan.json") == manifest
        and evidence.get("plan_commitment") == expected
        and public.get("plan_commitment") == expected
        and evidence.get("seed") == plan.config.seed,
        "completed evidence is not this committed private plan",
    )
    world = plan.world()
    if not isinstance(world, NetworkWorld):
        raise ValueError("expected committed V2 world")
    if not isinstance(plan.command, PhysicalShock):
        raise ValueError("expected committed physical command")
    baseline_sha, baseline = verify_network_ledger(
        world, market_path / "private-network-ledger.jsonl"
    )
    candidate_sha, branch = verify_physical_ledger(
        plan.config,
        plan.command,
        market_path / "private-physical-ledger.jsonl",
    )
    require(
        baseline == world
        and baseline_sha == evidence["baseline_ledger_sha256"]
        and candidate_sha == evidence["candidate_ledger_sha256"],
        "committed exogenous economic ledgers do not independently reproduce",
    )
    receipt = read(market_path / "private-physical-receipt.json")
    require(
        receipt == evidence["physical_receipt"]
        and receipt["plan_sha256"] == expected
        and receipt["command"] == manifest["physical_command"]
        and receipt["boundary"]["tick"] == 264
        and receipt["boundary"]["completed_decisions"] == 36
        and receipt["prefix_truth_sha256"] == branch.prefix_truth_sha256
        and receipt["prefix_public_sha256"] == branch.prefix_public_sha256
        and receipt["candidate_ledger_sha256"] == candidate_sha
        and digest(plan.fact(receipt)) == evidence["private_fact_sha256"],
        "physical boundary / committed fact does not reproduce",
    )
    feed = evidence["actual_public_feed"]
    require(len(feed) == 720, "incomplete market observation tape")
    for w, row in enumerate(feed, 1):
        require(
            row["market_window"] == w
            and canonical(row["world"]) == canonical(asdict(plan.public(branch._projection, w))),
            "actual public economic projection differs from committed reveal",
        )
        pp = {
            k: v for k, v in row.items() if k not in ("projection_sha256", "published_elapsed_ns")
        }
        require(digest(pp) == row["projection_sha256"], "actual public observation hash differs")

    execution = evidence["execution_receipts"]
    ingress = evidence["decision_ingress"]
    require(len(execution) == len(ingress) == 180, "incomplete actual admitted decision tape")
    expected_actions: dict[str, list[Any]] = {}
    expected_receipts: dict[str, dict[str, Any]] = {}
    for n, (entry, ing) in enumerate(zip(execution, ingress, strict=True), 1):
        require(
            entry["round"] == n
            and entry["origin_market_window"] == 1 + 4 * (n - 1)
            and digest(entry["decision"]) == ing["decision_sha256"]
            and len(entry["decision"]["actions"]) == len(entry["receipts"]),
            "actual admission / action evidence differs",
        )
        for i, action in enumerate(entry["decision"]["actions"]):
            key = f"paced-http-full:{n}:{i}"
            expected_actions[key] = [action, {"tick": OFFSET + entry["origin_market_window"]}]
            expected_receipts[key] = entry["receipts"][i]

    # Independently reconstruct public economic inputs, actual committed historical
    # bars, read-only full market quotes and actual durable entrant actions.
    vm = _init_manifest(
        world,
        liquidity_profile="notional-v1",
        history_mode=HISTORY,
        background_role_allocation_policy=ROLE,
    )
    require(
        canonical(vm.model_dump(mode="json"))
        == canonical(read(market_path / "market-manifest.json")),
        "persisted genesis manifest differs",
    )
    db = market_path / "full.sqlite3"
    before = sha(db)
    require(before == evidence["db_sha256"], "database digest differs")
    actor_count = 0
    with closing(_HybridReadStore(db)) as store:
        require(store.verify_hash_chain(RUN_ID), "committed database chain invalid")
        rec = RunManager(store).get_run(RUN_ID)
        require(
            rec.current_tick == 841
            and stream_state_fingerprint(rec) == evidence["state_fingerprint"],
            "complete independent read-only replay differs",
        )
        prefix = audit_continuous_prefix(store, vm, ENTRANT, replay=True)
        history = json.loads((market_path / "history-bars.json").read_bytes())
        require(
            canonical(prefix.bars) == canonical(history) and len(history) == 2400,
            "actual continuous prehistory differs",
        )
        audit_market_tape(
            store,
            vm,
            ENTRANT,
            offset=OFFSET,
            path=market_path / "public-market-tape.jsonl",
            expected_digest=evidence["quote_tape_sha256"],
            market_windows=WINDOWS,
        )
        for raw_row in store.iter_timeline(RUN_ID, include_trades=True):
            row = cast(dict[str, Any], raw_row)
            if (
                row["event_type"] not in ("submit_order", "cancel_order")
                or row.get("participant_id") != ENTRANT
            ):
                continue
            key = row["action_id"]
            _match_action(row, expected_actions.pop(key))
            require(
                row["accepted"] == expected_receipts.pop(key)["accepted"],
                "actual durable acceptance differs from recorded ingress receipt",
            )
            actor_count += 1
        require(not expected_actions and not expected_receipts, "unmatched entrant action/receipt")
        _, valuation = rec.value_portfolio(ENTRANT)
        require(
            canonical(asdict(valuation))
            == canonical(evidence["terminal"]["actual_mark_valuation"]),
            "final actual portfolio valuation differs",
        )
    require(sha(db) == before, "read-only verification modified evidence")

    return raw, {
        "version": VERSION,
        "plan_commitment": expected,
        "ranking_eligible": False,
        "score_eligible": False,
        "complete_actual_720_180": True,
        "operator_terminal_ack_record": True,
        "read_only_replay_verified": True,
        "actual_world_regenerated_windows": 720,
        "actual_trade_history_bar_count": 2400,
        "committed_fact_reproduced": True,
        "actual_durable_entrant_actions_verified": actor_count,
        "actual_admitted_decision_hashes_verified": 180,
        "external_entrant_trace_or_identity_independently_authenticated": False,
        "actual_private_fact_delivery_independently_authenticated": False,
        "database_sha256": before,
        "public_quote_tape_sha256": evidence["quote_tape_sha256"],
        "baseline_ledger_sha256": baseline_sha,
        "physical_ledger_sha256": candidate_sha,
        "revealed_manifest_file_sha256": sha(private_path),
    }

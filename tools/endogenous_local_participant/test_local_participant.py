"""Source-only synthetic contract/receipt and ASGI readiness counterexamples.

No market, new actual seed, database, listener, user credential or source
attestation is exercised. Base preparation is explicitly stubbed in ASGI-only
fixtures; actual runner must call the existing installed-source verifier.
"""
from __future__ import annotations

import copy
import json
import unittest
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from marketworld.market.models import Side
from marketworld.participants.service import AccountObservation, OwnOrderObservation, PositionObservation
from marketworld.runs.experiment import FeeExecutionBinding
from marketworld.scenarios import bound_admission_bridge as bridge_mod
from marketworld.scenarios import endogenous_local_participant as local
from marketworld.scenarios.bound_local_preview_completion_v1 import (
    CompletionRejected,
    INITIAL,
    digest as object_digest,
)
from marketworld.scenarios.bound_policy_core import canonical, digest
from marketworld.scenarios.economic_trial import EconomicDecision
from marketworld.scenarios.paced_bound_fee_product import bound_fee_transport_identity

from endogenous_local_participant_sdk_v1 import load_sdk_bytes

H, PLAN = "1"*64, "2"*64
BINDING = FeeExecutionBinding(2, "3"*64, "4"*64)
BASE_SDK = Path(__file__).resolve().with_name("base_bound_admission_sdk.py.txt")


def make_base(profile: str = "endogenous-public-value-v1") -> bridge_mod.PreparedBoundAdmission:
    # Exact synthetic commitment fixtures, never actual trust/seed or nominal inputs.
    t = canonical(bound_fee_transport_identity(PLAN, BINDING, 5, "unit-share-ceil-v1"))
    co = canonical({
        "version": "marketworld-bound-admission-public-contract-core-v1",
        "fee_wire_version": "marketworld-bound-carry-paced-http-research-v2",
        "model_family": "economic-network-accounting-v2",
        "economic_profile": "economic-network-accounting-v2-nominal-physical-v1-research",
        "admission_payload_version": "marketworld-admission-payload-v1",
        "private_core_commitment": {"version": "marketworld-integrated-admission-v1",
            "profile": profile, "core_sha256": PLAN, "seed_commitment": H,
            "ranking_eligible": False, "score_eligible": False},
        "plan_commitment": PLAN, "transport_commitment": digest(t),
        "fee_execution_binding": BINDING.record(),
        "market_windows": 720, "decisions": 180, "decision_stride": 4,
        "actual_decision_budget_seconds": 2, "preterminal_readiness_wait_seconds": 1200,
        "terminal_ack_budget_seconds": 5, "preterminal_status_route": "/status",
        "nominal_market_period_seconds": 5, "nominal_decision_period_seconds": 20,
        "decision_schema": EconomicDecision.model_json_schema(),
        "role_sizing": bridge_mod.ROLE_SIZING, "momentum_anchor": bridge_mod.MOMENTUM_ANCHOR,
        "aggregate_top_depth": True, "same_window_private_fill_pages": True,
        "own_paid_fee_remainder": True, "terminal_receipt": "terminal-receipt-v2",
        "terminal_failure_retention": "terminal-failure-private-v1", "risk_policy_sha256": H,
        "readiness_headers": [bridge_mod.HEADER_ADMISSION, bridge_mod.HEADER_CONTRACT_CORE],
        "public_payload_scope": "released-market-depth-history-only; private-own-fact-and-fees-in-decision",
        "ranking_eligible": False, "score_eligible": False,
    })
    a = canonical({
        "version": "marketworld-bound-admission-envelope-v1", "qualification_only": True,
        "core_sha256": PLAN, "source_lock_sha256": H,
        "manifest_sha256": BINDING.manifest_sha256, "fee_edition_sha256": BINDING.edition_sha256,
        "bound_config_fingerprint": H, "transport_commitment": digest(t),
        "public_contract_core_sha256": digest(co), "risk_policy_sha256": H,
        "risk_execution_sha256": H, "ranking_eligible": False, "score_eligible": False,
    })
    fake_genesis = SimpleNamespace(
        core=SimpleNamespace(expected_core_sha256=PLAN, record=lambda: {"profile": profile}),
        fee=SimpleNamespace(config=SimpleNamespace(fee_execution_binding=BINDING, fee_bps=5)),
    )
    return bridge_mod.PreparedBoundAdmission(fake_genesis, t, digest(t), co, digest(co),
                                              a, digest(a), H)


def frozen(base: bridge_mod.PreparedBoundAdmission, formal_group_traders: int = 16) -> local.FrozenEndogenousLocalAdmission:
    co, a = local.derive_endogenous_local_records(
        base_contract_bytes=base.public_contract_core_bytes,
        base_contract_sha256=base.public_contract_core_sha256,
        base_admission_bytes=base.admission_envelope_bytes,
        base_admission_sha256=base.admission_commitment,
        base_transport_bytes=base.transport_identity_bytes,
        base_transport_sha256=base.transport_commitment,
        formal_group_traders=formal_group_traders,
    )
    return local.FrozenEndogenousLocalAdmission(co, digest(co), a, digest(a))


def fixture_local() -> local.PreparedEndogenousLocalAdmission:
    base = make_base()
    with patch.object(local, "prepare_bound_admission", return_value=base):
        return local.prepare_endogenous_local_admission(base, frozen(base))


def receipt(i: int, price: int, qty: int, carry: int, *, side: str = "buy") -> dict:
    fee, remainder = divmod(carry + price*qty*5, 10000)
    return {"sequence": 10+i, "trade_index": 0, "trade_id": f"T{i}", "instrument_id": "F01",
            "order_id": f"entrant:O{i}", "side": side, "price_ticks": price, "quantity": qty,
            "executed_at": 121+i, "notional_minor": price*qty, "paid_fee_minor": fee,
            "remainder_before": carry, "remainder_after": remainder, "passive": False}


def wire_receipt(row: dict) -> dict:
    # Match the actual _project_cuts public projection: remove only the
    # engine namespace, not a user-supplied prefix. Keep durable fixture intact.
    assert row["order_id"].startswith("entrant:")
    return {**row, "order_id": row["order_id"][len("entrant:"):]}


def receipt_fixture(rows: list[dict], *, open_buy: bool = False) -> dict:
    cash, qty = INITIAL, 0
    for r in rows:
        cash += (-1 if r["side"] == "buy" else 1)*r["notional_minor"]-r["paid_fee_minor"]
        qty += (1 if r["side"] == "buy" else -1)*r["quantity"]
    paid = sum(r["paid_fee_minor"] for r in rows)
    carry = rows[-1]["remainder_after"] if rows else 0
    reserved = 1001 if open_buy else 0
    orders = [{"order_id": "open", "instrument_id": "F01", "side": "buy",
               "limit_price_ticks": 1000, "remaining_quantity": 1,
               "reserved_cash_minor": 1001, "current_tick": 841, "market_revision": 10}] if open_buy else []
    account = {"cash_minor": cash, "available_cash_minor": cash-reserved,
               "reserved_cash_minor": reserved,
               "positions": [{"instrument_id": "F01", "quantity": qty,
                              "reserved_quantity": 0, "available_quantity": qty}] if qty else []}
    audit = {"verified_cut_count": 181, "verified_own_receipts": len(rows),
             "positive_paid_receipts": sum(r["paid_fee_minor"] > 0 for r in rows),
             "passive_own_receipts": 0, "active_own_receipts": len(rows),
             "actual_entrant_paid_fee_minor": paid, "actual_entrant_remainder": carry,
             "actual_system_fee_minor": 500, "independent_terminal_fee_state_sha256": H,
             "own_receipts_sha256": object_digest(rows)}
    state = {"version": "own-actual-bound-fee-cut-v2", "plan_commitment": PLAN,
             "transport_commitment": make_base().transport_commitment, "fee_execution_binding": BINDING.record(),
             "current_tick": 841, "market_revision": 10, "fee_bps": 5, "fee_denominator": 10000,
             "fee_policy": "account-carry-fee-v1", "reserve_rule": "unit-share-ceil-v1",
             "settlement_provenance": "authoritative-committed-journal-projection-v2",
             "committed_head": 500, "committed_head_sha256": H, "request_cursor": [1,0],
             "next_cursor": [501,0], "source_cut_identity_sha256": H, "source_cut_sha256": [H],
             "pages_sha256": H, "own_cash_minor": cash, "own_cumulative_paid_fee_minor": paid,
             "own_fee_remainder": carry, "available_cash_minor": cash-reserved,
             "reserved_cash_minor": reserved}
    state["fee_state_sha256"] = object_digest(state)
    return {"verified_receipts": rows, "paid_audit": audit, "account": account,
            "own_orders": orders, "terminal_fee_state": state}


def wrapped_terminal(p: local.PreparedEndogenousLocalAdmission, f: dict, outcome: dict) -> dict:
    holdings_flat, orders_flat = not outcome["actual_positions"], not f["own_orders"]
    flat = holdings_flat and orders_flat
    cash, change = outcome["actual_cash_minor"], outcome["actual_cash_minor"]-INITIAL
    s = {"initial_cash_minor": INITIAL, "settled_cash_minor": cash,
         "settled_cash_change_minor_not_pnl": change, "positions": outcome["actual_positions"],
         "holdings_flat": holdings_flat, "orders_flat": orders_flat, "fully_flat": flat,
         "forced_liquidation_performed": False, "actual_cash_only_pnl_minor": change if flat else None,
         "actual_cash_only_return": change/INITIAL if flat else None,
         "paid_fee_minor": outcome["actual_own_paid_fee_minor"],
         "fee_remainder": outcome["actual_own_fee_remainder"]}
    body = {"participant_profile": local.PROFILE, "terminal_completion_profile": local.COMPLETION_PROFILE,
        "execution_outcome": outcome, "status": "bound-local-preview-independently-replayed",
        **({"terminal_record_binding": local.TERMINAL_RECORD_BINDING}
           if hasattr(local, "TERMINAL_RECORD_BINDING") else {}),
        "completed_rounds": 180, "market_windows": 720, "actual_final_tick": 841,
        "recovery_verified": True, "full_logical_session_completed": True,
        "full_hour_completed": False, "ranking_eligible": False, "score_eligible": False,
        "transport_commitment": p.base.transport_commitment, "actual_account": f["account"],
        "own_orders": f["own_orders"], "execution_fee_state": f["terminal_fee_state"],
        "actual_terminal_settlement": s}
    return bridge_mod.wrap_payload(body, p.frozen.admission_commitment,
                                  p.frozen.public_contract_core_sha256)


def ack_fixture(wrapped: dict, td: str) -> dict:
    return {"completed_rounds": 180, "actual_terminal_acknowledged": True,
            "terminal_served_sha256": td, "actual_wrapped_terminal_sha256": object_digest(wrapped),
            "expected_terminal_receipt_sha256": td,
            "ack_scope": "authenticated-parent-successful-final-http-response-callback-v1"}


class LocalParticipantContractTests(unittest.TestCase):
    def test_explicit_local_formal_group128_preserves_legacy_identity_and_sdk(self) -> None:
        base = make_base()
        old = frozen(base)
        self.assertEqual(old, frozen(base, 16))
        self.assertNotIn("local_operational_policy", json.loads(old.public_contract_core_bytes))
        grouped = frozen(base, 128)
        c, a = json.loads(grouped.public_contract_core_bytes), json.loads(grouped.admission_envelope_bytes)
        self.assertEqual(c["local_operational_policy"], local.LOCAL_FORMAL_GROUP_POLICY)
        self.assertEqual(a["local_operational_policy_sha256"], local.LOCAL_FORMAL_GROUP_POLICY_SHA256)
        self.assertNotEqual(old.public_contract_core_sha256, grouped.public_contract_core_sha256)
        self.assertEqual(c["internal_base_contract_core_sha256"], base.public_contract_core_sha256)
        self.assertEqual(a["internal_base_admission_commitment"], base.admission_commitment)
        with patch.object(local, "prepare_bound_admission", return_value=base), \
             patch.object(bridge_mod, "prepare_bound_admission", return_value=base):
            prepared_old = local.prepare_endogenous_local_admission(base, old)
            prepared = local.prepare_endogenous_local_admission(base, grouped)
            self.assertEqual(prepared_old.formal_group_traders, 16)
            self.assertIsNone(prepared_old.operational_policy_sha256)
            self.assertEqual(prepared.formal_group_traders, 128)
            self.assertEqual(prepared.operational_policy_sha256, local.LOCAL_FORMAL_GROUP_POLICY_SHA256)
            bridge = local.EndogenousLocalParticipantBridge(Path("."), prepared)
            changed = copy.deepcopy(c)
            changed["local_operational_policy"]["history_group_traders"] = 128
            raw = canonical(changed)
            poison = local.FrozenEndogenousLocalAdmission(raw, digest(raw),
                grouped.admission_envelope_bytes, grouped.admission_commitment)
            with self.assertRaises(CompletionRejected):
                local.prepare_endogenous_local_admission(base, poison)
            a["local_operational_policy_sha256"] = H
            ra = canonical(a)
            poison_a = local.FrozenEndogenousLocalAdmission(grouped.public_contract_core_bytes,
                grouped.public_contract_core_sha256, ra, digest(ra))
            with self.assertRaises(ValueError):
                local.prepare_endogenous_local_admission(base, poison_a)
            with self.assertRaises(CompletionRejected):
                frozen(base, 32)
        with TestClient(bridge._server.config.app) as client:
            contract = client.get("/contract").json()
            sdk_type = load_sdk_bytes(BASE_SDK.read_bytes())
            sdk = sdk_type("http://127.0.0.1:1", bridge.token, base.transport_commitment,
                           grouped.admission_commitment, grouped.public_contract_core_sha256)
            try:
                sdk._contract(contract)
                self.assertEqual(sdk.admission, grouped.admission_commitment)
            finally:
                sdk.close()

    def test_formal_engine_group128_requires_local_indicated_path(self) -> None:
        import inspect
        from marketworld.scenarios.bound_formal_engine import BoundFormalEngine
        from marketworld.scenarios.bound_fee_history_writer import GROUP_TRADERS
        self.assertEqual(GROUP_TRADERS, 16)
        self.assertEqual(inspect.signature(BoundFormalEngine).parameters["formal_group_traders"].default, 16)
        self.assertEqual(BoundFormalEngine._formal_group_traders, 16)
        with self.assertRaisesRegex(ValueError, "explicitly trusted local endogenous"):
            BoundFormalEngine(*([None]*8), Path("."), stimulus=None,
                              expected_stimulus_sha256=H, check_budget=lambda: None,
                              group_entrant_actions=False, formal_group_traders=128)

    def test_only_endogenous_base_and_exact_external_records(self) -> None:
        base = make_base()
        q = frozen(base)
        co, a = json.loads(q.public_contract_core_bytes), json.loads(q.admission_envelope_bytes)
        assert co["participant_profile"] == local.PROFILE and a["qualification_only"] is False
        assert co["internal_base_contract_core_sha256"] == base.public_contract_core_sha256
        assert a["internal_base_admission_commitment"] == base.admission_commitment
        assert co["transport_commitment"] == base.transport_commitment
        assert q.public_contract_core_sha256 != base.public_contract_core_sha256
        with self.assertRaises(CompletionRejected):
            frozen(make_base("nominal-physical-actor-carry-quote-risk-research-v1"))
        # A changed completion capability with its digest recomputed externally
        # does not match the actual owner-defined local contract.
        co["terminal_completion_profile"]["positive_paid_receipt_required"] = True
        raw = canonical(co)
        poison = local.FrozenEndogenousLocalAdmission(raw, digest(raw),
            q.admission_envelope_bytes, q.admission_commitment)
        with patch.object(local, "prepare_bound_admission", return_value=base):
            with self.assertRaises(ValueError):
                local.prepare_endogenous_local_admission(base, poison)

    def test_actual_asgi_contract_readiness_and_old_identity_rejected(self) -> None:
        base = make_base()
        with patch.object(local, "prepare_bound_admission", return_value=base), \
             patch.object(bridge_mod, "prepare_bound_admission", return_value=base):
            p = local.prepare_endogenous_local_admission(base, frozen(base))
            b = local.EndogenousLocalParticipantBridge(Path("."), p)
            legacy = bridge_mod.BoundAdmissionSessionBridge(Path("."), base)
        # ASGI test application only: never __enter__, no listening port.
        with TestClient(legacy._server.config.app) as cli:
            old = cli.get("/contract").json()
        assert old["admission_commitment"] == base.admission_commitment
        assert old["public_contract_core_sha256"] == base.public_contract_core_sha256
        assert old["admission_envelope"]["qualification_only"] is True
        with TestClient(b._server.config.app) as cli:
            new = cli.get("/contract").json()
            assert new["admission_commitment"] == p.frozen.admission_commitment
            assert new["public_contract_core_sha256"] == p.frozen.public_contract_core_sha256
            assert new["transport_commitment"] == old["transport_commitment"]
            assert new["decision_schema"] == old["decision_schema"]
            assert new["admission_envelope"]["qualification_only"] is False
            # Exact old SDK is incapable of silently accepting the new local contract.
            raw_sdk = BASE_SDK.read_bytes()
            legacy_namespace = {"__name__": "_legacy_sdk_fixture"}
            exec(compile(raw_sdk, "old-sdk", "exec"), legacy_namespace)
            old_sdk = legacy_namespace["BoundAdmissionSDK"](
                "http://127.0.0.1:1", b.token, base.transport_commitment,
                p.frozen.admission_commitment, p.frozen.public_contract_core_sha256)
            try:
                with self.assertRaises(ValueError):
                    old_sdk._contract(new)
            finally:
                old_sdk.close()
            sdk_type = load_sdk_bytes(raw_sdk)
            sdk = sdk_type("http://127.0.0.1:1", b.token, base.transport_commitment,
                           p.frozen.admission_commitment, p.frozen.public_contract_core_sha256)
            try:
                sdk._contract(new)
                with self.assertRaises(ValueError):
                    sdk._contract(old)
            finally:
                sdk.close()
            headers = {"Authorization": "Bearer "+b.token, "X-MarketWorld-Bound-Fee": "v2",
                       "X-MarketWorld-Transport-Commitment": base.transport_commitment,
                       "X-MarketWorld-Terminal-Ack": "v1",
                       "X-MarketWorld-Admission": p.frozen.admission_commitment,
                       "X-MarketWorld-Contract-Core": p.frozen.public_contract_core_sha256}
            assert cli.post("/ready", headers=headers).status_code == 409
            symbols = [f"F{i:02d}" for i in range(1,21)]
            b.company_profiles = [{"symbol": s} for s in symbols]
            b.publish_history([{"day": d, "reference_ticks": [], "index_levels": []}
                               for d in range(-120,0)],
                [{"symbol": s, "day": d, "open_ticks": None, "high_ticks": None,
                  "low_ticks": None, "close_ticks": None, "trade_count": 0, "volume": 0}
                 for d in range(-120,0) for s in symbols])
            history = cli.get("/history").json()
            assert history["admission_commitment"] == p.frozen.admission_commitment
            assert cli.post("/ready", headers={**headers, "Authorization": "Bearer wrong"}).status_code == 401
            assert cli.post("/ready", headers={**headers,
                "X-MarketWorld-Admission": base.admission_commitment}).status_code == 409
            ready = cli.post("/ready", headers=headers)
            assert ready.status_code == 200
            assert ready.json()["admission_commitment"] == p.frozen.admission_commitment

    def test_receipt_categories_and_ack_without_forced_fill_or_flatness(self) -> None:
        p = fixture_local()
        buy = receipt(1, 2001, 1, 0)
        sell = receipt(2, 1999, 1, buy["remainder_after"], side="sell")
        fixtures = ((receipt_fixture([]), "no-own-fills", True),
                    (receipt_fixture([], open_buy=True), "no-own-fills", False),
                    (receipt_fixture([receipt(1,100,1,0)]), "own-fills-zero-paid-fee", False),
                    (receipt_fixture([buy,sell]), "own-fills-positive-fee", True))
        for f, category, flat in fixtures:
            outcome = local.derive_actual_local_outcome(p, **f)
            assert outcome["category"] == category
            wrapped = wrapped_terminal(p, f, outcome)
            assert wrapped["actual_terminal_settlement"]["fully_flat"] is flat
            assert (wrapped["actual_terminal_settlement"]["actual_cash_only_return"] is not None) is flat
            td = local.validate_prepared_local_terminal(p, wrapped, outcome)
            local.verify_local_actual_ack(p, wrapped, outcome, td, ack_fixture(wrapped, td))
            with self.assertRaises(CompletionRejected):
                local.verify_local_actual_ack(p, wrapped, outcome, td,
                    {**ack_fixture(wrapped, td), "actual_terminal_acknowledged": False})

    def test_new_sdk_cross_checks_full_receipt_category_before_ack(self) -> None:
        p = fixture_local()
        f = receipt_fixture([receipt(1,100,1,0)])
        rows = [wire_receipt(r) for r in f["verified_receipts"]]
        pages = [{"fills": rows, "has_more": False, "next_sequence": 501, "next_trade_index": 0}]
        state = f["terminal_fee_state"]
        state["pages_sha256"] = object_digest(pages)
        state["fee_state_sha256"] = object_digest(
            {k: v for k, v in state.items() if k != "fee_state_sha256"})
        outcome = local.derive_actual_local_outcome(p, **f)
        w = wrapped_terminal(p, f, outcome)
        mark = f["account"]["cash_minor"] + 100
        # Synthetic financial DTO only, explicitly not a real market quote.
        w["actual_mark_valuation"] = {"equity_minor": mark}
        w["actual_terminal_valuation"] = {
            "last_trade_mark_equity_minor": mark, "last_trade_mark_pnl_minor": mark-INITIAL,
            "last_trade_mark_return": (mark-INITIAL)/INITIAL,
            "fully_immediately_executable": False, "hypothetical_projection_not_actual": True,
            "quote_mark_equity_minor_x2": None, "quote_supported": False,
            "counterfactual_full_equity_minor": None,
            "counterfactual_partial_cash_minor_not_bound": f["account"]["cash_minor"],
            "counterfactual_exit_fee_minor": 0, "residual_unsold_by_instrument": {"F01": 1},
        }
        sdk_type = load_sdk_bytes(BASE_SDK.read_bytes())
        for poison in ("none", "category", "wire-digest"):
            sdk = sdk_type("http://127.0.0.1:1", "synthetic-token-not-used",
                           p.base.transport_commitment, p.frozen.admission_commitment,
                           p.frozen.public_contract_core_sha256)
            sdk.plan, sdk.binding, sdk.rate = PLAN, BINDING.record(), 5
            try:
                terminal = copy.deepcopy(w)
                if poison == "category":
                    terminal["execution_outcome"]["category"] = "own-fills-positive-fee"
                elif poison == "wire-digest":
                    terminal["execution_outcome"]["independent_own_receipts_sha256"] = object_digest(rows)
                sdk._terminal_financials(terminal, state)
                if poison != "none":
                    with self.assertRaises(ValueError):
                        sdk._pages(state, pages)
                else:
                    assert sdk._pages(state, pages) == rows
            finally:
                sdk.close()

    def test_sdk_streaming_receipt_digest_matches_multiple_committed_cuts(self) -> None:
        p = fixture_local()
        a = receipt(1,2001,1,0)
        b = receipt(2,1999,1,a["remainder_after"],side="sell")
        b["sequence"], b["executed_at"] = 30, 125
        b["order_id"] = "entrant:entrant:O2"  # valid user ID itself has prefix
        f = receipt_fixture([a,b])
        state = f["terminal_fee_state"]
        final_pages = [{"fills": [wire_receipt(b)], "has_more": False, "next_sequence": 501,
                        "next_trade_index": 0}]
        state.update(request_cursor=[21,0], pages_sha256=object_digest(final_pages))
        state["fee_state_sha256"] = object_digest(
            {k: v for k, v in state.items() if k != "fee_state_sha256"})
        outcome = local.derive_actual_local_outcome(p, **f)
        w = wrapped_terminal(p, f, outcome)
        # Minimal synthetic DTO for the SDK's independent receipt accumulator.
        # It must prove the exact canonical whole-list digest before ACK.
        sdk_type = load_sdk_bytes(BASE_SDK.read_bytes())
        sdk = sdk_type("http://127.0.0.1:1", "synthetic-token-not-used",
                       p.base.transport_commitment, p.frozen.admission_commitment,
                       p.frozen.public_contract_core_sha256)
        sdk.plan, sdk.binding, sdk.rate = PLAN, BINDING.record(), 5
        first_pages = [{"fills": [wire_receipt(a)], "has_more": False, "next_sequence": 21,
                        "next_trade_index": 0}]
        first = {"source_cut_sha256": [H], "pages_sha256": object_digest(first_pages),
                 "committed_head": 20, "next_cursor": [21,0], "current_tick": 125,
                 "market_revision": 9, "own_cumulative_paid_fee_minor": a["paid_fee_minor"],
                 "own_fee_remainder": a["remainder_after"]}
        try:
            assert sdk._pages(first, first_pages) == [wire_receipt(a)]
            sdk._advance(first)
            sdk._local_terminal = w
            assert sdk._pages(state, final_pages) == [wire_receipt(b)]
            assert b["order_id"] == "entrant:entrant:O2"
            # Distinct rows, nonzero paid fee, zero terminal holdings; exact
            # digest is checked in _pages against the server's actual outcome.
            assert sdk._receipt_count == 2 and sdk._paid == 2 and sdk._positions["F01"] == 0
        finally:
            sdk.close()

    def test_actual_account_dataclass_tuple_and_order_enum_detach_exact_wire(self) -> None:
        p = fixture_local()
        # Real AccountObservation uses tuple positions; the actual bridge
        # canonicalizes them to an exact JSON list. The original raw asdict
        # must not be rejected merely because it is not already wire JSON.
        f = receipt_fixture([],open_buy=True)
        f["account"] = asdict(AccountObservation(INITIAL,1001,INITIAL-1001,()))
        f["own_orders"] = [asdict(OwnOrderObservation(
            "open","F01",Side.BUY,1000,1,1001,841,10))]
        assert type(f["account"]["positions"]) is tuple
        outcome = local.derive_actual_local_outcome(p, **f)
        terminal = wrapped_terminal(p,f,outcome)
        assert terminal["actual_account"]["positions"] == []
        assert terminal["own_orders"][0]["side"] == "buy"
        assert outcome["category"] == "no-own-fills"
        expected = object_digest({"version":local.TERMINAL_RECORD_BINDING,
            "account":terminal["actual_account"],"own_orders":terminal["own_orders"],
            "terminal_fee_state":terminal["execution_fee_state"]})
        assert outcome["actual_terminal_records_sha256"] == expected
        local.validate_prepared_local_terminal(p,terminal,outcome)
        carry = receipt_fixture([receipt(1,100,1,0)])
        carry["account"] = asdict(AccountObservation(
            INITIAL-100,0,INITIAL-100,(PositionObservation("F01",1,0,1),)))
        outcome = local.derive_actual_local_outcome(p, **carry)
        terminal = wrapped_terminal(p,carry,outcome)
        assert terminal["actual_account"]["positions"] == [
            {"instrument_id":"F01","quantity":1,"reserved_quantity":0,"available_quantity":1}]
        assert outcome["category"] == "own-fills-zero-paid-fee"
        local.validate_prepared_local_terminal(p,terminal,outcome)

    def test_rehashed_terminal_remaining_quantity_contradiction_rejected(self) -> None:
        p = fixture_local()
        f = receipt_fixture([], open_buy=True)
        outcome = local.derive_actual_local_outcome(p, **f)
        original = wrapped_terminal(p, f, outcome)
        td = local.validate_prepared_local_terminal(p, original, outcome)
        local.verify_local_actual_ack(p, original, outcome, td, ack_fixture(original,td))
        # Same aggregate/paid activity, same open order count, but 2 shares at
        # 1000 require reserve 2002, not 1001. Rehash the outer receipt exactly.
        inner = {k:copy.deepcopy(v) for k,v in original.items()
                 if k not in bridge_mod.RECEIPT_FIELDS}
        inner["own_orders"][0]["remaining_quantity"] = 2
        poison = bridge_mod.wrap_payload(inner, p.frozen.admission_commitment,
                                         p.frozen.public_contract_core_sha256)
        poison_td = object_digest({"version": "terminal-receipt-v2",
                                   "plan_commitment": PLAN, "terminal": poison})
        with self.assertRaises(ValueError):
            local.validate_prepared_local_terminal(p, poison, outcome)
        with self.assertRaises(ValueError):
            local.verify_local_actual_ack(p, poison, outcome, poison_td,
                                          ack_fixture(poison,poison_td))

    def test_sdk_rejects_rehashed_order_reserve_terminal(self) -> None:
        p = fixture_local()
        f = receipt_fixture([],open_buy=True)
        state = f["terminal_fee_state"]
        pages = [{"fills": [], "has_more": False, "next_sequence": 501, "next_trade_index": 0}]
        state["pages_sha256"] = object_digest(pages)
        state["fee_state_sha256"] = object_digest(
            {k:v for k,v in state.items() if k!="fee_state_sha256"})
        outcome = local.derive_actual_local_outcome(p, **f)
        w = wrapped_terminal(p,f,outcome)
        w["actual_mark_valuation"] = {"equity_minor": INITIAL}
        w["actual_terminal_valuation"] = {
            "last_trade_mark_equity_minor": INITIAL, "last_trade_mark_pnl_minor": 0,
            "last_trade_mark_return": 0.0, "fully_immediately_executable": True,
            "hypothetical_projection_not_actual": True, "quote_mark_equity_minor_x2": INITIAL*2,
            "quote_supported": True, "counterfactual_full_equity_minor": INITIAL,
            "counterfactual_partial_cash_minor_not_bound": INITIAL,
            "counterfactual_exit_fee_minor": 0, "residual_unsold_by_instrument": {},
        }
        sdk_type = load_sdk_bytes(BASE_SDK.read_bytes())
        for poison in (False,True):
            sdk = sdk_type("http://127.0.0.1:1", "synthetic-token-not-used",
                           p.base.transport_commitment, p.frozen.admission_commitment,
                           p.frozen.public_contract_core_sha256)
            sdk.plan,sdk.binding,sdk.rate = PLAN,BINDING.record(),5
            try:
                terminal = copy.deepcopy(w)
                if poison:
                    terminal["own_orders"][0]["remaining_quantity"] = 2
                sdk._terminal_financials(terminal,state)
                if poison:
                    with self.assertRaises(ValueError):
                        sdk._pages(state,pages)
                else:
                    assert sdk._pages(state,pages) == []
            finally:
                sdk.close()
    def test_sdk_rejects_contradictory_current_cut_before_policy(self) -> None:
        p = fixture_local()
        f = receipt_fixture([],open_buy=True)
        state = f["terminal_fee_state"]
        sdk_type = load_sdk_bytes(BASE_SDK.read_bytes())
        # Strategy never sees a contradictory *current* verified transport
        # account. Stub only the inherited transport handoff, not local checks.
        current_state = {**state,"current_tick":121}
        current_state["fee_state_sha256"] = object_digest(
            {k:v for k,v in current_state.items() if k!="fee_state_sha256"})
        current_orders = copy.deepcopy(f["own_orders"])
        current_orders[0]["current_tick"] = 121
        valid = {"window":{"observation":{"account":f["account"]},"own_orders":current_orders},
                 "execution_fee_state":current_state,"actual_fee_receipts":[]}
        for kind in ("valid","reserve","cash","position"):
            sdk = sdk_type("http://127.0.0.1:1", "synthetic-token-not-used",
                           p.base.transport_commitment, p.frozen.admission_commitment,
                           p.frozen.public_contract_core_sha256)
            sdk.plan,sdk.binding,sdk.rate = PLAN,BINDING.record(),5
            try:
                supplied = copy.deepcopy(valid)
                if kind == "reserve":
                    supplied["window"]["own_orders"][0]["remaining_quantity"] = 2
                elif kind == "cash":
                    account = supplied["window"]["observation"]["account"]
                    account["cash_minor"] += 1
                    account["available_cash_minor"] += 1
                    fee = supplied["execution_fee_state"]
                    fee["own_cash_minor"] += 1
                    fee["available_cash_minor"] += 1
                    fee["fee_state_sha256"] = object_digest(
                        {k:v for k,v in fee.items() if k!="fee_state_sha256"})
                elif kind == "position":
                    supplied["window"]["observation"]["account"]["positions"] = [{
                        "instrument_id":"F01","quantity":1,"reserved_quantity":0,"available_quantity":1}]
                with patch.object(sdk_type.__bases__[0],"next_window",return_value=supplied):
                    if kind == "valid":
                        assert sdk.next_window() == supplied
                    else:
                        with self.assertRaises(ValueError):
                            sdk.next_window()
                        assert sdk.state == "failed"
            finally:
                sdk.close()

    def test_fake_zero_fill_cash_and_missing_181_cut_not_legal_completion(self) -> None:
        p = fixture_local()
        f = receipt_fixture([])
        f["account"]["cash_minor"] -= 1
        with self.assertRaises(CompletionRejected):
            local.derive_actual_local_outcome(p, **f)
        f = receipt_fixture([])
        f["paid_audit"]["verified_cut_count"] = 180
        with self.assertRaises(CompletionRejected):
            local.derive_actual_local_outcome(p, **f)
        f = receipt_fixture([receipt(1, 100, 1, 0)])
        f["account"]["positions"][0]["available_quantity"] = 0
        with self.assertRaises(CompletionRejected):
            local.derive_actual_local_outcome(p, **f)


if __name__ == "__main__":
    unittest.main()

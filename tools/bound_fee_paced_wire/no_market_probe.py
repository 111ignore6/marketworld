"""Synthetic no-market live loopback contract gate, real v2 transport routes."""

from __future__ import annotations
import json
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import replace
from pathlib import Path

from marketworld.evaluation.fee_settlement_trace_v2 import FeeReceiptV2
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY
from marketworld.participants.bound_fee_live_projection import BoundFeeWindowCutV2
from marketworld.runs.experiment import FeeExecutionBinding
from marketworld.scenarios.economic_trial import RUN_ID
from marketworld.scenarios.paced_bound_fee_product import (
    BoundFeePacedSessionBridge,
    bound_fee_transport_identity,
    VERSION,
    FEE_CUT_VERSION,
)
from marketworld.scenarios.product_research import digest
from marketworld.scenarios.windows import ENTRANT

BINDING = FeeExecutionBinding(2, "a" * 64, "b" * 64)
PLAN = "c" * 64
RATE = 5
RULE = "unit-share-ceil-v1"
CASH = 100001993
ACCOUNT = {"cash_minor": CASH, "reserved_cash_minor": 0, "available_cash_minor": CASH}


def seal_cut(cut):
    wire = cut.own_wire()
    body = {
        k: v
        for k, v in wire.items()
        if k
        not in (
            "receipts",
            "request_cursor",
            "next_cursor",
            "has_more",
            "cut_identity_sha256",
            "cut_sha256",
        )
    }
    identity = digest(body)
    cut = replace(cut, cut_identity_sha256=identity)
    wire = cut.own_wire()
    cut = replace(cut, cut_sha256=digest({k: v for k, v in wire.items() if k != "cut_sha256"}))
    assert cut.verify()
    return cut


def make_cut(start, end, more, receipts=(), head=8, tick=121, revision=4, **changes):
    values = dict(
        run_id=RUN_ID,
        participant_id=ENTRANT,
        fee_execution_binding=BINDING,
        fee_policy=ACCOUNT_CARRY_FEE_POLICY,
        fee_bps=RATE,
        fee_denominator=10000,
        reserve_rule=RULE,
        settlement_provenance="authoritative-committed-journal-projection-v2",
        current_tick=tick,
        market_revision=revision,
        head_sequence=head,
        head_sha256="d" * 64,
        own_cash_minor=CASH,
        reserved_cash_minor=0,
        available_cash_minor=CASH,
        own_fee_remainder=0,
        own_cumulative_paid_fee_minor=1,
        receipts=tuple(receipts),
        request_cursor=start,
        next_cursor=end,
        has_more=more,
        cut_identity_sha256="0" * 64,
        cut_sha256="0" * 64,
    )
    values.update(changes)
    return seal_cut(BoundFeeWindowCutV2(**values))


def check_raises(fn):
    try:
        fn()
    except (ValueError, RuntimeError):
        return
    raise AssertionError("unexpected owner-side admission")


def run(root):
    commit = digest(bound_fee_transport_identity(PLAN, BINDING, RATE, RULE))
    check_raises(
        lambda: BoundFeePacedSessionBridge(
            root,
            "economic-network-accounting-v2",
            PLAN,
            fee_execution_binding=BINDING,
            fee_bps=RATE,
            reserve_rule=RULE,
            expected_transport_commitment="f" * 64,
        )
    )
    bridge = BoundFeePacedSessionBridge(
        root,
        "economic-network-accounting-v2",
        PLAN,
        fee_execution_binding=BINDING,
        fee_bps=RATE,
        reserve_rule=RULE,
        expected_transport_commitment=commit,
    )
    bridge.history_view = {"synthetic_history": True}
    a = FeeReceiptV2(
        3, 0, "F01-test-buy", "F01", "entrant:buy", "buy", 3, 1, 121, 3, 0, 0, 15, False
    )
    b = FeeReceiptV2(
        6, 0, "F01-test-sell", "F01", "entrant:sell", "sell", 1997, 1, 121, 1997, 1, 15, 0, True
    )
    p1 = make_cut((1, 0), (5, 0), True, (a,))
    p2 = make_cut((5, 0), (9, 0), False, (b,))
    check_raises(lambda: bridge.freeze_fill_pages(1, 4, 8, []))
    check_raises(lambda: bridge.freeze_bound_fee_pages(1, [replace(p1, cut_sha256="f" * 64), p2]))
    check_raises(
        lambda: bridge.freeze_bound_fee_pages(
            1, [p1, make_cut((5, 0), (9, 0), False, (b,), revision=5)]
        )
    )
    check_raises(
        lambda: bridge.freeze_bound_fee_pages(
            1, [p1, make_cut((5, 0), (9, 0), False, (replace(b, paid_fee_minor=0),))]
        )
    )
    with bridge:
        base = bridge.url
        assert base
        token = {"Authorization": "Bearer " + bridge.token}

        def call(path, method="GET", body=None, headers=None):
            h = {} if headers is None else dict(headers)
            if body is not None:
                h["Content-Type"] = "application/json"
            data = None if body is None else json.dumps(body).encode()
            if method == "POST" and data is None:
                data = b""
            try:
                with urllib.request.urlopen(
                    urllib.request.Request(base + path, data=data, method=method, headers=h),
                    timeout=2,
                ) as r:
                    raw = r.read()
                    return r.status, json.loads(raw) if raw else None
            except urllib.error.HTTPError as e:
                raw = e.read()
                return e.code, json.loads(raw) if raw else None

        code, contract = call("/contract")
        assert code == 200 and contract["version"] == VERSION
        assert digest(contract["transport_identity"]) == commit
        assert "own_cash_minor" not in json.dumps(contract) and "F01-test-buy" not in json.dumps(
            contract
        )
        ready = {
            **token,
            "X-MarketWorld-Bound-Fee": "v2",
            "X-MarketWorld-Transport-Commitment": commit,
            "X-MarketWorld-Terminal-Ack": "v1",
        }
        assert call("/ready", "POST", headers=token)[0] == 400
        assert (
            call(
                "/ready", "POST", headers={**ready, "X-MarketWorld-Transport-Commitment": "e" * 64}
            )[0]
            == 409
        )
        assert (
            call(
                "/ready", "POST", headers={k: v for k, v in ready.items() if k != "Authorization"}
            )[0]
            == 401
        )
        assert call("/ready", "POST", headers=ready)[0] == 200
        bridge.clock_anchor_ns = time.perf_counter_ns()
        bridge.market_feed = [
            {"logical_tick": 121, "market_revision": 4, "projection_sha256": "e" * 64}
        ]
        pending = bridge.freeze_bound_fee_pages(1, [p1, p2])
        state = pending["execution_fee_state"]
        assert state["version"] == FEE_CUT_VERSION
        assert (
            digest({k: v for k, v in state.items() if k != "fee_state_sha256"})
            == state["fee_state_sha256"]
        )
        snap = pending["execution_updates"]["snapshot"]
        request = {
            "protocol": "marketworld-economic-window-v1",
            "round": 1,
            "tick": 121,
            "market_window": 1,
            "plan_commitment": PLAN,
            "observation": {"market_revision": 4, "account": ACCOUNT},
            **pending,
        }
        check_raises(
            lambda: bridge.decide_with_timeout({**request, "execution_fee_state": {}}, 2.0)
        )
        results = []
        thread = threading.Thread(
            target=lambda: results.append(bridge.decide_with_timeout(request, 2.0))
        )
        thread.start()
        deadline = time.monotonic() + 1
        while bridge._pending is None and time.monotonic() < deadline:
            time.sleep(0.001)
        assert bridge._pending is not None
        query = f"/private-fills?snapshot_id={snap['snapshot_id']}&round=1&observed_revision=4&sequence=5&trade_index=0"
        assert call(query, headers=token)[0] == 409
        assert call("/window")[0] == 401
        public_status, public = call("/public")
        assert (
            public_status == 200
            and "execution_fee_state" not in json.dumps(public)
            and "F01-test-buy" not in json.dumps(public)
        )
        status, w = call("/window", headers=token)
        assert status == 200 and w["execution_fee_state"] == state
        decision = {
            "protocol": request["protocol"],
            "round": 1,
            "observed_revision": 4,
            "actions": [],
        }
        assert call("/decision", "POST", decision, token)[0] == 409
        assert call(query)[0] == 401
        status, page = call(query, headers=token)
        assert status == 200
        page0 = {k: v for k, v in w["execution_updates"].items() if k != "snapshot"}
        assert page["page"] == 2 and all(page[k] == v for k, v in snap.items())
        page1 = {k: page[k] for k in ("fills", "has_more", "next_sequence", "next_trade_index")}
        assert digest([page0, page1]) == state["pages_sha256"] == snap["pages_sha256"]
        assert (
            w["transport_commitment"] == state["transport_commitment"] == commit
            and state["plan_commitment"] == PLAN
        )
        until = time.monotonic() + 0.2
        while bridge._fill_served != 2 and time.monotonic() < until:
            time.sleep(0.001)
        assert call("/decision", "POST", decision, token)[0] == 202
        thread.join(3)
        assert len(results) == 1 and bridge._accepted_fee_cursor == (9, 0)
        assert call("/decision", "POST", decision, token)[0] == 202
        assert len(bridge.fill_coverage_trace) == 1
        # Synthetic terminal state only: no 179 missing rounds or completed market claim.
        with bridge._lock:
            bridge._round = 180
            bridge._last_accepted_key = (request["protocol"], 180, 4)
        final = make_cut((9, 0), (13, 0), False, head=12, tick=841, revision=9)
        fields = bridge.prepare_bound_terminal([final])
        bridge.terminal_view = {
            **bridge.terminal_transport_fields(),
            "actual_account": ACCOUNT,
            "actual_final_tick": 841,
        }
        assert fields["final_unseen_fills"] == []
        boundaries = fields["final_fee_page_boundaries"]
        assert len(boundaries) == 1 and boundaries[0]["fill_count"] == 0
        terminal_page = {k: v for k, v in boundaries[0].items() if k != "fill_count"}
        terminal_page["fills"] = []
        assert digest([terminal_page]) == fields["execution_fee_state"]["pages_sha256"]
        terminal = []
        tt = threading.Thread(target=lambda: terminal.append(bridge.finish(180)))
        tt.start()
        deadline = time.monotonic() + 1
        while bridge._completed_rounds is None and time.monotonic() < deadline:
            time.sleep(0.001)
        assert call("/terminal")[0] == 401
        assert (
            call(
                "/terminal-ack?completed_rounds=180&terminal_sha256=" + "e" * 64,
                "POST",
                headers=token,
            )[0]
            == 409
        )
        status, view = call("/terminal", headers=token)
        assert status == 200
        ts = view["terminal_receipt_sha256"]
        assert (
            digest(
                {
                    "version": "terminal-receipt-v2",
                    "plan_commitment": PLAN,
                    "terminal": {k: v for k, v in view.items() if k != "terminal_receipt_sha256"},
                }
            )
            == ts
        )
        until = time.monotonic() + 0.2
        while bridge.terminal_served_sha256 is None and time.monotonic() < until:
            time.sleep(0.001)
        assert (
            call(
                "/terminal-ack?completed_rounds=180&terminal_sha256=" + "e" * 64,
                "POST",
                headers=token,
            )[0]
            == 409
        )
        assert (
            call("/terminal-ack?completed_rounds=180&terminal_sha256=" + ts, "POST", headers=token)[
                0
            ]
            == 200
        )
        tt.join(6)
        assert terminal == [True]
    return {
        "scope": "synthetic typed cuts over actual loopback; no market or real settlement, no official rank",
        "transport_commitment": commit,
        "public_contract_no_own_data": True,
        "legacy_readiness_rejected": True,
        "tampered_cut_rejected": True,
        "incomplete_page_decision_rejected": True,
        "exact_two_pages": True,
        "own_fee_carry_reconciled": True,
        "decision_retry_once": True,
        "terminal_digest_ack": True,
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as td:
        print(json.dumps(run(Path(td)), sort_keys=True))

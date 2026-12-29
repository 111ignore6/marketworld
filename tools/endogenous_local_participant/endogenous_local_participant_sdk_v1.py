"""Stdlib client adapter for the explicit endogenous-local-participant-v1 wire.

Load the exact earlier approved SDK bytes, not a modified/replaced dependency.
All existing page, deadline, transport, terminal digest and ACK machinery is
inherited. The old SDK file and old contract remain untouched.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

BASE_SDK_SHA256 = "58bf7c2510bd2fe0c70a782708ffa66b29a59e11f288916830b261e2737a73b5"
PROFILE = "endogenous-local-participant-v1"
CORE_VERSION = "marketworld-endogenous-local-participant-public-contract-core-v1"
ADMISSION_VERSION = "marketworld-endogenous-local-participant-admission-envelope-v1"
COMPLETION_PROFILE = "trusted-owner-bound-preview-completion-v1"
COMPLETION_POLICY = {
    "version": COMPLETION_PROFILE, "qualification_only": False,
    "trusted_owner_local": True, "ranking_eligible": False, "score_eligible": False,
    "requires_complete_independent_replay": True, "requires_actual_terminal_ack": True,
    "positive_paid_receipt_required": False,
    "outcomes": ["no-own-fills", "own-fills-zero-paid-fee", "own-fills-positive-fee"],
    "scope": "known-engineering-local-preview-not-hostile-sandbox-or-official-benchmark",
}


def load_sdk_bytes(raw: bytes) -> Any:
    """Return the versioned SDK class after exact legacy SDK byte verification."""
    if type(raw) is not bytes or hashlib.sha256(raw).hexdigest() != BASE_SDK_SHA256:
        raise ValueError("approved base SDK exact bytes differ")
    # Executed bytes were just hashed, with a non-main name; no reference
    # strategy is run and no path is reread after its hash was checked.
    ns: dict[str, Any] = {"__name__": "_approved_bound_sdk"}
    exec(compile(raw, "approved-bound-sdk", "exec"), ns)
    base = ns["BoundAdmissionSDK"]
    check, sha, digest = ns["check"], ns["sha"], ns["digest"]
    keys, match, integer = ns["keys"], ns["match"], ns["integer"]
    FAMILY, ECONOMY, VERSION = ns["FAMILY"], ns["ECONOMY"], ns["VERSION"]
    OUTER, HEADERS, PROTOCOL = ns["OUTER"], ns["HEADERS"], ns["PROTOCOL"]
    DEN, POLICY, RULE, SOURCE = ns["DEN"], ns["POLICY"], ns["RULE"], ns["SOURCE"]
    FEE_VERSION, N = ns["FEE_VERSION"], ns["N"]
    WAIT, ACK = ns["PRETERMINAL_WAIT"], ns["TERMINAL_ACK_BUDGET"]

    class EndogenousLocalParticipantSDK(base):
        """One trusted local session, same bound fee wire, distinct completion."""

        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            # Canonical list digest can be accumulated without retaining full
            # receipt rows in memory. Only seen IDs and positions are retained.
            self._receipt_sha = hashlib.sha256(b"[")
            self._receipt_count = 0
            self._receipt_ids: set[str] = set()
            self._positions: dict[str, int] = {}
            self._cash, self._turnover, self._paid, self._carry, self._positive = 100_000_000, 0, 0, 0, 0
            self._local_terminal: dict[str, Any] | None = None

        def _contract(self, c: dict[str, Any]) -> None:
            match(c, {"version": VERSION, "mode": "bound-carry-paced-accelerated-research",
                "model": FAMILY, "model_family": FAMILY, "economic_profile": ECONOMY,
                "research_only": True, "ranking_eligible": False, "score_eligible": False,
                "market_windows": 720, "decisions": N, "actual_decision_budget_seconds": 2,
                "preterminal_readiness_wait_seconds": WAIT, "terminal_ack_budget_seconds": ACK,
                "preterminal_status_route": "/status", "terminal_receipt_protocol": "terminal-receipt-v2",
                "private_fill_paging_protocol": "same-window-private-fill-v1",
                "transport_commitment": self.transport, "admission_commitment": self.admission,
                "public_contract_core_sha256": self.core,
                "admission_receipt_version": OUTER, "admission_readiness_headers": HEADERS})
            check(c["research_only"] is True and c["ranking_eligible"] is False
                  and c["score_eligible"] is False
                  and c["market_depth"]["version"] == "aggregate-top-depth-v1",
                  "unexpected local participant capabilities")
            plan, i = c["plan_commitment"], c["transport_identity"]
            co, a = c["public_contract_core"], c["admission_envelope"]
            check(sha(plan) and digest(i) == self.transport and digest(co) == self.core
                  and digest(a) == self.admission, "external local commitment mismatch")
            common = {"plan_commitment": plan, "fee_policy": POLICY, "fee_denominator": DEN,
                      "reserve_rule": RULE, "settlement_provenance": SOURCE}
            expected = {**common, "version": "marketworld-bound-carry-paced-transport-v2",
                "aggregate_top_depth": "aggregate-top-depth-v1",
                "private_fill_paging": "same-window-private-fill-v1", "private_fee_cut": FEE_VERSION,
                "cutoff_identity": "committed-head-sha-tick-revision-inclusive-request-exclusive-next-v2",
                "terminal_receipt": "terminal-receipt-v2",
                "completion_evidence": "outer-asgi-final-body-success-v1",
                "readiness_capability": "v2", "decision_protocol": PROTOCOL,
                "actual_decision_budget_seconds": 2}
            keys(i, set(expected)|{"fee_execution_binding", "fee_bps", "source_sha256"})
            match(i, expected)
            b, rate = i["fee_execution_binding"], i["fee_bps"]
            keys(b, {"schema_version", "manifest_sha256", "edition_sha256"})
            check(type(b["schema_version"]) is int and b["schema_version"] == 2
                  and sha(b["manifest_sha256"]) and sha(b["edition_sha256"])
                  and integer(rate) and rate == 5,
                  "exact local fee binding/rate invalid")
            check(type(i["source_sha256"]) is dict and i["source_sha256"]
                  and all(sha(x) for x in i["source_sha256"].values()), "source hash invalid")
            match(c["fee_execution"], {"binding": b, "fee_policy": POLICY, "fee_bps": rate,
                "fee_denominator": DEN, "reserve_rule": RULE, "settlement": SOURCE,
                "private_fill_cut_version": FEE_VERSION})
            e = {"version": CORE_VERSION, "fee_wire_version": VERSION,
                "admission_payload_version": OUTER, "model_family": FAMILY, "economic_profile": ECONOMY,
                "plan_commitment": plan, "transport_commitment": self.transport,
                "fee_execution_binding": b, "market_windows": 720, "decisions": N, "decision_stride": 4,
                "actual_decision_budget_seconds": 2, "preterminal_readiness_wait_seconds": WAIT,
                "terminal_ack_budget_seconds": ACK, "preterminal_status_route": "/status",
                "nominal_market_period_seconds": 5, "nominal_decision_period_seconds": 20,
                "decision_schema": c["decision_schema"],
                "role_sizing": {"policy": "role-notional-sizing-v1", "activation_logical_tick": 121},
                "momentum_anchor": {"policy": "prior-traded-close-v1", "activation_logical_tick": 121},
                "aggregate_top_depth": True, "same_window_private_fill_pages": True,
                "own_paid_fee_remainder": True, "terminal_receipt": "terminal-receipt-v2",
                "terminal_failure_retention": "terminal-failure-private-v1", "readiness_headers": HEADERS,
                "public_payload_scope": "released-market-depth-history-only; private-own-fact-and-fees-in-decision",
                "ranking_eligible": False, "score_eligible": False,
                "participant_profile": PROFILE, "trusted_owner_local": True, "qualification_only": False,
                "terminal_completion_profile": COMPLETION_POLICY}
            local_co = {"participant_profile", "trusted_owner_local", "qualification_only",
                "endogenous_actor_policy_sha256", "terminal_completion_profile",
                "internal_base_contract_core_sha256", "internal_base_admission_commitment"}
            keys(co, set(e)|{"private_core_commitment", "risk_policy_sha256"}|local_co)
            match(co, e)
            check(co["trusted_owner_local"] is True and co["qualification_only"] is False
                  and c["role_sizing"] == co["role_sizing"]
                  and c["momentum_anchor"] == co["momentum_anchor"]
                  and digest(co["terminal_completion_profile"]) == digest(COMPLETION_POLICY)
                  and all(sha(co[k]) for k in ("risk_policy_sha256",
                    "endogenous_actor_policy_sha256", "internal_base_contract_core_sha256",
                    "internal_base_admission_commitment")), "local policy links invalid")
            pr = co["private_core_commitment"]
            keys(pr, {"version", "profile", "core_sha256", "seed_commitment",
                      "ranking_eligible", "score_eligible"})
            match(pr, {"version": "marketworld-integrated-admission-v1",
                "profile": "endogenous-public-value-v1", "core_sha256": plan,
                "ranking_eligible": False, "score_eligible": False})
            check(sha(pr["seed_commitment"]), "seed commitment invalid")
            expected_a = {"version": ADMISSION_VERSION, "qualification_only": False,
                "core_sha256": plan, "manifest_sha256": b["manifest_sha256"],
                "fee_edition_sha256": b["edition_sha256"], "transport_commitment": self.transport,
                "public_contract_core_sha256": self.core, "risk_policy_sha256": co["risk_policy_sha256"],
                "ranking_eligible": False, "score_eligible": False, "participant_profile": PROFILE,
                "trusted_owner_local": True,
                "endogenous_actor_policy_sha256": co["endogenous_actor_policy_sha256"],
                "terminal_completion_profile_sha256": digest(COMPLETION_POLICY),
                "internal_base_admission_commitment": co["internal_base_admission_commitment"]}
            keys(a, set(expected_a)|{"source_lock_sha256", "bound_config_fingerprint",
                                     "risk_execution_sha256"})
            match(a, expected_a)
            check(a["trusted_owner_local"] is True and a["qualification_only"] is False
                  and a["ranking_eligible"] is False and a["score_eligible"] is False
                  and all(sha(a[k]) for k in ("source_lock_sha256", "bound_config_fingerprint",
                                               "risk_execution_sha256")), "local admission scope invalid")
            # Reconstruct the actual internally committed base *endogenous* core;
            # do not substitute the legacy actor profile or authorize self-advertised IDs.
            base_co = {k: v for k, v in co.items() if k not in local_co}
            base_co["version"] = ns["CORE"]
            check(digest(base_co) == co["internal_base_contract_core_sha256"],
                  "internal base contract digest differs")
            local_a = {"participant_profile", "trusted_owner_local", "endogenous_actor_policy_sha256",
                       "terminal_completion_profile_sha256", "internal_base_admission_commitment"}
            base_a = {k: v for k, v in a.items() if k not in local_a}
            base_a.update(version=ns["ADMISSION"], qualification_only=True,
                          public_contract_core_sha256=co["internal_base_contract_core_sha256"])
            check(digest(base_a) == a["internal_base_admission_commitment"],
                  "internal base admission digest differs")
            self.plan, self.binding, self.rate = plan, copy.deepcopy(b), rate
            self.preterminal_wait = co["preterminal_readiness_wait_seconds"]
            self.terminal_ack_budget = co["terminal_ack_budget_seconds"]

        def _terminal_financials(self, v: dict[str, Any], s: dict[str, Any]) -> None:
            match(v, {"participant_profile": PROFILE,
                      "terminal_completion_profile": COMPLETION_PROFILE,
                      "status": "bound-local-preview-independently-replayed"})
            # Reuse the exact old financial/coverage checks, not its old status
            # label. The inherited finish hashes the *unmodified* local payload.
            super()._terminal_financials(
                {**v, "status": "bound-full-accelerated-independently-replayed"}, s)
            check(type(v.get("execution_outcome")) is dict, "missing local actual receipt outcome")
            self._local_terminal = copy.deepcopy(v)

        def _pages(self, s: dict[str, Any], pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
            receipts = super()._pages(s, pages)
            for r in receipts:
                check(r["trade_id"] not in self._receipt_ids
                      and r["remainder_before"] == self._carry,
                      "duplicate own receipt or carry continuity mismatch")
                self._receipt_ids.add(r["trade_id"])
                for_data = json.dumps(r, sort_keys=True, separators=(",", ":"),
                                      ensure_ascii=True, allow_nan=False).encode()
                if self._receipt_count:
                    self._receipt_sha.update(b",")
                self._receipt_sha.update(for_data)
                self._receipt_count += 1
                n, fee, symbol = r["notional_minor"], r["paid_fee_minor"], r["instrument_id"]
                self._carry = r["remainder_after"]
                self._turnover += n
                self._paid += fee
                self._positive += int(fee > 0)
                side = 1 if r["side"] == "buy" else -1
                self._positions[symbol] = self._positions.get(symbol, 0) + side*r["quantity"]
                self._cash -= side*n + fee
                check(self._cash >= 0 and self._positions[symbol] >= 0,
                      "actual receipt cash/holding below zero")
            if s["current_tick"] != 841:
                return receipts
            # Inherited finish calls this after reading actual terminal pages
            # but BEFORE acknowledging the terminal digest.
            check(self._local_terminal is not None, "local terminal before actual receipt pages")
            v = self._local_terminal
            count, turnover, paid, carry, cash = (
                self._receipt_count, self._turnover, self._paid, self._carry, self._cash)
            finalized = self._receipt_sha.copy()
            finalized.update(b"]")
            category = ("no-own-fills" if not count else "own-fills-positive-fee" if paid
                        else "own-fills-zero-paid-fee")
            expected = {"version": "marketworld-bound-local-preview-actual-outcome-v1",
                "terminal_completion_profile": COMPLETION_PROFILE, "category": category,
                "plan_commitment": self.plan, "transport_commitment": self.transport,
                "fee_execution_binding_sha256": digest(self.binding),
                "actual_own_receipt_count": count, "actual_own_turnover_minor": turnover,
                "actual_positive_paid_receipts": self._positive, "actual_own_paid_fee_minor": paid,
                "actual_own_fee_remainder": carry, "actual_cash_minor": cash,
                "actual_positions": {k: q for k, q in self._positions.items() if q},
                "actual_open_order_count": len(v["own_orders"]),
                "independent_own_receipts_sha256": finalized.hexdigest(),
                "ranking_eligible": False, "score_eligible": False}
            outcome = v["execution_outcome"]
            keys(outcome, set(expected)|{"independent_terminal_fee_state_sha256"})
            match(outcome, expected)
            check(sha(outcome["independent_terminal_fee_state_sha256"])
                  and cash == v["actual_account"]["cash_minor"] == s["own_cash_minor"]
                  and expected["actual_positions"] == v["actual_terminal_settlement"]["positions"]
                  and paid == s["own_cumulative_paid_fee_minor"] and carry == s["own_fee_remainder"],
                  "local outcome differs from independently received actual own receipts")
            return receipts

    return EndogenousLocalParticipantSDK


def load_sdk(path: Path) -> Any:
    return load_sdk_bytes(path.read_bytes())

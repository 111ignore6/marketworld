"""Independent reducer synthetic multi-leg counterexample, and read-only existing bound opening.
No market runs or new DB. Synthetic positive fills are explicitly not actual exchange evidence.
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import FrozenInstanceError, asdict
from pathlib import Path
from unittest.mock import patch

from marketworld.evaluation.fee_settlement_trace_v2 import (
    FeeSettlementTraceV2,
    FeeTraceIdentityV2,
    _Reducer,
    project_carry_fee,
)
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import config_fingerprint
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2,
    build_fee_execution_edition,
    canonical_edition,
    canonical_manifest,
    manifest_to_config,
)
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import InitManifest
from marketworld.storage.wire_schema import TRADES


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def fixture():
    genesis = InitManifest.model_validate(
        {
            "run_id": "synthetic-fee-trace",
            "seed": 1,
            "duration_ticks": 125,
            "fee_bps": 5,
            "equity_sample_interval_ticks": 1,
            "instruments": [
                {"instrument_id": "F01", "name": "one", "initial_price_ticks": 1972},
                {"instrument_id": "F02", "name": "two", "initial_price_ticks": 1000},
            ],
            "participants": [
                {"participant_id": "A", "cash_minor": 100000, "positions": {"F02": 10}},
                {"participant_id": "B", "cash_minor": 100000, "positions": {"F01": 10}},
                {
                    "participant_id": "C",
                    "cash_minor": 100000,
                    "positions": {"F01": 6, "F02": 5},
                    "scopes": ["market:trade"],
                },
            ],
        }
    )
    manifest = FeePolicyInitManifestV2(
        schema_version=2, fee_policy=ACCOUNT_CARRY_FEE_POLICY, genesis=genesis
    )
    raw = canonical_manifest(manifest)
    source = sha(b"synthetic-fixture-source")
    plan = sha(b"synthetic-fixture-plan")
    ed = canonical_edition(
        build_fee_execution_edition(
            manifest, economic_plan_sha256=plan, actual_source_sha256=source
        )
    )
    context = PreparedFeeExecution(raw, ed, sha(ed), plan, source)
    rows = []
    normalized = []

    def event(
        kind, payload, *, tick=0, pid=None, aid=None, accepted=None, trades=(), response=None
    ):
        seq = len(rows) + 1
        prev = rows[-1]["event_hash"] if rows else None
        eh = hashlib.sha256(str(seq).encode()).digest()
        rows.append(
            {
                "sequence": seq,
                "tick": tick,
                "event_type": kind,
                "participant_id": pid,
                "action_id": aid,
                "accepted": accepted,
                "request_hash": RunManager._request_fingerprint(payload)
                if pid is not None and aid is not None
                else None,
                "payload": payload,
                "response": response,
                "previous_hash": prev,
                "event_hash": eh,
                "trades": list(trades),
            }
        )
        for idx, t in enumerate(trades):
            normalized.append(
                tuple(
                    ({"run_id": genesis.run_id, "sequence": seq, "trade_index": idx, **t})[k]
                    for k, _ in TRADES
                )
            )

    event("run_created", RunManager._config_payload(context.config))
    for p in genesis.participants:
        event(
            "participant_registered",
            {
                "participant_id": p.participant_id,
                "initial_cash_minor": p.cash_minor,
                "initial_positions": p.positions,
                "scopes": p.scopes,
                "token_hash": sha((p.participant_id + "-fixture").encode()),
            },
        )
    event("start", {}, response={"status": "running"})
    event("advance", {"until_tick": 1, "max_events": None}, tick=1, response={"status": "running"})

    def order(pid, oid, sym, side, price, qty, trades=(), accepted=True, tick=1):
        event(
            "submit_order",
            {
                "action_type": "submit_order",
                "order_id": oid,
                "instrument_id": sym,
                "side": side,
                "price_ticks": price,
                "quantity": qty,
                "expected_revision": None,
            },
            tick=tick,
            pid=pid,
            aid=oid,
            accepted=accepted,
            trades=trades,
        )

    def trade(tid, sym, buy, sell, price, qty, bid, ask, tick):
        return {
            "trade_id": tid,
            "instrument_id": sym,
            "buyer_id": buy,
            "seller_id": sell,
            "price_ticks": price,
            "quantity": qty,
            "buy_order_id": bid,
            "sell_order_id": ask,
            "executed_at": tick,
        }

    order("B", "b1", "F01", "sell", 1972, 2)
    order("C", "c1", "F01", "sell", 1972, 2)
    order(
        "A",
        "a1",
        "F01",
        "buy",
        1972,
        3,
        [
            trade("F01-1", "F01", "A", "B", 1972, 2, "a1", "b1", 1),
            trade("F01-2", "F01", "A", "C", 1972, 1, "a1", "c1", 1),
        ],
    )
    event(
        "cancel_order",
        {"action_type": "cancel_order", "order_id": "c1", "expected_revision": None},
        tick=1,
        pid="C",
        aid="cancel-c1",
        accepted=True,
    )
    event("advance", {"until_tick": 2, "max_events": None}, tick=2, response={"status": "running"})
    order("A", "a2", "F02", "sell", 1000, 1, tick=2)
    order(
        "B",
        "b2",
        "F02",
        "buy",
        1000,
        1,
        [trade("F02-1", "F02", "B", "A", 1000, 1, "b2", "a2", 2)],
        tick=2,
    )
    order("A", "a3", "F01", "buy", 1900, 2, tick=2)
    order("C", "bad", "F01", "buy", 1972, 999, accepted=False, tick=2)
    event("checkpoint_created", {}, tick=2)
    return context, rows, normalized


def scan(context, rows, normalized):
    r = _Reducer(context.genesis(), context.config)
    n = iter(normalized)
    receipts = []
    for event in rows:
        receipts.extend(r.apply(event, n))
    if next(n, None) is not None:
        raise StorageError("extra normalized row")
    return r, r.cut(), receipts


class FixtureStore:
    def __init__(self, context, rows, normalized):
        self.context = context
        self.rows = rows
        self.normalized = normalized
        self.tokens = {
            sha((p.participant_id + "-fixture").encode()): {
                "participant_id": p.participant_id,
                "run_id": context.config.run_id,
                "token_hash": bytes.fromhex(sha((p.participant_id + "-fixture").encode())),
                "scopes": p.scopes,
            }
            for p in context.genesis().participants
        }

    def participant_by_token_hash(self, digest):
        return self.tokens.get(digest.hex())

    def iter_checkpoint_journal_trade_rows(self, _, through):
        return iter(r for r in self.normalized if r[1] <= through)

    def iter_timeline(self, _, include_trades=True):
        return iter(self.rows)

    def timeline_record(self, _, seq, include_trades=True):
        return self.rows[seq - 1] if 0 < seq <= len(self.rows) else None


def main(real_opening):
    c, rows, normalized = fixture()
    r, cut, receipts = scan(c, rows, normalized)
    a, b, d = cut.accounts
    assert (a.account_id, b.account_id, d.account_id) == ("A", "B", "C")
    assert (
        a.cash_minor,
        a.positions,
        a.fee_remainder,
        a.cumulative_paid_fee_minor,
        a.cumulative_turnover_minor,
        a.reserved_cash_minor,
    ) == (95081, (("F01", 3), ("F02", 9)), 4580, 3, 6916, 3802)
    assert (
        b.cash_minor,
        b.positions,
        b.fee_remainder,
        b.cumulative_paid_fee_minor,
        b.cumulative_turnover_minor,
    ) == (102942, (("F01", 8), ("F02", 1)), 4720, 2, 4944)
    assert (
        d.cash_minor,
        d.positions,
        d.fee_remainder,
        d.cumulative_paid_fee_minor,
        d.cumulative_turnover_minor,
        d.reserved_positions,
    ) == (101972, (("F01", 5), ("F02", 5)), 9860, 0, 1972, ())
    assert (
        cut.system_fee_revenue_minor == 5
        and cut.trade_count == 3
        and cut.journal_entries == 6
        and len(receipts) == 6
        and sum(x.passive for _, x in receipts) == 3
    )
    own = [x for aid, x in receipts if aid == "A"]
    assert [
        (x.side, x.trade_index, x.paid_fee_minor, x.remainder_before, x.remainder_after, x.passive)
        for x in own
    ] == [
        ("buy", 0, 1, 0, 9720, False),
        ("buy", 1, 1, 9720, 9580, False),
        ("sell", 0, 1, 9580, 4580, True),
    ]
    assert project_carry_fee(1972, 5, 9860) == (1, 9720) and project_carry_fee(1972, 5, 0) == (
        0,
        9860,
    )
    try:
        cut.accounts[0].cash_minor = 1
    except FrozenInstanceError:
        pass
    else:
        raise AssertionError("mutable cut")
    denied = []

    def refuses(name, fn):
        try:
            fn()
        except (ValueError, StorageError, PermissionError):
            denied.append(name)
        else:
            raise AssertionError("accepted invalid " + name)

    for name, modify in (
        ("duplicate_action", lambda r, t: r[7].update(action_id="b1", participant_id="B")),
        ("duplicate_accepted_order", lambda r, t: r[7]["payload"].update(order_id="b1")),
        ("bad_normalized_index", lambda r, t: t.__setitem__(1, t[1][:2] + (0,) + t[1][3:])),
        ("missing_normalized_fill", lambda r, t: t.pop()),
        ("extra_normalized_fill", lambda r, t: t.append(t[-1])),
        ("broken_predecessor", lambda r, t: r[8].update(previous_hash=b"0" * 32)),
        (
            "duplicate_trade_id",
            lambda r, t: (
                r[8]["trades"][1].update(trade_id="F01-1"),
                t.__setitem__(1, t[1][:3] + ("F01-1",) + t[1][4:]),
            ),
        ),
        (
            "wrong_passive_owner",
            lambda r, t: (
                r[8]["trades"][0].update(seller_id="C"),
                t.__setitem__(0, t[0][:6] + ("C",) + t[0][7:]),
            ),
        ),
        (
            "wrong_passive_price",
            lambda r, t: (
                r[8]["trades"][0].update(price_ticks=1971),
                t.__setitem__(0, t[0][:7] + (1971,) + t[0][8:]),
            ),
        ),
        ("rejected_order_trade", lambda r, t: r[8].update(accepted=False)),
        ("accepted_cancel_wrong_owner", lambda r, t: r[9].update(participant_id="A")),
    ):
        rr = copy.deepcopy(rows)
        tt = copy.deepcopy(normalized)
        modify(rr, tt)
        # Preserve legitimate re-hash of altered action payload so guard tests are specific.
        for event in rr:
            if event["action_id"] is not None:
                event["request_hash"] = RunManager._request_fingerprint(event["payload"])
        refuses(name, lambda rr=rr, tt=tt: scan(c, rr, tt))
    refuses(
        "legacy_config_rejected", lambda: _Reducer(c.genesis(), manifest_to_config(c.genesis()))
    )
    # Exercise actual own private projection logic and cut iterator over synthetic
    # verified-fixture rows. Only snapshot guard mocked; no DB or auth server.
    trace = object.__new__(FeeSettlementTraceV2)
    trace._config = c.config
    trace._genesis = c.genesis()
    trace._store = FixtureStore(c, rows, normalized)
    trace._closed = False
    trace.start_sequence = 5
    trace._identity = FeeTraceIdentityV2(
        c.config.run_id,
        c.config.fee_execution_binding,
        config_fingerprint(c.config),
        c.expected_actual_source_sha256,
        c.expected_economic_plan_sha256,
        c.config.fee_policy,
        5,
        10000,
        len(rows),
        rows[-1]["event_hash"].hex(),
    )
    trace._head_cut = cut
    with patch.object(trace, "_check_snapshot", return_value=None):
        cuts = list(trace.iter_cuts((5, 9, len(rows))))
        assert [x.trade_count for x in cuts] == [0, 2, 3]
        assert cuts[-1] == cut and trace.cut_at(9) == cuts[1]
        refuses("duplicate_cut", lambda: list(trace.iter_cuts((5, 5))))
        p1 = trace.private_fee_receipts("A-fixture", limit=1)
        assert p1.receipts == (own[0],) and p1.has_more
        refuses(
            "continuation_missing_head",
            lambda: trace.private_fee_receipts(
                "A-fixture", sequence=p1.next_sequence, trade_index=p1.next_trade_index, limit=1
            ),
        )
        args = dict(
            through_sequence=p1.through_sequence,
            expected_snapshot_head_sha256=p1.snapshot_head_sha256,
        )
        p2 = trace.private_fee_receipts(
            "A-fixture", sequence=p1.next_sequence, trade_index=p1.next_trade_index, limit=1, **args
        )
        assert p2.receipts == (own[1],) and p2.has_more
        p3 = trace.private_fee_receipts(
            "A-fixture", sequence=p2.next_sequence, trade_index=p2.next_trade_index, limit=1, **args
        )
        assert p3.receipts == (own[2],) and not p3.has_more
        other = trace.private_fee_receipts("B-fixture")
        assert len(other.receipts) == 2 and all(x.order_id.startswith("b") for x in other.receipts)
        refuses("unauthorized_token", lambda: trace.private_fee_receipts("invalid"))
        refuses("actual_missing_observation_scope", lambda: trace.private_fee_receipts("C-fixture"))
        refuses(
            "wrong_head_cursor",
            lambda: trace.private_fee_receipts(
                "A-fixture",
                sequence=p1.next_sequence,
                trade_index=p1.next_trade_index,
                through_sequence=p1.through_sequence,
                expected_snapshot_head_sha256="0" * 64,
            ),
        )
        refuses(
            "invalid_index_cursor",
            lambda: trace.private_fee_receipts("A-fixture", sequence=9, trade_index=7, **args),
        )
        refuses(
            "future_cursor",
            lambda: trace.private_fee_receipts("A-fixture", sequence=len(rows) + 2, **args),
        )
    actual = None
    if real_opening:
        p = Path(real_opening)
        db = p / "opening.db"
        pre = json.loads((p / "preregistered.json").read_bytes())
        before = sha(db.read_bytes())
        context = PreparedFeeExecution(
            (p / "manifest.json").read_bytes(),
            (p / "edition.json").read_bytes(),
            pre["edition_sha256"],
            pre["economic_fixture_sha256"],
            pre["source_sha256"],
        )
        with FeeSettlementTraceV2(db, context) as tr:
            terminal = tr.cut_at(6)
            assert (
                terminal.trade_count == 0
                and terminal.system_fee_revenue_minor == 0
                and terminal.journal_entries == 2
            )
            assert [
                (x.account_id, x.cash_minor, x.positions, x.fee_remainder, x.reserved_cash_minor)
                for x in terminal.accounts
            ] == [("A", 31567, (), 0, 0), ("B", 100000, (("F01", 7),), 0, 0)]
            assert [x.sequence for x in tr.iter_cuts((5, 6))] == [5, 6]
            actual = {
                "scope": (
                    "previously generated committed bound opening DB read-only; "
                    "0 trades, no new market"
                ),
                "identity": asdict(tr.identity),
                "cut": asdict(terminal),
                "db_sha256": before,
            }
        assert sha(db.read_bytes()) == before
    print(
        json.dumps(
            {
                "scope": (
                    "independent reducer pure synthetic 3 actual-shaped trades/6 legs; "
                    "own projection mocked fixed snapshot; optional existing actual bound "
                    "opening DB read-only, NO new market or database"
                ),
                "synthetic_own_A_receipts": [asdict(x) for x in own],
                "synthetic_terminal_cut": asdict(cut),
                "negative_cases_rejected": denied,
                "existing_actual_bound_opening": actual,
                "ranking_eligible": False,
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    import sys

    main(sys.argv[1] if len(sys.argv) > 1 else None)

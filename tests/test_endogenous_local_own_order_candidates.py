"""Pure active-order candidate parity and lookup-count tests, no market/DB."""
from __future__ import annotations

import unittest
from types import SimpleNamespace

from marketworld.market.models import Side
from marketworld.participants.service import OpenOrderNotFoundError, OwnOrderObservation
from marketworld.scenarios import bound_operator_runtime as runtime


class FakeScopedManager:
    def __init__(self, principal: object) -> None:
        self.principal = principal
        self.live: dict[str, tuple[Side, int, int]] = {}
        self.tick, self.revision, self.calls = 121, 1, 0
        self.fail_id: str | None = None

    def own_order(self, principal: object, durable_id: str) -> OwnOrderObservation:
        assert principal is self.principal and durable_id.startswith("entrant:")
        self.calls += 1
        oid = durable_id.removeprefix("entrant:")
        if oid == self.fail_id:
            raise RuntimeError("synthetic stale committed head")
        if oid not in self.live:
            raise OpenOrderNotFoundError("synthetic scoped inactive order")
        side, price, qty = self.live[oid]
        reserve = qty * (price + (price*5 + 9999)//10000) if side is Side.BUY else 0
        return OwnOrderObservation(durable_id, "F01", side, price, qty, reserve,
                                   self.tick, self.revision)


class CandidatePruneTests(unittest.TestCase):
    def test_same_order_wire_for_rejected_partial_cancel_unresolved_full_and_new(self) -> None:
        principal = SimpleNamespace(run_id="synthetic", participant_id="entrant")
        old, new = FakeScopedManager(principal), FakeScopedManager(principal)
        all_ids: set[str] = set()
        candidates: set[str] = set()
        cases = (
            # actual rejected/filled IDs absent, partial and working still live
            ({"rejected", "filled", "partial", "working", "cancel-unresolved"},
             {"partial": (Side.BUY,1001,2), "working": (Side.BUY,1200,1),
              "cancel-unresolved": (Side.SELL,1000,3)}),
            # successful cancellation removed, failed cancel remains live,
            # partial remaining quantity updated, new live and rejected IDs
            ({"new", "rejected2"},
             {"partial": (Side.BUY,1001,1), "cancel-unresolved": (Side.SELL,1000,3),
              "new": (Side.BUY,1111,2)}),
            # partial fully filled, unresolved cancel now actually absent,
            # another new order fully filled in its submission round
            ({"late-filled"}, {"new": (Side.BUY,1111,1)}),
            (set(), {}),
        )
        for n, (submitted, live) in enumerate(cases):
            all_ids.update(submitted)
            candidates.update(submitted)
            for m in (old,new):
                m.live = live
                m.tick, m.revision = 121+4*n, 10+n
            expected = runtime._actual_own_orders(old, principal, all_ids)
            actual = runtime._actual_own_orders(new, principal, candidates,
                                                prune_inactive=True)
            assert actual == expected
            assert candidates == set(live)
            if "cancel-unresolved" in live:
                assert "cancel-unresolved" in candidates
        assert all_ids == set().union(*(x[0] for x in cases))
        assert candidates == set() and new.calls < old.calls

    def test_no_partial_pruning_after_other_scoped_lookup_failure(self) -> None:
        principal = SimpleNamespace(run_id="synthetic", participant_id="entrant")
        m = FakeScopedManager(principal)
        m.fail_id = "z-stale"
        ids = {"a-actually-inactive", "z-stale"}
        with self.assertRaises(RuntimeError):
            runtime._actual_own_orders(m,principal,ids,prune_inactive=True)
        assert ids == {"a-actually-inactive","z-stale"}

    def test_historical_lookup_work_for_five_immediate_inactive_submits_per_round(self) -> None:
        principal = SimpleNamespace(run_id="synthetic", participant_id="entrant")
        old,new = FakeScopedManager(principal), FakeScopedManager(principal)
        historical: set[str] = set()
        candidates: set[str] = set()
        # 180 formal decisions followed by terminal observation; first cut
        # has zero IDs. All synthetic submitted IDs prove inactive on next cut.
        for n in range(181):
            if n:
                submitted = {f"round-{n}-{j}" for j in range(5)}
                historical.update(submitted)
                candidates.update(submitted)
            assert runtime._actual_own_orders(old,principal,historical) == []
            assert runtime._actual_own_orders(new,principal,candidates,prune_inactive=True) == []
        assert old.calls == 81_450
        assert new.calls == 900
        assert len(historical) == 900 and not candidates


if __name__ == "__main__":
    unittest.main()

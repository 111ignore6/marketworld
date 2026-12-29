"""Pure parity/scan-count probe with synthetic in-memory fee trace, no market."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from marketworld.evaluation import endogenous_local_fee_pages as stream
from marketworld.evaluation import fee_settlement_trace_v2 as old


class FakeReducer:
    def __init__(self, *_args):
        pass
    def cut(self):
        return "exact-fixed-head"


class FakeTrace:
    private_fee_receipts = old.FeeSettlementTraceV2.private_fee_receipts
    def __init__(self, count: int):
        self.head_sequence = 2048
        self.start_sequence = 1
        self.head_sha256 = "a" * 64
        self._head_cut = "exact-fixed-head"
        self._config = SimpleNamespace(
            run_id="fixture", fee_execution_binding="fixture", fee_policy="fixture", fee_bps=5,
        )
        self._genesis = SimpleNamespace(participants=[SimpleNamespace(participant_id="entrant")])
        self._store = SimpleNamespace(
            participant_by_token_hash=lambda h: dict(token_hash=h, run_id="fixture",
                scopes=[old.RunManager.OBSERVATION_SCOPE], participant_id="entrant"),
            timeline_record=lambda *_args, **_kw: {"trades": [None, None, None]},
        )
        self.count = count
        self.visits = 0
        self.calls = 0

    def _check_snapshot(self):
        pass

    def _scan(self, reducer, through):
        self.calls += 1
        for seq in range(1, through + 1):
            self.visits += 1
            rs = [("other", SimpleNamespace(sequence=seq, trade_index=0))]
            # Two own receipts per event, allowing a page cut within one event.
            for index in (1, 2):
                if 2 * (seq - 1) + index <= self.count:
                    rs.append(("entrant", SimpleNamespace(sequence=seq, trade_index=index)))
            yield seq, tuple(rs)


class StreamingTests(unittest.TestCase):
    def test_exact_legacy_pages_and_one_scan(self):
        with patch.object(old, "_Reducer", FakeReducer), patch.object(stream, "_Reducer", FakeReducer):
            for count in (0, 1, 255, 256, 257, 512, 513, 1025):
                with self.subTest(count=count):
                    legacy = FakeTrace(count)
                    expected = []
                    seq = 1
                    idx = 0
                    while True:
                        page = legacy.private_fee_receipts(
                            "fixture", sequence=seq, trade_index=idx, limit=256,
                            through_sequence=legacy.head_sequence,
                            expected_snapshot_head_sha256=legacy.head_sha256,
                        )
                        expected.append(page)
                        if not page.has_more:
                            break
                        seq, idx = page.next_sequence, page.next_trade_index
                    candidate = FakeTrace(count)
                    actual = list(stream.iter_local_final_fee_pages(candidate, "fixture",
                        expected_snapshot_head_sha256=candidate.head_sha256))
                    self.assertEqual(actual, expected)
                    self.assertEqual(sum(len(x.receipts) for x in actual), count)
                    self.assertEqual(actual[-1].next_sequence, candidate.head_sequence + 1)
                    self.assertFalse(actual[-1].has_more)
                    self.assertEqual(candidate.calls, 1)
                    self.assertEqual(candidate.visits, candidate.head_sequence)
                    self.assertEqual(legacy.calls, max(1, (count + 255) // 256))

    def test_bounded_buffer_and_mid_event_inclusive_cursor(self):
        with patch.object(stream, "_Reducer", FakeReducer):
            t = FakeTrace(7)
            gen = stream.iter_local_final_fee_pages(t, "fixture", limit=3,
                expected_snapshot_head_sha256=t.head_sha256)
            first = next(gen)
            self.assertEqual(len(first.receipts), 3)
            self.assertEqual((first.next_sequence, first.next_trade_index), (2, 2))
            self.assertEqual(t.visits, 2)  # only enough for 3 + 1 lookahead
            rest = list(gen)
            self.assertEqual(rest[0].receipts[0].sequence, 2)
            self.assertEqual(rest[0].receipts[0].trade_index, 2)
            self.assertEqual(t.visits, t.head_sequence)
            self.assertTrue(all(len(x.receipts) <= 3 for x in rest))

    def test_bad_authorization_or_head_rejected_before_scan(self):
        with patch.object(stream, "_Reducer", FakeReducer):
            t = FakeTrace(1)
            with self.assertRaises(PermissionError):
                list(stream.iter_local_final_fee_pages(t, "", expected_snapshot_head_sha256=t.head_sha256))
            with self.assertRaises(old.StorageError):
                list(stream.iter_local_final_fee_pages(t, "fixture", expected_snapshot_head_sha256="b" * 64))
            self.assertEqual(t.calls, 0)

    def test_final_state_contradiction_not_published(self):
        with patch.object(stream, "_Reducer", FakeReducer):
            t = FakeTrace(257)
            t._head_cut = "wrong immutable state"
            pages = stream.iter_local_final_fee_pages(t, "fixture",
                expected_snapshot_head_sha256=t.head_sha256)
            self.assertTrue(next(pages).has_more)
            with self.assertRaises(old.StorageError):
                next(pages)


class CutReducer(FakeReducer):
    def __init__(self,*_args):
        self.sequence=0
    def cut(self):
        return ("independent-cut",self.sequence)


class FusedTrace(FakeTrace):
    iter_cuts = old.FeeSettlementTraceV2.iter_cuts

    def __init__(self,count):
        super().__init__(count)
        self._head_cut=("independent-cut",self.head_sequence)

    def _scan(self,reducer,through):
        for seq,rs in super()._scan(reducer,through):
            reducer.sequence=seq
            yield seq,rs


class FusedCutReceiptTests(unittest.TestCase):
    def test_exact_paid_cuts_receipts_and_single_scan(self):
        with patch.object(old,"_Reducer",CutReducer),patch.object(stream,"_Reducer",CutReducer):
            for count in (0,1,255,256,257,512,513,1025):
                with self.subTest(count=count):
                    legacy=FusedTrace(count)
                    heads=(1,2,127,1024,legacy.head_sequence)
                    cuts=list(legacy.iter_cuts(heads))
                    own=[r for page in stream.iter_local_final_fee_pages(
                        legacy,"fixture",expected_snapshot_head_sha256=legacy.head_sha256
                    ) for r in page.receipts]
                    candidate=FusedTrace(count)
                    actual=list(stream.iter_local_fee_cuts_with_receipts(
                        candidate,"fixture",heads,expected_snapshot_head_sha256=candidate.head_sha256
                    ))
                    self.assertEqual([c for c,_ in actual if c is not None],cuts)
                    self.assertEqual([r for _,rs in actual for r in rs],own)
                    self.assertEqual(len(own),count)
                    self.assertTrue(all(len(rs)<=2 for _,rs in actual))
                    self.assertEqual((legacy.calls,legacy.visits),(2,2*legacy.head_sequence))
                    self.assertEqual((candidate.calls,candidate.visits),(1,candidate.head_sequence))

    def test_bad_scope_head_cut_order_and_final_guard(self):
        with patch.object(stream,"_Reducer",CutReducer):
            t=FusedTrace(5)
            with self.assertRaises(PermissionError):
                list(stream.iter_local_fee_cuts_with_receipts(t,"",(t.head_sequence,),
                    expected_snapshot_head_sha256=t.head_sha256))
            for heads,head in (((1,2),"a"*64),((2,1,t.head_sequence),"a"*64),
                               ((1,1,t.head_sequence),"a"*64),((t.head_sequence,),"b"*64)):
                with self.assertRaises(old.StorageError):
                    list(stream.iter_local_fee_cuts_with_receipts(t,"fixture",heads,
                        expected_snapshot_head_sha256=head))
            self.assertEqual(t.calls,0)
            t._head_cut="wrong immutable state"
            with self.assertRaises(old.StorageError):
                list(stream.iter_local_fee_cuts_with_receipts(t,"fixture",(1,t.head_sequence),
                    expected_snapshot_head_sha256=t.head_sha256))


if __name__ == "__main__":
    unittest.main()

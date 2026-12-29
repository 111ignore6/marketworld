"""Strictly bounded opt-in buffered Zstd encoding parity and actual recovery."""
from __future__ import annotations

import hashlib
import math
import secrets
import shutil
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from marketworld.evaluation.endogenous_local_fee_pages import iter_local_final_fee_pages
from marketworld.evaluation.fee_settlement_trace_v2 import FeeSettlementTraceV2
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs import checkpoint as cp
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.storage.fee_execution_init import PreparedFeeExecution, initialize_fee_execution_v2
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2, build_fee_execution_edition, canonical_edition, canonical_manifest,
)
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager
from marketworld.storage.v10_init import InitManifest

RUN = "fragment-checkpoint-test"


def context() -> PreparedFeeExecution:
    manifest = FeePolicyInitManifestV2(
        schema_version=2, fee_policy="account-carry-fee-v1",
        genesis=InitManifest.model_validate({
            "run_id": RUN, "seed": 11, "duration_ticks": 120, "fee_bps": 5,
            "equity_sample_interval_ticks": 1,
            "instruments": [{"instrument_id": "F01", "name": "one", "initial_price_ticks": 1972}],
            "participants": [
                {"participant_id": "entrant", "cash_minor": 100000},
                {"participant_id": "maker", "cash_minor": 100000, "positions": {"F01": 10}},
            ],
        }),
    )
    source = hashlib.sha256(b"engineering checkpoint source").hexdigest()
    plan = hashlib.sha256(b"engineering checkpoint plan").hexdigest()
    raw = canonical_manifest(manifest)
    ed = canonical_edition(build_fee_execution_edition(
        manifest, economic_plan_sha256=plan, actual_source_sha256=source,
    ))
    return PreparedFeeExecution(raw, ed, hashlib.sha256(ed).hexdigest(), plan, source)


class CheckpointBufferedParity(unittest.TestCase):
    def check_same(self, state) -> None:
        reference = cp.encode_checkpoint(state, cp.ZSTD_CHECKPOINT_COMPRESSION)
        buffered = cp.encode_checkpoint(state, cp.ZSTD_CHECKPOINT_COMPRESSION, zstd_buffered=True)
        self.assertEqual(buffered, reference)
        self.assertEqual(cp.decode_checkpoint(buffered), cp.decode_checkpoint(reference))

    def test_exact_buffer_bytes_and_bound(self) -> None:
        states = [
            {}, {"empty": [[], {}, "", None], "x": (True, False, -0.0, 1e100, -2**63)},
            {"utf8": "中🙂\n\u0000\\\"" * 7000, "nested": {"b": 2, "a": [1, 2]}},
            {"long": [{"x": i, "s": "混合" * 80, "v": [i, None]} for i in range(129)]},
            {"small": list(range(127)), "edge": list(range(128)), "large": list(range(129))},
            {"keys": {f"k{i:03}": i for i in range(130)}, "intkeys": {3: False, 1: 5}},
            {"deep": [[[[[[[{"b": "x", "a": "y"}]]]]]]]},
            {"large": [{"tick": i, "equity": 100_000_000 + i, "market_revision": i * 7}
                        for i in range(18000)]},
        ]
        for state in states:
            expected = b"".join(chunk.encode("utf-8") for chunk in cp._checkpoint_json_encoder().iterencode(state))
            data = cp._try_checkpoint_buffers(state, cp._checkpoint_json_encoder())
            self.assertIsNotNone(data)
            segments, size = data
            self.assertEqual(size, len(expected))
            self.assertLessEqual(sum(len(s) for s in segments), cp.ZSTD_BUFFERED_CHECKPOINT_MAX_BYTES)
            self.assertEqual(b"".join(bytes(s) for s in segments)[:size], expected)
            self.check_same(state)

        # Exercise the actual 16MiB boundary and a one-byte fallback without
        # relying on a loose raw-size estimate. All allocated segments bounded.
        cap = cp.ZSTD_BUFFERED_CHECKPOINT_MAX_BYTES
        state = {"payload": "x" * (cap - len(b'{"payload":""}'))}
        segments, size = cp._try_checkpoint_buffers(state, cp._checkpoint_json_encoder())
        self.assertEqual(size, cap)
        self.assertEqual(sum(map(len, segments)), cap)
        self.assertEqual(len(segments), cap // cp._ZSTD_BUFFER_SEGMENT_BYTES)
        self.check_same(state)
        above = {"payload": state["payload"] + "x"}
        self.assertIsNone(cp._try_checkpoint_buffers(above, cp._checkpoint_json_encoder()))
        self.check_same(above)

    def test_fallback_and_fail_closed(self) -> None:
        # Force a smaller buffer threshold to exercise fallback, invalid
        # input after that threshold, and explicit allocation failure.
        with patch.object(cp, "ZSTD_BUFFERED_CHECKPOINT_MAX_BYTES", 4096):
            valid = {"payload": "x" * 5000}
            self.assertIsNone(cp._try_checkpoint_buffers(valid, cp._checkpoint_json_encoder()))
            self.check_same(valid)
            with self.assertRaises(cp.CheckpointError):
                cp.encode_checkpoint({"a": "x" * 5000, "z": math.nan}, cp.ZSTD_CHECKPOINT_COMPRESSION,
                                     zstd_buffered=True)
        with patch.object(cp, "bytearray", side_effect=MemoryError, create=True):
            self.assertIsNone(cp._try_checkpoint_buffers({"a": 1}, cp._checkpoint_json_encoder()))
            self.check_same({"a": 1})
        with patch.object(cp, "MAX_CHECKPOINT_BYTES", 4096):
            valid = {"payload": "x" * (4096 - len(b'{"payload":""}'))}
            # Decode uses production minimum Zstd window; the tiny patched
            # admission cap is an encode-only boundary fixture.
            self.assertEqual(cp.encode_checkpoint(valid, cp.ZSTD_CHECKPOINT_COMPRESSION),
                             cp.encode_checkpoint(valid, cp.ZSTD_CHECKPOINT_COMPRESSION, zstd_buffered=True))
            with self.assertRaises(cp.CheckpointSizeBudgetError):
                cp.encode_checkpoint({"payload": valid["payload"] + "x"}, cp.ZSTD_CHECKPOINT_COMPRESSION,
                                     zstd_buffered=True)
        cycle = []
        cycle.append(cycle)
        for invalid in ({"nan": math.nan}, {"obj": object()}, {"cycle": cycle}, {"mixed": {1: "a", "b": "c"}}):
            with self.assertRaises(cp.CheckpointError):
                cp.encode_checkpoint(invalid, cp.ZSTD_CHECKPOINT_COMPRESSION, zstd_buffered=True)
        with self.assertRaises(cp.CheckpointError):
            cp.encode_checkpoint({"x": 1}, cp.ZSTD_CHECKPOINT_COMPRESSION, zstd_buffered=1)
        self.assertEqual(cp.encode_checkpoint({"x": 1}, cp.CHECKPOINT_COMPRESSION),
                         cp.encode_checkpoint({"x": 1}, cp.CHECKPOINT_COMPRESSION, zstd_buffered=True))

    def test_actual_bound_v14_checkpoint_receipt_and_recovery(self) -> None:
        with tempfile.TemporaryDirectory(prefix="marketworld-checkpoint-fragments-") as tmp:
            root = Path(tmp)
            c = context()
            baseline = root / "genesis.db"
            tokens = {pid: secrets.token_urlsafe(32) for pid in ("entrant", "maker")}
            initialize_fee_execution_v2(
                baseline, manifest_bytes=c.manifest_bytes, edition_bytes=c.edition_bytes,
                expected_edition_sha256=c.expected_edition_sha256,
                expected_economic_plan_sha256=c.expected_economic_plan_sha256,
                expected_actual_source_sha256=c.expected_actual_source_sha256,
                participant_tokens=tokens, codec="zstd-9",
            )
            proofs = []
            for name, buffered in (("two-pass", False), ("buffered", True)):
                db = root / f"{name}.db"
                shutil.copyfile(baseline, db)
                actions = []
                with patch.object(cp, "_try_checkpoint_buffers", wraps=cp._try_checkpoint_buffers) as spy, open_hybrid_manager(
                    db, checkpoint_interval_events=None, checkpoint_zstd_buffered=buffered,
                ) as manager:
                    a = manager.authenticate(RUN, tokens["entrant"])
                    b = manager.authenticate(RUN, tokens["maker"])
                    for tick in range(1, 120):
                        manager.advance_run(RUN, tick)
                        manager.submit_order(b, f"ask{tick}", f"ask{tick}", "F01", Side.SELL, 1972, 1)
                        manager.submit_order(b, f"bid{tick}", f"bid{tick}", "F01", Side.BUY, 1900, 1)
                        actions.append(manager.submit_order(a, f"buy{tick}", f"entrant:buy{tick}", "F01", Side.BUY, 1972, 1))
                        actions.append(manager.submit_order(a, f"sell{tick}", f"entrant:sell{tick}", "F01", Side.SELL, 1900, 1))
                        if tick in (20, 40, 80, 119):
                            manager.checkpoint_run(RUN)
                    manager.advance_run(RUN, 120)
                    fp = stream_state_fingerprint(manager.get_run(RUN))
                    head = manager._store.timeline_head_sequence(RUN)
                    self.assertEqual(spy.call_count, 4 if buffered else 0)
                self.assertEqual(sum(len(r.trades) for r in actions), 238)
                with closing(_HybridReadStore(db)) as store:
                    self.assertTrue(store.verify_hash_chain(RUN))
                    self.assertEqual(stream_state_fingerprint(RunManager(store).get_run(RUN)), fp)
                    rows = tuple(store.iter_timeline(RUN, include_trades=True))
                    retained = tuple(tuple(row) for row in store._connection.execute(
                        "select sequence,tick,compression,state_blob,state_hash from checkpoints order by sequence"
                    ))
                    self.assertTrue(retained)
                    self.assertTrue(all(row[2] == cp.ZSTD_CHECKPOINT_COMPRESSION for row in retained))
                with FeeSettlementTraceV2(db, c) as trace:
                    cut = trace.cut_at(head)
                    own = tuple(r for page in iter_local_final_fee_pages(
                        trace, tokens["entrant"], expected_snapshot_head_sha256=trace.head_sha256,
                    ) for r in page.receipts)
                    self.assertEqual(len(own), 238)
                    proofs.append((head, rows, fp, retained, actions, cut, own))
            self.assertEqual(proofs[0], proofs[1])


if __name__ == "__main__":
    unittest.main()

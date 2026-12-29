"""Exact bounded-fragment Zstd checkpoint encoding parity and actual bound recovery."""
from __future__ import annotations

import hashlib
import io
import math
import secrets
import shutil
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import zstandard

from marketworld.evaluation.endogenous_local_fee_pages import iter_local_final_fee_pages
from marketworld.evaluation.fee_settlement_trace_v2 import FeeSettlementTraceV2
from marketworld.market.models import Side
from marketworld.participants import service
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


def previous_zstd(state, compression=cp.CHECKPOINT_COMPRESSION, *, zstd_level=cp.DEFAULT_ZSTD_CHECKPOINT_LEVEL):
    """Previous streaming second pass; canonical input validated independently."""
    if compression != cp.ZSTD_CHECKPOINT_COMPRESSION:
        return cp.encode_checkpoint(state, compression, zstd_level=zstd_level)
    expected = cp._checkpoint_json_size(state)
    out = io.BytesIO()
    out.write(cp._ZSTD_CHECKPOINT_HEADER.pack(cp._ZSTD_CHECKPOINT_MAGIC, expected))
    length = 0
    with zstandard.ZstdCompressor(level=zstd_level, write_checksum=True).stream_writer(
        out, size=expected, closefd=False,
    ) as writer:
        for chunk in cp._checkpoint_json_encoder().iterencode(state):
            raw = chunk.encode("utf-8")
            length += len(raw)
            if length > cp.MAX_CHECKPOINT_BYTES:
                raise cp.CheckpointSizeBudgetError("checkpoint exceeds the uncompressed size budget")
            writer.write(raw)
    if length != expected:
        raise cp.CheckpointError("checkpoint state changed while encoding")
    return out.getvalue()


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


class CheckpointFragmentParity(unittest.TestCase):
    def test_raw_and_compressed_bytes_across_boundaries(self) -> None:
        # Cross C fragment item count, conservative byte budget, nesting limit,
        # UTF-8/escape size, zstd stream boundaries and non-str fallback keys.
        states = [
            {}, {"empty": [[], {}, "", None], "x": (True, False, -0.0, 1e100, -2**63)},
            {"utf8": "中🙂\n\u0000\\\"" * 7000, "nested": {"b": 2, "a": [1, 2]}},
            {"long": [{"x": i, "s": "混合" * 80, "v": [i, None]} for i in range(129)]},
            {"small": list(range(127)), "edge": list(range(128)), "large": list(range(129))},
            {"keys": {f"k{i:03}": i for i in range(130)}, "intkeys": {3: False, 1: 5}},
            {"deep": [[[[[[[{"b": "x", "a": "y"}]]]]]]]},
            {"payload": "x" * (cp._CHECKPOINT_FRAGMENT_BYTES // 6 - 3)},
            {"payload": "x" * (cp._CHECKPOINT_FRAGMENT_BYTES // 6 + 3)},
            {"large": [{"tick": i, "equity": 100_000_000 + i, "market_revision": i*7}
                        for i in range(18000)]},
        ]
        for state in states:
            encoder = cp._checkpoint_json_encoder()
            expected_raw = b"".join(chunk.encode("utf-8") for chunk in encoder.iterencode(state))
            self.assertEqual(b"".join(cp._checkpoint_json_chunks(state, encoder)), expected_raw)
            self.assertEqual(cp._checkpoint_json_size(state), len(expected_raw))
            old = previous_zstd(state, cp.ZSTD_CHECKPOINT_COMPRESSION)
            new = cp.encode_checkpoint(state, cp.ZSTD_CHECKPOINT_COMPRESSION)
            self.assertEqual(new, old)
            magic, size = cp._ZSTD_CHECKPOINT_HEADER.unpack_from(new)
            self.assertEqual(magic, cp._ZSTD_CHECKPOINT_MAGIC)
            self.assertEqual(size, len(expected_raw))
            decoded = zstandard.ZstdDecompressor().decompress(
                new[cp._ZSTD_CHECKPOINT_HEADER.size:],
                max_output_size=size,
            )
            self.assertEqual(decoded, expected_raw)
            self.assertEqual(cp.decode_checkpoint(new, cp.ZSTD_CHECKPOINT_COMPRESSION),
                             cp.decode_checkpoint(old, cp.ZSTD_CHECKPOINT_COMPRESSION))

    def test_invalid_and_size_limit_remain_fail_closed(self) -> None:
        cycle = []
        cycle.append(cycle)
        for bad in ({"nan": math.nan}, {"obj": object()}, {"cycle": cycle}, {"mixed": {1: "a", "b": "c"}}):
            with self.assertRaises(cp.CheckpointError):
                cp.encode_checkpoint(bad, cp.ZSTD_CHECKPOINT_COMPRESSION)
        # Keep canonical exact byte count (not the conservative fragment bound)
        # as the admission cap. Exercise one byte above the same boundary.
        with patch.object(cp, "MAX_CHECKPOINT_BYTES", 4096):
            state = {"payload": "x" * (4096 - len(b'{"payload":""}'))}
            self.assertEqual(cp._checkpoint_json_size(state), 4096)
            self.assertEqual(cp.encode_checkpoint(state, cp.ZSTD_CHECKPOINT_COMPRESSION),
                             previous_zstd(state, cp.ZSTD_CHECKPOINT_COMPRESSION))
            with self.assertRaises(cp.CheckpointSizeBudgetError):
                cp.encode_checkpoint({"payload": state["payload"] + "x"}, cp.ZSTD_CHECKPOINT_COMPRESSION)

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
            for name, encoder in (("previous", previous_zstd), ("candidate", cp.encode_checkpoint)):
                db = root / f"{name}.db"
                shutil.copyfile(baseline, db)
                actions = []
                with patch.object(service, "encode_checkpoint", encoder), open_hybrid_manager(
                    db, checkpoint_interval_events=None,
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

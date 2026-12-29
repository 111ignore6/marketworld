"""Actual fee-bound V14 codec parity on identical actions, without a formal market claim."""
from __future__ import annotations

import hashlib
import secrets
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from time import perf_counter

from marketworld.evaluation.endogenous_local_fee_pages import iter_local_final_fee_pages
from marketworld.evaluation.fee_settlement_trace_v2 import FeeSettlementTraceV2
from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.storage.fee_execution_init import PreparedFeeExecution, initialize_fee_execution_v2
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2, build_fee_execution_edition, canonical_edition, canonical_manifest,
)
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.terminal_compaction import compact_completed_hybrid
from marketworld.storage.v10_init import InitManifest

RUN = "local-codec-test"


def context() -> PreparedFeeExecution:
    manifest = FeePolicyInitManifestV2(
        schema_version=2, fee_policy="account-carry-fee-v1",
        genesis=InitManifest.model_validate({
            "run_id": RUN, "seed": 11, "duration_ticks": 125, "fee_bps": 5,
            "equity_sample_interval_ticks": 1,
            "instruments": [{"instrument_id": "F01", "name": "one", "initial_price_ticks": 1972}],
            "participants": [
                {"participant_id": "entrant", "cash_minor": 100000},
                {"participant_id": "maker", "cash_minor": 100000, "positions": {"F01": 10}},
            ],
        }),
    )
    source = hashlib.sha256(b"engineering codec source").hexdigest()
    plan = hashlib.sha256(b"engineering codec plan").hexdigest()
    raw = canonical_manifest(manifest)
    ed = canonical_edition(build_fee_execution_edition(
        manifest, economic_plan_sha256=plan, actual_source_sha256=source,
    ))
    return PreparedFeeExecution(raw, ed, hashlib.sha256(ed).hexdigest(), plan, source)


class LocalCodecParity(unittest.TestCase):
    def test_bound_same_rows_different_encoding(self) -> None:
        with tempfile.TemporaryDirectory(prefix="marketworld-codec-") as tmp:
            root = Path(tmp)
            c = context()
            # Generate once securely, reuse across these same-material tests only.
            tokens = {pid: secrets.token_urlsafe(32) for pid in ("entrant", "maker")}
            proofs = []
            files = []
            for codec in ("zstd-19", "zstd-9"):
                p = root / f"{codec}.db"
                start = perf_counter()
                initialize_fee_execution_v2(
                    p, manifest_bytes=c.manifest_bytes, edition_bytes=c.edition_bytes,
                    expected_edition_sha256=c.expected_edition_sha256,
                    expected_economic_plan_sha256=c.expected_economic_plan_sha256,
                    expected_actual_source_sha256=c.expected_actual_source_sha256,
                    codec=codec, participant_tokens=tokens,
                )
                initialized = perf_counter() - start
                receipts = []
                with open_hybrid_manager(p) as m:
                    a = m.authenticate(RUN, tokens["entrant"])
                    b = m.authenticate(RUN, tokens["maker"])
                    for n in range(180):
                        m.submit_order(b, f"ask{n}", f"ask{n}", "F01", Side.SELL, 1972, 1)
                        m.submit_order(b, f"bid{n}", f"bid{n}", "F01", Side.BUY, 1900, 1)
                        receipts.append(m.submit_order(a, f"buy{n}", f"entrant:buy{n}", "F01", Side.BUY, 1972, 1))
                        receipts.append(m.submit_order(a, f"sell{n}", f"entrant:sell{n}", "F01", Side.SELL, 1900, 1))
                        receipts.append(m.submit_order(a, f"rest{n}", f"entrant:rest{n}", "F01", Side.BUY, 1800, 1))
                        receipts.append(m.cancel_order(a, f"cancel{n}", f"entrant:rest{n}"))
                        receipts.append(m.submit_order(a, f"reject{n}", f"entrant:reject{n}", "F01", Side.BUY, 1800, 10000000))
                    m.advance_run(RUN, c.config.duration_ticks)
                    live_fingerprint = stream_state_fingerprint(m.get_run(RUN))
                    head = m._store.timeline_head_sequence(RUN)
                    hot_rows = list(m._store.iter_timeline(RUN, include_trades=True))
                start = perf_counter()
                seal_hybrid_hot(p, RUN, through_sequence=head, codec=codec)
                sealed = perf_counter() - start
                start = perf_counter()
                compact_completed_hybrid(p, RUN, expected_head=head)
                compacted = perf_counter() - start
                with closing(_HybridReadStore(p)) as store:
                    self.assertTrue(store.verify_hash_chain(RUN))
                    self.assertEqual(store.timeline_head_sequence(RUN), head)
                    recovered = RunManager(store).get_run(RUN)
                    self.assertEqual(stream_state_fingerprint(recovered), live_fingerprint)
                    rows = list(store.iter_timeline(RUN, include_trades=True))
                    self.assertEqual(rows, hot_rows)
                with FeeSettlementTraceV2(p, c) as trace:
                    own = [r for page in iter_local_final_fee_pages(
                        trace, tokens["entrant"], expected_snapshot_head_sha256=trace.head_sha256,
                    ) for r in page.receipts]
                    cut = trace.cut_at(head)
                    self.assertEqual(len(own), 360)
                    self.assertGreater(sum(r.paid_fee_minor for r in own), 0)
                    proofs.append((rows, receipts, live_fingerprint, trace.identity, cut, own))
                with closing(sqlite3.connect(p.resolve().as_uri()+"?mode=ro", uri=True)) as connection:
                    self.assertEqual(connection.execute("select distinct codec from sealed_blocks").fetchall(), [(codec,)])
                files.append(hashlib.sha256(p.read_bytes()).hexdigest())
                print(f"{codec} init={initialized:.3f}s seal={sealed:.3f}s compact={compacted:.3f}s bytes={p.stat().st_size}")
            self.assertEqual(proofs[0], proofs[1])
            self.assertNotEqual(files[0], files[1])


if __name__ == "__main__":
    unittest.main()

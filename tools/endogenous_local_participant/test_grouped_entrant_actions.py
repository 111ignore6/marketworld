"""Disposable real V14 FULL/DELETE entrant-action transaction parity, not a market qualification."""
from __future__ import annotations

import hashlib
import shutil
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from marketworld.market.models import Side
from marketworld.participants.service import RunManager
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.bound_formal_engine import BoundFormalEngine
from marketworld.scenarios.economic_trial import EconomicDecision
from marketworld.scenarios.windows import Cancel, Submit
from marketworld.storage.fee_execution_init import initialize_fee_execution_v2
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2, build_fee_execution_edition, canonical_edition, canonical_manifest,
)
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.hybrid_writer import open_hybrid_manager
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import InitManifest

RUN = "group-entrant-test"


def fixture(path: Path) -> dict[str, str]:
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
    source = hashlib.sha256(b"engineering group source").hexdigest()
    plan = hashlib.sha256(b"engineering group plan").hexdigest()
    raw = canonical_manifest(manifest)
    edition = canonical_edition(build_fee_execution_edition(
        manifest, economic_plan_sha256=plan, actual_source_sha256=source,
    ))
    return initialize_fee_execution_v2(
        path, manifest_bytes=raw, edition_bytes=edition,
        expected_edition_sha256=hashlib.sha256(edition).hexdigest(),
        expected_economic_plan_sha256=plan, expected_actual_source_sha256=source,
    )["participant_tokens"]  # type: ignore[return-value]


def engine(manager: RunManager, token: str, *, grouped: bool) -> BoundFormalEngine:
    # Real manager and committed store, minimal setup only of the action
    # helper's trusted state. The full public-window validator is unchanged.
    obj = object.__new__(BoundFormalEngine)
    obj._manager = manager
    obj._store = manager._store
    obj._run_id = RUN
    obj._entrant = manager.authenticate(RUN, token)
    obj._group_entrant_actions = grouped
    return obj


def background(manager: RunManager, token: str, n: int) -> None:
    maker = manager.authenticate(RUN, token)
    manager.submit_order(maker, f"ask{n}", f"ask{n}", "F01", Side.SELL, 1972, 1)
    manager.submit_order(maker, f"bid{n}", f"bid{n}", "F01", Side.BUY, 1900, 1)


def decision(manager: RunManager, n: int) -> EconomicDecision:
    actions = (
        Submit(kind="submit", order_id=f"{n}buy", instrument_id="F01", side="buy", price_ticks=1972, quantity=1),
        Submit(kind="submit", order_id=f"{n}sell", instrument_id="F01", side="sell", price_ticks=1900, quantity=1),
        Submit(kind="submit", order_id=f"{n}rest", instrument_id="F01", side="buy", price_ticks=1800, quantity=1),
        Cancel(kind="cancel", order_id=f"{n}rest"),
        Submit(kind="submit", order_id=f"{n}reject", instrument_id="F01", side="buy", price_ticks=1800, quantity=10000000),
        Cancel(kind="cancel", order_id=f"{n}absent"),
    )
    return EconomicDecision(
        protocol="marketworld-economic-window-v1", round=n,
        observed_revision=manager.get_run(RUN).market_revision, actions=actions,
    )


class EntrantGroupTests(unittest.TestCase):
    def test_full_delete_parity(self) -> None:
        with tempfile.TemporaryDirectory(prefix="marketworld-group-") as temp:
            root = Path(temp)
            orig = root / "opening.db"
            tokens = fixture(orig)
            proof = []
            for grouped in (False, True):
                path = root / f"{grouped}.db"
                shutil.copyfile(orig, path)
                with open_hybrid_manager(path) as manager:
                    obj = engine(manager, tokens["entrant"], grouped=grouped)
                    store = obj._store
                    self.assertEqual(store._connection.execute("PRAGMA synchronous").fetchone()[0], 2)
                    self.assertEqual(store._connection.execute("PRAGMA journal_mode").fetchone()[0], "delete")
                    commits: list[int] = []
                    store._connection.set_trace_callback(
                        lambda sql: commits.append(1) if sql.strip().upper() == "COMMIT" else None
                    )
                    receipts = []
                    t = perf_counter()
                    for n in range(1, 181):
                        background(manager, tokens["maker"], n)
                        receipts.extend(obj._apply_entrant_actions(decision(manager, n)))
                    elapsed = perf_counter() - t
                    store._connection.set_trace_callback(None)
                    self.assertEqual(len(receipts), 1080)
                    self.assertEqual(sum(r.accepted for r in receipts), 720)
                    self.assertEqual(sum(len(r.trades) for r in receipts), 360)
                    self.assertEqual(len(commits), 540 if grouped else 1440)
                    fp = stream_state_fingerprint(manager.get_run(RUN))
                    head = store.timeline_head_sequence(RUN)
                with closing(_HybridReadStore(path)) as store:
                    self.assertTrue(store.verify_hash_chain(RUN))
                    self.assertEqual(store.timeline_head_sequence(RUN), head)
                    self.assertEqual(stream_state_fingerprint(RunManager(store).get_run(RUN)), fp)
                    timeline = list(store.iter_timeline(RUN, include_trades=True))
                proof.append((receipts, fp, head, timeline))
                print(f"grouped={grouped} wall={elapsed:.3f}s commits={len(commits)} bytes={path.stat().st_size}")
            self.assertEqual(proof[0], proof[1])

    def test_group_rollback_and_quarantine(self) -> None:
        with tempfile.TemporaryDirectory(prefix="marketworld-group-rollback-") as temp:
            path = Path(temp) / "rollback.db"
            tokens = fixture(path)
            with open_hybrid_manager(path) as manager:
                obj = engine(manager, tokens["entrant"], grouped=True)
                background(manager, tokens["maker"], 1)
                before = obj._store.timeline_head_sequence(RUN)
                fp = stream_state_fingerprint(manager.get_run(RUN))
                d = decision(manager, 1)
                original = manager.submit_order
                calls = 0

                def injected(*args, **kwargs):
                    nonlocal calls
                    calls += 1
                    receipt = original(*args, **kwargs)
                    if calls == 2:
                        raise RuntimeError("injected after second successful mutation")
                    return receipt

                with patch.object(manager, "submit_order", side_effect=injected):
                    with self.assertRaisesRegex(RuntimeError, "injected"):
                        obj._apply_entrant_actions(d)
                self.assertEqual(calls, 2)
                with self.assertRaises(StorageError):
                    manager.get_run(RUN)
            with closing(_HybridReadStore(path)) as store:
                self.assertTrue(store.verify_hash_chain(RUN))
                self.assertEqual(store.timeline_head_sequence(RUN), before)
                self.assertEqual(stream_state_fingerprint(RunManager(store).get_run(RUN)), fp)


if __name__ == "__main__":
    unittest.main()

"""Paired V10 group-write experiment isolating redundant exact identity probes."""

from __future__ import annotations

import argparse
import json
import shutil
import statistics
import time
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from unittest.mock import patch

from marketworld.market.models import Side
from marketworld.storage.group_commit import Command, Submit, open_group_writer
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import _HybridWriteStore
from marketworld.storage.v10_init import InitManifest, initialize_v10

RUN = "probe-profile"


def compare(root: Path, *, pairs: int = 2000, repeats: int = 3) -> dict[str, Any]:
    if not 1 <= pairs <= 20000 or not 1 <= repeats <= 5:
        raise ValueError("invalid probe workload")
    root.mkdir(parents=True, exist_ok=False)
    samples: dict[str, list[dict[str, Any]]] = {"double": [], "reuse": []}
    expected: dict[str, Any] | None = None
    original_action = _HybridWriteStore.action_record
    original_existing = _HybridWriteStore._existing_action
    counters = {"lookup": 0, "persist": 0}

    def action(self: _HybridWriteStore, run_id: str, participant_id: str,
               action_id: str) -> dict[str, object] | None:
        counters["lookup"] += 1
        result = original_action(self, run_id, participant_id, action_id)
        if not reuse:
            self._absent_probe = None
        return result

    def existing(self: _HybridWriteStore, *args: Any, **kwargs: Any
                 ) -> tuple[int, object] | None:
        counters["persist"] += 1
        return original_existing(self, *args, **kwargs)

    reuse = False
    with TemporaryDirectory(dir=root) as directory:
        source = Path(directory) / "initial.db"
        config = InitManifest.model_validate({
            "run_id": RUN, "seed": 42, "duration_ticks": 10,
            "instruments": [{"instrument_id": "ACME", "name": "Acme",
                             "initial_price_ticks": 100}],
            "participants": [
                {"participant_id": "buyer", "cash_minor": 100 * pairs},
                {"participant_id": "seller", "positions": {"ACME": pairs}},
            ],
        })
        initial = initialize_v10(source, config)
        tokens = initial["participant_tokens"]
        assert isinstance(tokens, dict)
        head = int(str(initial["head_sequence"]))
        commands: list[Command] = []
        for i in range(pairs):
            for side, participant in ((Side.SELL, "seller"), (Side.BUY, "buyer")):
                key = f"{participant}-{i}"
                commands.append(Submit(str(tokens[participant]), key, key, "ACME", side, 100, 1))
        for repeat in range(repeats):
            arms = ("double", "reuse") if repeat % 2 == 0 else ("reuse", "double")
            for arm in arms:
                reuse = arm == "reuse"
                path = Path(directory) / "sample.db"
                shutil.copyfile(source, path)
                with open_group_writer(path, RUN) as writer:
                    counters.update(lookup=0, persist=0)
                    fills = 0
                    with (
                        patch.object(_HybridWriteStore, "action_record", action),
                        patch.object(_HybridWriteStore, "_existing_action", existing),
                    ):
                        start = time.perf_counter()
                        for offset in range(0, len(commands), 32):
                            receipts = writer.commit(commands[offset:offset + 32])
                            if not all(receipt.accepted for receipt in receipts):
                                raise RuntimeError("unexpected rejected receipt")
                            fills += sum(len(receipt.trades) for receipt in receipts)
                        elapsed = time.perf_counter() - start
                if fills != pairs or counters != {
                    "lookup": pairs * 2, "persist": 0 if reuse else pairs * 2,
                }:
                    raise RuntimeError(f"probe workload or proof use differs: {counters}")
                recovered = recover_hybrid(path)
                state = recovered["runs"][RUN]
                if not recovered["verified"] or state["head_sequence"] != head + pairs * 2:
                    raise RuntimeError("evidence mismatch")
                if expected is None:
                    expected = state
                elif expected != state:
                    raise RuntimeError("semantic state mismatch")
                samples[arm].append({
                    "actions_per_second": pairs * 2 / elapsed, "wall_seconds": elapsed,
                    "identity_probes": dict(counters), "fills": fills,
                    "database_bytes": path.stat().st_size,
                })
                path.unlink()
    medians = {
        arm: statistics.median(row["actions_per_second"] for row in rows)
        for arm, rows in samples.items()
    }
    result = {
        "pairs": pairs, "repeats": repeats, "samples": samples,
        "median_actions_per_second": medians,
        "speedup": medians["reuse"] / medians["double"],
        "exact_final_semantic_state": True,
        "notes": [
            "Same V10 code and source; control deliberately discards the absence proof.",
            "32-action FULL/DELETE groups, matched trades, no HTTP.",
            "Exact identity lookup count includes cold and hot locator paths.",
            "Recovery and source creation outside measured workload.",
        ],
    }
    (root / "action-probe.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=2000)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args(argv)
    print(json.dumps(compare(args.workdir, pairs=args.pairs, repeats=args.repeats), indent=2))


if __name__ == "__main__":
    main()

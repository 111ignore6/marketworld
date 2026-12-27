"""Linux-only, fixed-size paired domain checkpoint workload; no real trading."""
import argparse
import hashlib
import json
import resource
import time
from pathlib import Path

from marketworld.market.models import Side
from marketworld.runs.checkpoint import EQUITY_HISTORY_CHECKPOINT_COMPRESSION as LAB
from marketworld.runs.checkpoint import RESERVATION_HISTORY_CHECKPOINT_COMPRESSION as BASE
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.hybrid_writer import open_hybrid_manager, seal_hybrid_hot
from marketworld.storage.terminal_compaction import compact_completed_hybrid
from marketworld.storage.v10_init import InitManifest, initialize_v10


def main(root, mode, ticks=480):
    root = Path(root)
    root.mkdir(exist_ok=False)
    db = root / "world.db"
    layout = LAB if mode == "lab" else BASE
    data = {
        "run_id": "history-scale",
        "seed": 42,
        "duration_ticks": ticks,
        "equity_sample_interval_ticks": 1,
        "instruments": [
            {"instrument_id": f"F{i:03d}", "name": f"Firm {i}", "initial_price_ticks": 100 + i}
            for i in range(100)
        ],
        "participants": [
            {
                "participant_id": f"P{i:04d}",
                "cash_minor": 1_000_000,
                "positions": {f"F{i % 100:03d}": 100},
            }
            for i in range(1000)
        ],
    }
    manifest = InitManifest.model_validate(data)
    start = time.monotonic()
    init = initialize_v10(
        db,
        manifest,
        engine="v14-lab",
        codec="zstd-9",
        **({"checkpoint_layout": LAB} if mode == "lab" else {}),
    )
    setup = time.monotonic() - start
    tokens = init["participant_tokens"]
    checkpoints = []
    actions = 0
    peak = db.stat().st_size
    start = time.monotonic()
    with open_hybrid_manager(
        db, checkpoint_layout=layout, checkpoint_interval_events=None
    ) as manager:
        for tick in range(1, ticks + 1):
            manager.advance_run("history-scale", tick)
            if tick < ticks:
                index = tick % 100
                symbol = f"F{index:03d}"
                seller = f"P{index:04d}"
                buyer = f"P{index + 100:04d}"
                quote = 100 + index + tick % 17
                a = manager.submit_order(
                    manager.authenticate("history-scale", tokens[seller]),
                    f"a-{tick}",
                    f"ask-{tick}",
                    symbol,
                    Side.SELL,
                    quote,
                    1,
                )
                b = manager.submit_order(
                    manager.authenticate("history-scale", tokens[buyer]),
                    f"b-{tick}",
                    f"bid-{tick}",
                    symbol,
                    Side.BUY,
                    quote,
                    1,
                )
                assert a.accepted and b.accepted and len(b.trades) == 1
                actions += 2
            if tick % 20 == 0 or tick == ticks:
                t = time.monotonic()
                seq = manager.checkpoint_run("history-scale")
                elapsed = time.monotonic() - t
                record = manager._store.checkpoint_record("history-scale", seq)
                marker = manager._store.timeline_record("history-scale", seq)
                payload = marker["payload"].get("equity_history")
                checkpoints.append(
                    {
                        "tick": tick,
                        "seconds": elapsed,
                        "blob_bytes": len(record["state_blob"]),
                        "new_raw_bytes": payload["raw_bytes"] if payload else None,
                        "marker_text_bytes": len(payload["zstd_base64"]) if payload else 0,
                    }
                )
                peak = max(peak, db.stat().st_size)
                if tick % 120 == 0:
                    print(mode, tick, round(sum(x["seconds"] for x in checkpoints), 2), flush=True)
        head = manager.checkpoint_status("history-scale")["timeline_head_sequence"]
        run = manager.get_run("history-scale")
        count = sum(len(x) for x in run._equity_samples.values())
        assert count == 1000 * (ticks + 1)
        fingerprint = stream_state_fingerprint(run)
        assert run.status.value == "completed"
    execute = time.monotonic() - start
    start = time.monotonic()
    seal_hybrid_hot(db, "history-scale", through_sequence=head, codec="zstd-9")
    seal = time.monotonic() - start
    start = time.monotonic()
    proof = recover_hybrid(db)
    recovery = time.monotonic() - start
    assert proof["runs"]["history-scale"]["state_fingerprint"] == fingerprint
    start = time.monotonic()
    compact_completed_hybrid(db, "history-scale", expected_head=head)
    compact = time.monotonic() - start
    before = hashlib.sha256(db.read_bytes()).hexdigest()
    proof = recover_hybrid(db)
    assert before == hashlib.sha256(db.read_bytes()).hexdigest()
    assert proof["runs"]["history-scale"]["state_fingerprint"] == fingerprint
    out = {
        "mode": mode,
        "firms": 100,
        "actors": 1000,
        "ticks": ticks,
        "samples": count,
        "actions": actions,
        "fingerprint": fingerprint,
        "db_sha256": before,
        "genesis_seconds": setup,
        "execution_seconds": execute,
        "checkpoint_seconds": sum(x["seconds"] for x in checkpoints),
        "checkpoint_total_blob_bytes": sum(x["blob_bytes"] for x in checkpoints),
        "marker_total_text_bytes": sum(x["marker_text_bytes"] for x in checkpoints),
        "checkpoints": checkpoints,
        "seal_seconds": seal,
        "recovery_seconds": recovery,
        "compact_seconds": compact,
        "retained_bytes": db.stat().st_size,
        "peak_db_sampled_bytes": peak,
        "peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024,
    }
    (root / "evidence.json").write_text(json.dumps(out, indent=2))
    print(json.dumps({k: v for k, v in out.items() if k != "checkpoints"}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("mode", choices=("lab", "base"))
    parser.add_argument("--ticks", type=int, choices=(120, 240, 480), default=480)
    args = parser.parse_args()
    main(args.output, args.mode, args.ticks)

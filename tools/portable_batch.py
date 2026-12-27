"""Run a trusted two-entrant demo using only the extracted Windows distribution."""

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from marketworld.control.batches import evaluate_batch, register_batch
from marketworld.control.cli import _worker_spec
from marketworld.control.registry import RunRegistry, RunState
from marketworld.control.worker import Supervisor
from marketworld.scenarios.batch import BatchPlan
from marketworld.scenarios.batch_state import atomic_json
from marketworld.scenarios.holdout import prepare_holdout


def example_plan(app: Path) -> BatchPlan:
    """All scenario/entrant paths are inside the application, not the output."""
    app = app.resolve(strict=True)
    manifest = app / "scenarios/reference-liquidity-halt-v1.json"
    information = app / "scenarios/information-shock-v1.json"
    entries = []
    for name, flags in (("a", ["--agent"]), ("b", [])):
        script = app / "entrants" / f"entrant_{name}.py"
        entries.append({
            "entrant_id": f"entrant-{name}",
            "command": [sys.executable, "-I", "-S", str(script), *flags],
            "timeout_seconds": 10.0,
            "artifacts": [{"path": str(script), "sha256": sha256(script.read_bytes()).hexdigest()}],
        })
    return BatchPlan.model_validate_json(json.dumps({
        "schema_version": 2,
        "cases": [
            {"case_id": "liquidity-halt", "manifest": str(manifest), "seeds": [1, 2]},
            {"case_id": "information-shock", "manifest": str(manifest), "seeds": [3, 4],
             "information": str(information)},
        ],
        "entrants": entries,
    }))


def launch(app: Path, output: Path) -> int:
    """Commit fresh seeds, execute the actual control worker, replay and report."""
    plan = example_plan(app)
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    private = output / "private-plan"
    commitment = prepare_holdout(plan, app, private)
    (output / "commitment.txt").write_text(commitment + "\n", encoding="ascii")
    print(f"实验目录  {output}\n实验承诺 SHA-256  {commitment}", flush=True)
    with RunRegistry(output / "control") as registry:
        record = register_batch(registry, request_id="portable-external-entrant-demo",
                                plan_path=private / "plan.json", label="Portable external entrants")
        if record.config["plan_fingerprint"] != commitment:
            raise RuntimeError("registered batch commitment differs")
        supervisor = Supervisor(registry, spec_for=_worker_spec(None))
        try:
            if not supervisor.run_until_idle(max_seconds=180):
                raise RuntimeError("portable experiment did not finish within 180 seconds")
            result = evaluate_batch(registry, record.run_id)
        finally:
            supervisor.shutdown()
        payload = asdict(result)
        payload["commitment"] = commitment
        payload["storage_engine"] = plan.storage_engine
        atomic_json(output / "verified-scores.json", payload)
        print(f"已独立核验 {result.scored_trials}/{result.planned_trials} 场参赛评分。", flush=True)
        print(f"结果  {output / 'verified-scores.json'}", flush=True)
        return 0 if (registry.get(record.run_id).state is RunState.COMPLETED
                     and result.scored_trials == result.planned_trials) else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="new directory for private evidence and scores")
    args = parser.parse_args()
    target = args.output or (
        Path(os.environ["LOCALAPPDATA"]) / "MarketWorld" / "Batches" / secrets.token_hex(8)
    )
    sys.exit(launch(Path(__file__).resolve().parent, target))

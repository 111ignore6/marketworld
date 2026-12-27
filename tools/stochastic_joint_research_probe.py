"""Run unpublished joint research cell; not a holdout or official score."""

import argparse
import hashlib
import json
import sys
from dataclasses import asdict
from pathlib import Path

from stochastic_joint_research_validation import (
    MODULE_ROOT,
    SOURCE_MODULES,
    read_json,
    source_hashes,
    validate_cell_provenance,
    verify_native_checkout,
)

from marketworld.scenarios.batch import _agent_environment
from marketworld.scenarios.economic_matrix_dispatch import _validate_report
from marketworld.scenarios.economic_trial import (
    DEFAULT_WORLD_MODEL,
    _init_manifest,
    _replay,
    run_economic_trial,
)
from marketworld.scenarios.economic_world import WorldConfig, generate_world
from marketworld.scenarios.network_world import (
    WORLD_MODEL,
    generate_network_world,
    verify_network_ledger,
)
from marketworld.scenarios.process_decider import ProcessDecider
from marketworld.scenarios.research_joint import (
    JOINT_ANCHOR,
    JOINT_ROLES,
    JOINT_VERSION,
    verify_joint_manifest,
)
from marketworld.scenarios.research_schedule import (
    canonical,
    eligibility_diagnostic,
    schedule_commitment,
)
from marketworld.scenarios.stochastic_schedule import SCHEDULE_VERSION


def seed_for(scene):
    index = ["information_noise", "supply_crisis"].index(scene)
    return int.from_bytes(
        hashlib.sha256(f"full-market-prospective-v1/{index}".encode()).digest(), "big"
    )


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--scene", choices=["information_noise", "supply_crisis"], required=True)
    parser.add_argument("--model", choices=["v1", "v2"], required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    native = verify_native_checkout(args.source)
    from marketworld.scenarios import research_joint

    if Path(research_joint.__file__).resolve().parent != MODULE_ROOT.resolve():
        raise ValueError("research modules must import from exact checkout, not installed wheel")
    if set(research_joint.SOURCE_MODULES) != set(SOURCE_MODULES):
        raise ValueError("source module list differs")
    modules = source_hashes()
    args.work.mkdir(parents=True, exist_ok=False)
    args.output.mkdir(parents=True, exist_ok=False)
    model = DEFAULT_WORLD_MODEL if args.model == "v1" else WORLD_MODEL
    config = WorldConfig(seed_for(args.scene), args.scene, firms=20, background_traders=100)
    gen = generate_world if args.model == "v1" else generate_network_world
    expected = gen(config, schedule_version=SCHEDULE_VERSION)
    expected_commit = schedule_commitment(expected)
    private = args.work / "trial"
    agent = args.work / "agent"
    agent.mkdir()
    planned = {
        "source": args.source,
        **native,
        "scene": args.scene,
        "model": model,
        "schedule_version": SCHEDULE_VERSION,
        "joint_version": JOINT_VERSION,
        "maker_quote_anchor_policy": JOINT_ANCHOR,
        "background_role_allocation_policy": JOINT_ROLES,
        "seed": str(config.seed),
        "firms": 20,
        "background_traders": 100,
        "history_days": 120,
        "formal_windows": 180,
        "schedule_commitment": expected_commit,
    }
    (args.output / "input.json").write_bytes(canonical(planned))
    try:
        with ProcessDecider(
            [sys.executable, str(Path(__file__).with_name("stochastic_schedule_entrant.py"))],
            agent,
            30,
            env=_agent_environment(agent, {}),
        ) as decide:
            report = run_economic_trial(
                config,
                private,
                decide,
                research_schedule_version=SCHEDULE_VERSION,
                research_joint_version=JOINT_VERSION,
                maker_quote_anchor_policy=JOINT_ANCHOR,
                background_role_allocation_policy=JOINT_ROLES,
                world_model=model,
                history_mode="continuous-v1",
                maker_policy="inventory-v1",
                liquidity_profile="notional-v1",
            )
        observed = json.loads((agent / "entrant-observations.json").read_text(encoding="utf-8"))
        assert observed["seen"] == 180 and observed["hidden_keys"] == 0
        projection = hashlib.sha256()
        for view in expected.trading:
            projection.update(canonical(asdict(view)))
        assert observed["world_projection_sha256"] == projection.hexdigest()
        assert report["research_schedule_commitment"] == expected_commit
        assert report["public_projection_sha256"] == expected_commit["public_projection_sha256"]
        assert (
            report["status"] == "research-completed"
            and report["research_schedule_regeneration_verified"]
        )
        assert (
            report["research_joint_manifest_verified"]
            and report["research_joint_version"] == JOINT_VERSION
        )
        assert report["maker_quote_anchor_policy"] == JOINT_ANCHOR
        assert report["background_role_allocation_policy"] == JOINT_ROLES
        assert report["recovery_verified"] and report["traded_prehistory"]["recovery_verified"]
        assert not (private / "report.json").exists()
        assert "independent_metrics" not in report and "terminal_liquidation" not in report
        for candidate in (report, dict(report, status="completed")):
            try:
                _validate_report(candidate, {}, {})
            except ValueError as exc:
                assert str(exc) == "standalone research evidence is not a matrix result"
            else:
                raise AssertionError("research admitted to matrix")
        # New operator-only reconstruction from retained disk evidence, no mutation.
        paths = [
            private / k
            for k in (
                "world-config.json",
                "research-report.json",
                "private-research-schedule.json",
                "market.sqlite3",
                "private-research-joint.json",
                "market-manifest.json",
            )
        ]
        if gen is generate_network_world:
            paths.append(private / "private-network-ledger.jsonl")
        before = {p.name: file_hash(p) for p in paths}
        rebuilt = gen(
            WorldConfig(**json.loads(paths[0].read_text(encoding="utf-8"))),
            schedule_version=SCHEDULE_VERSION,
        )
        assert (
            json.loads(paths[2].read_text(encoding="utf-8"))
            == schedule_commitment(rebuilt)
            == expected_commit
        )
        if gen is generate_network_world:
            ledger, rebuilt = verify_network_ledger(rebuilt, paths[-1])
            assert ledger == report["network_accounting"]["ledger_sha256"]
        joint = report["research_joint_manifest"]
        regenerated_manifest = _init_manifest(
            rebuilt,
            report["maker_depth_multiplier"],
            report["liquidity_profile"],
            report["history_mode"],
            background_role_allocation_policy=JOINT_ROLES,
        )
        assert joint == verify_joint_manifest(
            rebuilt,
            joint["market_policy_settings"],
            regenerated_manifest.model_dump(mode="json"),
            private / "private-research-joint.json",
            private / "market-manifest.json",
        )
        replay = _replay(
            paths[3],
            rebuilt,
            report["maker_depth_multiplier"],
            report,
            report["liquidity_profile"],
            history_mode=report["history_mode"],
            expected_history=report["traded_prehistory"],
            background_role_allocation_policy=JOINT_ROLES,
        )
        assert canonical(replay) == canonical(
            (
                report["state_fingerprint"],
                report["research_metrics"],
                report["evaluation_error"],
                report["research_terminal_liquidation"],
            )
        )
        assert eligibility_diagnostic(rebuilt) == report["research_eligibility"]
        assert {p.name: file_hash(p) for p in paths} == before
        # Causality independent of participant. Physical release may be observed
        # through ordinary T+2 statements before a later headline.
        normal = gen(
            WorldConfig(config.seed, "normal", firms=20, background_traders=100),
            schedule_version=SCHEDULE_VERSION,
        )
        events = rebuilt.private_events
        earliest = min(
            [e.release_day * 6 + e.release_window for e in events]
            + [(e.effective_day + 2) * 6 for e in events if e.capacity_bps < 10000]
        )
        assert (
            normal.history == rebuilt.history
            and normal.trading[:earliest] == rebuilt.trading[:earliest]
        )
        if args.scene == "information_noise":
            assert normal.truth == rebuilt.truth
            assert observed["news"][1]["correction"] == observed["news"][0]["event"]
        result = {
            "status": "research-completed",
            "input": planned,
            "observations": observed,
            "recovery_verified": True,
            "offline_read_only_replay_verified": True,
            "joint_manifest": joint,
            "joint_manifest_verified": True,
            "no_official_report": True,
            "matrix_admission_rejected": True,
            "public_prefix_verified": True,
            "eligibility": report["research_eligibility"],
            "durable_actions": report["storage_profile"]["durable_submit_cancel_actions"],
            "database_bytes": report["database_bytes"],
            "wall_seconds": report["wall_seconds"],
            "sampled_peak_rss_bytes": report["storage_profile"]["sampled_peak_rss_bytes"],
            "sampled_peak_workspace_bytes": report["storage_profile"][
                "sampled_peak_workspace_bytes"
            ],
            "state_fingerprint": report["state_fingerprint"],
            "evidence_sha256": before,
        }
        validate_cell_provenance(
            result, read_json(args.output / "input.json"), args.source, modules
        )
    except BaseException as exc:
        (args.output / "result.json").write_bytes(
            canonical({"status": "failed", "input": planned, "error_type": type(exc).__name__})
        )
        raise
    (args.output / "result.json").write_bytes(canonical(result))


if __name__ == "__main__":
    main()

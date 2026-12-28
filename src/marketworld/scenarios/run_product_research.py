"""Launch an actual standard 20/100 research market; external clients connect via HTTP."""

from __future__ import annotations

import argparse
import json
import secrets
import threading
from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from marketworld.evaluation.exam_registry_research import open_public_board
from marketworld.scenarios.economic_trial import TrialBudget, run_economic_trial
from marketworld.scenarios.economic_world import WorldConfig
from marketworld.scenarios.exam_launch import load_launch, select_solver
from marketworld.scenarios.exam_stimulus import ExamStimulusPlan, load_exam_plan
from marketworld.scenarios.live_physical_operator import (
    LiveOperatorChannel,
    publish,
    read_packet,
    signed_response,
)
from marketworld.scenarios.physical_selective_fact import PhysicalFactGrant
from marketworld.scenarios.product_research import Mode, ProductBridge

SEED = 314159265


def launch(
    root: Path,
    mode: Mode,
    physical: bool,
    *,
    deadline: float = 30,
    wall: int = 600,
    early_fact: bool = False,
    exam_plan: ExamStimulusPlan | None = None,
    solver_identity: dict[str, str] | None = None,
    launch_edition: dict[str, Any] | None = None,
    publications: Mapping[str, tuple[Path, str]] | None = None,
) -> dict[str, Any]:
    if mode == "scripted-exam-demo":
        if (
            exam_plan is None
            or solver_identity is None
            or launch_edition is None
            or physical
            or early_fact
        ):
            raise ValueError("scripted exam requires approved plan/solver identity only")
        if deadline != 30 or wall != 600:
            raise ValueError("scripted exam has exact committed budgets")
    elif exam_plan is not None or solver_identity is not None or launch_edition is not None:
        raise ValueError("exam identity disallowed in other modes")
    for path, sha in (publications or {}).values():
        open_public_board(path, sha)
    scripted_physical = exam_plan is not None and exam_plan.physical_command is not None
    if early_fact and not physical:
        raise ValueError("selective fact requires live physical command")
    if (physical or mode == "benchmark-rehearsal") and deadline != 30:
        raise ValueError("physical/rehearsal standard requires exact 30-second decision budget")
    if not 1 <= deadline <= 120:
        raise ValueError("free simulator decision budget must be 1..120 seconds")
    if mode != "simulator" and physical:
        raise ValueError("physical intervention unavailable in benchmark rehearsal")
    with TemporaryDirectory(prefix="marketworld-trusted-director-") as private:
        channel = (
            LiveOperatorChannel(Path(private), secrets.token_bytes(32), 15.0)
            if physical or scripted_physical
            else None
        )
        stop_script = threading.Event()
        scripted_errors: list[str] = []
        scripted_thread: threading.Thread | None = None
        if scripted_physical:
            assert exam_plan is not None and channel is not None
            fixed_command = exam_plan.physical_command
            assert fixed_command is not None

            # Only the trusted manifest command, never a runtime operator HTTP edit.
            def fixed_operator() -> None:
                try:
                    while not stop_script.wait(0.025):
                        path = channel.directory / "request.json"
                        if path.exists():
                            request = read_packet(path)
                            publish(
                                channel.directory / "response.json",
                                signed_response(channel.key, request, fixed_command),
                            )
                            return
                except (ValueError, OSError, TimeoutError) as exc:
                    scripted_errors.append(type(exc).__name__)

            scripted_thread = threading.Thread(target=fixed_operator, daemon=True)
            scripted_thread.start()
        try:
            with ProductBridge(
                root,
                mode,
                deadline,
                channel,
                exam_plan,
                solver_identity,
                launch_edition,
                publications,
            ) as bridge:
                print(
                    json.dumps(
                        {
                            "url": bridge.url,
                            "entrant_token": bridge.token,
                            "operator_token": bridge.operator_token,
                            "mode": mode,
                            "research_only": True,
                        }
                    ),
                    flush=True,
                )
                result = run_economic_trial(
                    exam_plan.world_config() if exam_plan is not None else WorldConfig(SEED),
                    root,
                    bridge,
                    physical_director_trial=physical or scripted_physical,
                    live_physical_operator=channel,
                    physical_fact_grant=(
                        exam_plan.fact_grant
                        if exam_plan is not None
                        else PhysicalFactGrant()
                        if early_fact
                        else None
                    ),
                    world_model="economic-network-accounting-v2",
                    maker_policy="inventory-v1",
                    liquidity_profile="notional-v1",
                    history_mode="continuous-v1",
                    maker_quote_anchor_policy="reference-on-untraded-v1",
                    background_role_allocation_policy="seeded-stratified-v1",
                    willingness_policy="bounded-willingness-v1",
                    background_group_traders=16,
                    range_codec="zstd-19",
                    budget=TrialBudget(wall_seconds=wall),
                    http_ready_timeout=180.0,
                )
                if scripted_errors:
                    raise RuntimeError("trusted scripted physical operator failed")
                return result
        finally:
            stop_script.set()
            if scripted_thread is not None:
                scripted_thread.join(timeout=2)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument(
        "--mode",
        choices=("simulator", "benchmark-rehearsal", "scripted-exam-demo"),
        default="simulator",
    )
    p.add_argument("--physical", action="store_true", help="trusted one-shot D5 operator channel")
    p.add_argument("--wall", type=int, default=600)
    p.add_argument(
        "--early-fact",
        action="store_true",
        help="fixed authenticated D6 grant; requires --physical",
    )
    p.add_argument(
        "--decision-seconds",
        type=float,
        default=30,
        help="free simulator only (physical/rehearsal fixed 30s)",
    )
    p.add_argument("--exam-manifest", type=Path)
    p.add_argument("--exam-sha")
    p.add_argument("--exam-launch-edition", type=Path)
    p.add_argument("--exam-edition-sha")
    p.add_argument("--solver-id")
    p.add_argument("--solver-artifact-sha")
    p.add_argument("--solver-invocation-sha")
    p.add_argument(
        "--board",
        nargs=3,
        action="append",
        metavar=("ID", "PUBLIC_FILE", "SHA256"),
        help="operator-approved immutable public board; can be repeated",
    )
    a = p.parse_args()
    fields = (a.exam_manifest, a.exam_sha, a.exam_launch_edition, a.exam_edition_sha, a.solver_id)
    plan = None
    solver = None
    edition = None
    if a.mode == "scripted-exam-demo":
        if not all(fields):
            p.error("scripted exam requires plan/edition files, expected SHAs and solver ID")
        plan = load_exam_plan(a.exam_manifest, a.exam_sha)
        edition = load_launch(a.exam_launch_edition, a.exam_edition_sha, plan)
        solver = select_solver(edition, a.solver_id)
        if (
            a.solver_artifact_sha is not None
            and a.solver_artifact_sha != solver["artifact_sha256"]
            or a.solver_invocation_sha is not None
            and a.solver_invocation_sha != solver["invocation_sha256"]
        ):
            p.error("solver commitments differ from approved launch edition")
    elif any(v is not None for v in (*fields, a.solver_artifact_sha, a.solver_invocation_sha)):
        p.error("exam manifest/solver identity restricted to scripted-exam-demo")
    boards = {}
    for board_id, path, sha in a.board or []:
        if board_id in boards:
            p.error("duplicate board ID")
        boards[board_id] = (Path(path).resolve(), sha)
    report = launch(
        a.output,
        a.mode,
        a.physical,
        deadline=a.decision_seconds,
        wall=a.wall,
        early_fact=a.early_fact,
        exam_plan=plan,
        solver_identity=solver,
        launch_edition=edition,
        publications=boards,
    )
    print(
        json.dumps(
            {
                "status": report["status"],
                "ranking_eligible": False,
                "result_file": str(a.output / "participant-result.json"),
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    main()

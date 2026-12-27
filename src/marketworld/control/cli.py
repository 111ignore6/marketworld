"""Command-line access to the multi-run control plane.

The CLI is a thin shell over :mod:`marketworld.control`. Every command prints
JSON so scripts and the future local UI can consume the same shapes the HTTP
router returns, and only evaluation loads the market recovery engine.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import signal
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

from marketworld.control.artifacts import ArtifactError, ArtifactManager
from marketworld.control.batches import (
    BATCH_KIND,
    batch_progress,
    batch_worker_spec,
    evaluate_batch,
    register_batch,
)
from marketworld.control.economic_matrix import ECONOMIC_MATRIX_KIND, economic_matrix_worker_spec
from marketworld.control.economics import ECONOMIC_KIND, economic_worker_spec
from marketworld.control.isolation import IsolationError, WorkspaceLock, free_bytes
from marketworld.control.registry import (
    ACTIONS,
    ControlError,
    RunRecord,
    RunRegistry,
    RunState,
)
from marketworld.control.resources import ResourceLimits, read_resources
from marketworld.control.worker import Supervisor, WorkerError, WorkerSpec

DEFAULT_ROOT_ENV: str = "MARKETWORLD_CONTROL_ROOT"
DEFAULT_ROOT: str = ".marketworld-control"


def _record_payload(record: RunRecord) -> dict[str, Any]:
    return {
        "run_id": record.run_id,
        "request_id": record.request_id,
        "label": record.label,
        "seed": record.seed,
        "state": record.state.value,
        "config": record.config,
        "config_fingerprint": record.config_fingerprint,
        "workspace": record.workspace,
        "owner_pid": record.owner_pid,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
        "started_at": record.started_at,
        "finished_at": record.finished_at,
        "heartbeat_at": record.heartbeat_at,
        "failure_code": record.failure_code,
    }


def _load_config(document: str | None, path: str | None) -> dict[str, Any]:
    if document is not None and path is not None:
        raise SystemExit("pass either --config or --config-file, not both")
    raw = document
    if path is not None:
        raw = Path(path).read_text(encoding="utf-8")
    if raw is None:
        return {}
    payload = json.loads(raw)
    if not isinstance(payload, dict):
        raise SystemExit("run configuration must be a JSON object")
    return payload


def _worker_spec(command: str | None) -> Callable[[RunRecord], WorkerSpec]:
    """Resolve the command for each run: per-run config first, then --worker-command.

    Without either, the run fails on its own with ``worker_spec_invalid`` instead of
    the supervisor refusing to start, so one misconfigured run cannot block the rest.
    """
    parts: tuple[str, ...] | None = None
    if command is not None:
        parts = tuple(shlex.split(command, posix=os.name != "nt"))
        if not parts:
            raise SystemExit("--worker-command must contain at least one token")

    def spec_for(record: RunRecord) -> WorkerSpec:
        if record.config.get("kind") == BATCH_KIND:
            return batch_worker_spec(record)
        if record.config.get("kind") == ECONOMIC_KIND:
            return economic_worker_spec(record)
        if record.config.get("kind") == ECONOMIC_MATRIX_KIND:
            return economic_matrix_worker_spec(record)
        configured = record.config.get("command")
        if (
            isinstance(configured, list) and configured
            and all(isinstance(item, str) for item in configured)
        ):
            selected = tuple(configured)
        elif parts is None:
            raise WorkerError(
                f"run {record.run_id} has no command; "
                "set config.command or pass --worker-command"
            )
        else:
            selected = parts
        limits = record.config.get("limits", {})
        if not isinstance(limits, dict):
            raise WorkerError("limits must be a JSON object")
        return WorkerSpec(
            command=selected, timeout_seconds=record.config.get("timeout_seconds"),
            limits=ResourceLimits(**limits),
        )

    return spec_for


def _prune(registry: RunRegistry, *, older_than_seconds: float, apply: bool) -> int:
    artifacts = ArtifactManager(registry)
    candidates = artifacts.cleanup_candidates(older_than_seconds=older_than_seconds)
    results: list[dict[str, Any]] = []
    for run_id in candidates:
        try:
            freed = artifacts.workspace_bytes(run_id)
        except ArtifactError:
            freed = 0
        if not apply:
            results.append({"run_id": run_id, "freed_bytes": freed, "removed": False})
            continue
        try:
            results.append(artifacts.prune(run_id))
        except (ArtifactError, ControlError) as exc:
            results.append({"run_id": run_id, "removed": False, "error": str(exc)})
    print(json.dumps(
        {
            "applied": apply,
            "older_than_seconds": older_than_seconds,
            "candidates": len(candidates),
            "freed_bytes": sum(int(item["freed_bytes"]) for item in results),
            "runs": results,
        },
        sort_keys=True, indent=2, ensure_ascii=False,
    ))
    return 0


def _status_payload(
    registry: RunRegistry,
    root: Path,
    *,
    stale_seconds: float,
    retention_seconds: float,
) -> dict[str, Any]:
    counts = registry.counts()
    active = [
        _record_payload(record)
        for state in (RunState.RUNNING, RunState.PAUSED, RunState.INTERRUPTED)
        for record in registry.list_runs(states=frozenset({state}), limit=200)
    ]
    try:
        audit: dict[str, Any] = registry.audit_summary()
    except ControlError as exc:
        audit = {"intact": False, "error": str(exc)}
    try:
        free = free_bytes(root)
    except OSError:
        free = 0
    return {
        "root": str(root),
        "counts": counts,
        "active": active,
        "audit": audit,
        "free_bytes": free,
        "stale_candidates": [
            record.run_id for record in registry.stale_runs(stale_after_seconds=stale_seconds)
        ],
        "cleanup_candidates": ArtifactManager(registry).cleanup_candidates(
            older_than_seconds=retention_seconds,
        ),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="marketworld-control",
        description="Register, supervise and archive independent MarketWorld runs.",
    )
    parser.add_argument(
        "--root",
        default=os.environ.get(DEFAULT_ROOT_ENV, DEFAULT_ROOT),
        help=f"control-plane data directory (default: ${DEFAULT_ROOT_ENV} or {DEFAULT_ROOT})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="serve trusted operator requests on loopback")
    serve.add_argument("--port", type=int, default=8766)
    serve.add_argument("--supervise", action="store_true", help="continuously dispatch queued runs")
    serve.add_argument("--max-parallel", type=int, default=1, choices=range(1, 9))
    serve.add_argument("--generate-token", action="store_true",
                       help="print a fresh local session token if no environment token is set")
    serve.add_argument("--open-terminal", action="store_true",
                       help="open the local terminal in the default browser after bind")
    sub.add_parser("openapi", help="print the runtime control OpenAPI document")

    create = sub.add_parser("create", help="register a run")
    create.add_argument("--request-id", required=True)
    create.add_argument("--label")
    create.add_argument("--seed", type=int)
    create.add_argument("--config", help="JSON object")
    create.add_argument("--config-file", help="path to a JSON object")

    create_batch = sub.add_parser("create-batch", help="register a verified independent batch plan")
    create_batch.add_argument("--request-id", required=True)
    create_batch.add_argument("--plan", type=Path, required=True)
    create_batch.add_argument("--label")
    batch_status = sub.add_parser("batch-status", help="inspect registered batch progress")
    batch_status.add_argument("run_id")
    batch_evaluation = sub.add_parser(
        "batch-evaluate", help="replay and compare completed batch scores",
    )
    batch_evaluation.add_argument("run_id")

    listing = sub.add_parser("list", help="list registered runs")
    listing.add_argument("--state", action="append", choices=[state.value for state in RunState])
    listing.add_argument("--limit", type=int, default=100)

    show = sub.add_parser("show", help="print one run")
    show.add_argument("run_id")

    resources = sub.add_parser("resources", help="inspect live and last recorded usage")
    resources.add_argument("run_id")

    evaluate = sub.add_parser("evaluate", help="recompute metrics from a completed market")
    evaluate.add_argument("run_id")
    liquidation = sub.add_parser(
        "terminal-liquidation", help="recompute terminal executable-depth diagnostics",
    )
    liquidation.add_argument("run_id")

    act = sub.add_parser("act", help="apply one lifecycle action")
    act.add_argument("run_id")
    act.add_argument("action", choices=list(ACTIONS))
    act.add_argument("--request-id")

    events = sub.add_parser("events", help="print the run event log")
    events.add_argument("run_id")

    artifacts = sub.add_parser("artifacts", help="collect, show or verify run artifacts")
    artifacts.add_argument("run_id")
    artifacts.add_argument("--collect", action="store_true")
    artifacts.add_argument("--verify", action="store_true")

    prune = sub.add_parser("prune", help="delete old finished workspaces")
    prune.add_argument("--older-than-seconds", type=float, default=30 * 24 * 3600.0)
    prune.add_argument(
        "--apply", action="store_true",
        help="delete the candidates (default: list them only)",
    )

    recover = sub.add_parser("recover", help="mark stale workers interrupted")
    recover.add_argument("--stale-seconds", type=float, default=300.0)

    status = sub.add_parser("status", help="summarise the control root")
    status.add_argument("--stale-seconds", type=float, default=300.0)
    status.add_argument("--retention-seconds", type=float, default=30 * 24 * 3600.0)

    audit = sub.add_parser("audit", help="verify the append-only audit chain")
    audit.add_argument("--show-chain", action="store_true", help="include the event chain")

    supervise = sub.add_parser("supervise", help="run queued experiments")
    supervise.add_argument("--max-parallel", type=int, default=1)
    supervise.add_argument(
        "--worker-command", dest="worker_command",
        help="worker command used when a run config has none",
    )
    supervise.add_argument("--until-idle", action="store_true", help="exit when the queue drains")
    supervise.add_argument("--timeout", type=float, default=600.0)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    root = Path(arguments.root).expanduser().resolve()
    try:
        with RunRegistry(root) as registry:
            return _dispatch(arguments, registry, root)
    except (ControlError, ArtifactError, WorkerError, IsolationError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


def _serve_control_app(app: Any, port: int, *, open_terminal: bool = False) -> None:
    """Let Uvicorn's replayed Windows Ctrl+Break unwind Python-owned locks.

    Uvicorn restores the original signal handlers and re-raises a received
    signal after graceful ASGI shutdown. The default Windows SIGBREAK handler
    is a CRT termination, not a Python exception. Use Python's interrupt
    handler as the restored handler so the surrounding registry/root contexts
    can finish, and restore the caller's handler afterwards.
    """
    import uvicorn

    break_signal = getattr(signal, "SIGBREAK", None)
    previous = None
    if break_signal is not None and threading.current_thread() is threading.main_thread():
        previous = signal.signal(break_signal, signal.default_int_handler)
    try:
        if not open_terminal:
            uvicorn.run(
                app, host="127.0.0.1", port=port, proxy_headers=False, access_log=False,
            )
        else:
            # Wait for this exact server to bind, not for some unrelated process
            # that might already answer on the port. No token ever enters a URL.
            import time
            import webbrowser

            server = uvicorn.Server(uvicorn.Config(
                app, host="127.0.0.1", port=port, proxy_headers=False, access_log=False,
            ))

            def open_after_bind() -> None:
                deadline = time.monotonic() + 15
                while not server.started and not server.should_exit:
                    if time.monotonic() >= deadline:
                        return
                    time.sleep(0.05)
                if server.started and not server.should_exit:
                    try:
                        webbrowser.open(f"http://127.0.0.1:{port}/terminal")
                    except OSError:
                        # The printed loopback address is always available.
                        pass

            threading.Thread(target=open_after_bind, daemon=True).start()
            server.run()
    except KeyboardInterrupt:
        # The operator stopped this foreground service. Uvicorn has already
        # handled its lifespan shutdown before replaying the interrupt.
        pass
    finally:
        if break_signal is not None and previous is not None:
            signal.signal(break_signal, previous)


def _dispatch(arguments: argparse.Namespace, registry: RunRegistry, root: Path) -> int:
    if arguments.command in {"serve", "openapi"}:
        import secrets

        from marketworld.control.api import MIN_OPERATOR_TOKEN_LENGTH, control_app

        if arguments.command == "openapi":
            app = control_app(registry, token=secrets.token_urlsafe(32))
            print(json.dumps(app.openapi(), sort_keys=True, allow_nan=False))
            return 0
        token = os.environ.get("MARKETWORLD_CONTROL_TOKEN", "")
        if not token and arguments.generate_token:
            token = secrets.token_urlsafe(32)
            print(f"Local operator session token: {token}", flush=True)
        if len(token) < MIN_OPERATOR_TOKEN_LENGTH or not token.isascii() or any(
            not 33 <= ord(c) <= 126 for c in token
        ):
            raise ControlError("set MARKETWORLD_CONTROL_TOKEN to 16+ printable non-space ASCII")
        if not 1 <= arguments.port <= 65535:
            raise ControlError("port must be in 1..65535")
        print(f"MarketWorld terminal: http://127.0.0.1:{arguments.port}/terminal", flush=True)
        if arguments.supervise:
            # One scheduling owner per root. The separate CLI supervisor uses
            # the same lock; plain read/control-only servers do not dispatch.
            with WorkspaceLock(root, reclaim_dead_owner=True):
                registry.recover(stale_after_seconds=300.0)
                supervisor = Supervisor(
                    registry, spec_for=_worker_spec(None), max_parallel=arguments.max_parallel,
                )
                _serve_control_app(
                    control_app(registry, token=token, supervisor=supervisor), arguments.port,
                    open_terminal=arguments.open_terminal,
                )
        else:
            registry.recover(stale_after_seconds=300.0)
            _serve_control_app(
                control_app(registry, token=token), arguments.port,
                open_terminal=arguments.open_terminal,
            )
        return 0

    if arguments.command == "create":
        record = registry.create(
            request_id=arguments.request_id,
            config=_load_config(arguments.config, arguments.config_file),
            label=arguments.label,
            seed=arguments.seed,
        )
        print(json.dumps(_record_payload(record), sort_keys=True, indent=2, ensure_ascii=False))
        return 0

    if arguments.command == "create-batch":
        record = register_batch(registry, request_id=arguments.request_id,
                                plan_path=arguments.plan, label=arguments.label)
        print(json.dumps(_record_payload(record), sort_keys=True, indent=2, ensure_ascii=False))
        return 0

    if arguments.command == "batch-status":
        print(json.dumps(asdict(batch_progress(registry, arguments.run_id)), allow_nan=False))
        return 0

    if arguments.command == "batch-evaluate":
        print(json.dumps(asdict(evaluate_batch(registry, arguments.run_id)), allow_nan=False))
        return 0

    if arguments.command == "list":
        states = None if not arguments.state else frozenset(RunState(s) for s in arguments.state)
        records = registry.list_runs(states=states, limit=arguments.limit)
        print(json.dumps(
            [_record_payload(record) for record in records],
            sort_keys=True, indent=2, ensure_ascii=False,
        ))
        return 0

    if arguments.command == "show":
        print(json.dumps(
            _record_payload(registry.get(arguments.run_id)),
            sort_keys=True, indent=2, ensure_ascii=False,
        ))
        return 0

    if arguments.command == "resources":
        print(json.dumps(asdict(read_resources(registry, arguments.run_id)), allow_nan=False))
        return 0

    if arguments.command == "evaluate":
        from marketworld.control.evaluation import evaluate_run

        print(json.dumps(asdict(evaluate_run(registry, arguments.run_id)), allow_nan=False))
        return 0

    if arguments.command == "terminal-liquidation":
        from marketworld.control.evaluation import evaluate_terminal_run

        result = evaluate_terminal_run(registry, arguments.run_id)
        print(json.dumps(asdict(result), allow_nan=False))
        return 0

    if arguments.command == "act":
        record = registry.transition(
            arguments.run_id, arguments.action, request_id=arguments.request_id,
        )
        print(json.dumps(_record_payload(record), sort_keys=True, indent=2, ensure_ascii=False))
        return 0

    if arguments.command == "events":
        events = registry.events(arguments.run_id)
        print(json.dumps(
            [
                {"sequence": event.sequence, "kind": event.kind, "at": event.at,
                 "detail": event.detail}
                for event in events
            ],
            sort_keys=True, indent=2, ensure_ascii=False,
        ))
        return 0

    if arguments.command == "artifacts":
        manager = ArtifactManager(registry)
        if arguments.collect:
            manifest = manager.collect(arguments.run_id)
        else:
            manifest = manager.read_manifest(arguments.run_id)
        payload: dict[str, Any] = dict(manifest)
        if arguments.verify:
            payload["problems"] = manager.verify(arguments.run_id)
        print(json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False))
        return 0

    if arguments.command == "prune":
        return _prune(
            registry, older_than_seconds=arguments.older_than_seconds,
            apply=arguments.apply,
        )

    if arguments.command == "recover":
        recovered = registry.recover(stale_after_seconds=arguments.stale_seconds)
        print(json.dumps({"interrupted": [run.run_id for run in recovered]}))
        return 0

    if arguments.command == "status":
        print(json.dumps(
            _status_payload(
                registry, root,
                stale_seconds=arguments.stale_seconds,
                retention_seconds=arguments.retention_seconds,
            ),
            sort_keys=True, indent=2, ensure_ascii=False,
        ))
        return 0

    if arguments.command == "audit":
        try:
            summary = registry.audit_summary()
        except ControlError as exc:
            print(json.dumps({"intact": False, "error": str(exc)}, ensure_ascii=False))
            return 2
        print(json.dumps(summary, sort_keys=True, indent=2, ensure_ascii=False))
        return 0

    if arguments.command == "supervise":
        spec_for = _worker_spec(arguments.worker_command)
        with WorkspaceLock(root, reclaim_dead_owner=True):
            supervisor = Supervisor(
                registry, spec_for=spec_for, max_parallel=arguments.max_parallel,
            )
            try:
                if arguments.until_idle:
                    drained = supervisor.run_until_idle(max_seconds=arguments.timeout)
                else:
                    supervisor.tick()
                    drained = False
            finally:
                supervisor.shutdown()
        print(json.dumps({"drained": bool(drained), "counts": registry.counts()}, sort_keys=True))
        return 0

    raise SystemExit(f"unsupported command: {arguments.command}")


if __name__ == "__main__":
    raise SystemExit(main())

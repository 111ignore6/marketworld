"""Local operator CLI for creating and controlling benchmark runs."""

import argparse
import json
import os
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from marketworld.market.instruments import InstrumentSpec
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import ExperimentConfig
from marketworld.settings import checkpoint_interval_events_from_environment
from marketworld.storage.archive import (
    DEFAULT_MAX_RESTORE_BYTES,
    archive_database,
    reclaim_run,
    restore_database,
)
from marketworld.storage.archive_next import archive_next, restore_next
from marketworld.storage.event_blocks import CODECS, DEFAULT_BLOCK_BYTES
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.v10_operator import add_v10_commands, execute_v10


def _instrument(value: str) -> InstrumentSpec:
    parts = value.split("|")
    if len(parts) != 3:
        raise argparse.ArgumentTypeError(
            "instrument must be ID|NAME|INITIAL_PRICE_TICKS (use '-' for no initial price)"
        )
    instrument_id, name, initial_text = parts
    try:
        initial_price = None if initial_text == "-" else int(initial_text)
        return InstrumentSpec(
            instrument_id=instrument_id,
            name=name,
            initial_price_ticks=initial_price,
        )
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _position(value: str) -> tuple[str, int]:
    instrument_id, separator, quantity_text = value.partition("=")
    if not separator or not instrument_id:
        raise argparse.ArgumentTypeError("position must be INSTRUMENT_ID=QUANTITY")
    try:
        quantity = int(quantity_text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("position quantity must be an integer") from exc
    if quantity < 0:
        raise argparse.ArgumentTypeError("position quantity must be non-negative")
    return instrument_id, quantity


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="marketworld")
    commands = parser.add_subparsers(dest="command", required=True)

    create = commands.add_parser("create-run", help="create a new experiment")
    create.add_argument("--run-id", required=True)
    create.add_argument("--seed", type=int, required=True)
    create.add_argument("--duration-ticks", type=int, required=True)
    create.add_argument("--fee-bps", type=int, default=0)
    create.add_argument("--equity-sample-interval-ticks", type=int)
    create.add_argument("--instrument", type=_instrument, action="append", required=True)

    register = commands.add_parser("register-participant", help="issue a participant token")
    register.add_argument("--run-id", required=True)
    register.add_argument("--participant-id", required=True)
    register.add_argument("--cash-minor", type=int, default=0)
    register.add_argument("--position", type=_position, action="append", default=[])
    register.add_argument(
        "--scope",
        choices=(RunManager.OBSERVATION_SCOPE, RunManager.TRADING_SCOPE),
        action="append",
    )

    for command, help_text in (
        ("start-run", "start a created experiment"),
        ("pause-run", "pause a running experiment"),
        ("resume-run", "resume a paused experiment"),
        ("verify-run", "verify the durable timeline hash chain"),
        ("checkpoint-run", "save a durable experiment state checkpoint"),
    ):
        subcommand = commands.add_parser(command, help=help_text)
        subcommand.add_argument("--run-id", required=True)

    advance = commands.add_parser("advance-run", help="advance simulated time")
    advance.add_argument("--run-id", required=True)
    advance.add_argument("--until-tick", type=int, required=True)
    advance.add_argument("--max-events", type=int)

    status = commands.add_parser("status", help="show run and public market state")
    status.add_argument("--run-id", required=True)

    evaluate = commands.add_parser("evaluate-run", help="evaluate a completed participant run")
    evaluate.add_argument("--run-id", required=True)
    evaluate.add_argument("--participant-id", required=True)
    evaluate.add_argument("--include-curve", action="store_true")

    commands.add_parser("list-runs", help="list stored experiments")
    commands.add_parser(
        "optimize-db", help="reclaim free SQLite pages and refresh planner statistics"
    )
    archive = commands.add_parser("archive-db", help="archive an offline database")
    archive.add_argument("--output", type=Path, required=True)
    archive_run = commands.add_parser("archive-run", help="archive one terminal experiment")
    archive_run.add_argument("--run-id", required=True)
    archive_run.add_argument("--output", type=Path, required=True)
    restore = commands.add_parser("restore-db", help="restore into a new database file")
    restore.add_argument("--archive", type=Path, required=True)
    restore.add_argument("--output", type=Path, required=True)
    restore.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_RESTORE_BYTES)
    reclaim = commands.add_parser("reclaim-run", help="preview or reclaim an archived run")
    reclaim.add_argument("--run-id", required=True)
    reclaim.add_argument("--archive", type=Path, required=True)
    reclaim.add_argument("--backup", type=Path, required=True)
    reclaim.add_argument("--format", choices=("sqlite", "next"), default="sqlite",
                         help="archive format; use next for Storage Next .mwn files")
    reclaim.add_argument("--apply", action="store_true")
    reclaim.add_argument("--confirm-run-id")
    reclaim.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_RESTORE_BYTES)
    next_archive = commands.add_parser("archive-next", help="create a verified full block archive")
    next_archive.add_argument("--output", type=Path, required=True)
    next_archive.add_argument("--run-id", help="archive only this terminal experiment")
    next_archive.add_argument("--codec", choices=CODECS, default="zstd")
    next_archive.add_argument("--block-rows", type=int, default=4096)
    next_archive.add_argument("--block-bytes", type=int, default=DEFAULT_BLOCK_BYTES)
    next_archive.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_RESTORE_BYTES)
    next_restore = commands.add_parser("restore-next", help="restore a full block archive")
    next_restore.add_argument("--archive", type=Path, required=True)
    next_restore.add_argument("--output", type=Path, required=True)
    next_restore.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_RESTORE_BYTES)
    commands.add_parser("list-archived", help="list reclaimed run archive references")
    add_v10_commands(commands.add_parser("v10", help="explicit V10 operator commands"))
    return parser


def main(argv: Sequence[str] | None = None) -> None:
    parser = _parser()
    args = parser.parse_args(argv)
    database_path = os.environ.get(
        "MARKETWORLD_DATABASE_PATH", "runtime/marketworld.sqlite3"
    )
    if args.command == "v10":
        try:
            print(json.dumps(execute_v10(args), indent=2, ensure_ascii=False))
        except Exception as exc:
            parser.exit(2, f"marketworld v10: {type(exc).__name__}: {exc}\n")
        return
    if args.command in {"archive-next", "restore-next"}:
        try:
            next_result = (
                archive_next(
                    Path(database_path), args.output, codec=args.codec, block_rows=args.block_rows,
                    block_bytes=args.block_bytes, max_bytes=args.max_bytes, run_id=args.run_id,
                )
                if args.command == "archive-next"
                else restore_next(args.archive, args.output, args.max_bytes)
            )
            print(json.dumps(next_result, indent=2, ensure_ascii=False))
        except Exception as exc:
            parser.exit(2, f"marketworld: {type(exc).__name__}: {exc}\n")
        return
    if args.command == "reclaim-run":
        try:
            reclaim_result = reclaim_run(
                Path(database_path), args.archive, args.backup, args.run_id,
                apply=args.apply, confirm_run_id=args.confirm_run_id, max_bytes=args.max_bytes,
                archive_format=args.format,
            )
            print(json.dumps(reclaim_result, indent=2, ensure_ascii=False))
        except Exception as exc:
            parser.exit(2, f"marketworld: {type(exc).__name__}: {exc}\\n")
        return
    if args.command in {"archive-db", "archive-run", "restore-db"}:
        try:
            archive_result = (
                archive_database(
                    Path(database_path), args.output, run_id=getattr(args, "run_id", None)
                )
                if args.command in {"archive-db", "archive-run"}
                else restore_database(args.archive, args.output, args.max_bytes)
            )
            print(json.dumps(archive_result, indent=2, ensure_ascii=False))
        except Exception as exc:
            parser.exit(2, f"marketworld: {type(exc).__name__}: {exc}\n")
        return
    store = SQLiteStore(database_path)
    output: dict[str, object]
    try:
        if args.command == "list-archived":
            with store.transaction() as connection:
                rows = connection.execute(
                    "SELECT run_id, head_sequence, hex(head_hash) AS head_hash, "
                    "archive_sha256, archive_path, backup_path, reclaimed_at "
                    "FROM archived_runs ORDER BY run_id"
                ).fetchall()
            print(json.dumps([dict(row) for row in rows], indent=2, ensure_ascii=False))
            return
        if args.command == "optimize-db":
            store.optimize()
            output = {
                "database_maintenance": "completed",
                "database_stats": store.database_stats(),
            }
            print(json.dumps(output, indent=2, ensure_ascii=False))
            return

        manager = RunManager(
            store,
            checkpoint_interval_events=checkpoint_interval_events_from_environment(),
        )
        if args.command == "create-run":
            config = ExperimentConfig(
                run_id=args.run_id,
                seed=args.seed,
                instruments=tuple(args.instrument),
                duration_ticks=args.duration_ticks,
                fee_bps=args.fee_bps,
                equity_sample_interval_ticks=args.equity_sample_interval_ticks,
            )
            manager.create_run(config)
            output = {"run_id": args.run_id, "status": "created"}
        elif args.command == "register-participant":
            positions = dict(args.position)
            if len(positions) != len(args.position):
                parser.error("an instrument position may only be specified once")
            scopes = tuple(args.scope) if args.scope else (
                RunManager.OBSERVATION_SCOPE,
                RunManager.TRADING_SCOPE,
            )
            token = manager.register_participant(
                args.run_id,
                args.participant_id,
                args.cash_minor,
                positions,
                scopes,
            )
            output = {
                "run_id": args.run_id,
                "participant_id": args.participant_id,
                "scopes": scopes,
                "token": token,
                "warning": "Save this token now; only its hash is stored.",
            }
        elif args.command == "start-run":
            manager.start_run(args.run_id)
            output = {"run_id": args.run_id, "status": "running"}
        elif args.command == "pause-run":
            manager.pause_run(args.run_id)
            output = {"run_id": args.run_id, "status": "paused"}
        elif args.command == "resume-run":
            manager.resume_run(args.run_id)
            output = {"run_id": args.run_id, "status": "running"}
        elif args.command == "advance-run":
            result = manager.advance_run(
                args.run_id, args.until_tick, args.max_events
            )
            output = {
                **asdict(result),
                "checkpoint": manager.checkpoint_status(args.run_id),
            }
        elif args.command == "status":
            run = manager.get_run(args.run_id)
            output = {
                "run_id": args.run_id,
                "status": run.status.value,
                "current_tick": run.current_tick,
                "market_revision": run.market_revision,
                "checkpoint": manager.checkpoint_status(args.run_id),
                "instruments": [
                    asdict(run.snapshot(spec.instrument_id))
                    for spec in run.config.instruments
                ],
            }
        elif args.command == "evaluate-run":
            run = manager.get_run(args.run_id)
            metrics = run.evaluate_participant(args.participant_id)
            output = {
                "run_id": args.run_id,
                "participant_id": args.participant_id,
                "metrics": asdict(metrics),
            }
            if args.include_curve:
                output["equity_samples"] = [
                    asdict(sample) for sample in run.equity_samples(args.participant_id)
                ]
        elif args.command == "checkpoint-run":
            sequence = manager.checkpoint_run(args.run_id)
            run = manager.get_run(args.run_id)
            output = {
                "run_id": args.run_id,
                "checkpoint_sequence": sequence,
                "status": run.status.value,
                "current_tick": run.current_tick,
            }
        elif args.command == "verify-run":
            valid = store.verify_hash_chain(args.run_id)
            output = {"run_id": args.run_id, "timeline_hash_chain_valid": valid}
            if not valid:
                print(json.dumps(output, indent=2))
                parser.exit(1, "marketworld: timeline verification failed\n")
        else:
            output = {"runs": store.list_runs()}
        print(json.dumps(output, indent=2, ensure_ascii=False))
    except Exception as exc:
        parser.exit(2, f"marketworld: {type(exc).__name__}: {exc}\n")
    finally:
        store.close()


if __name__ == "__main__":
    main()

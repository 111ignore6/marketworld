"""Normal single-run V10 operator CLI; no implicit legacy database creation."""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from pathlib import Path

from marketworld.runs.checkpoint import (
    DEFAULT_CHECKPOINT_LAYOUT,
    RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
)
from marketworld.storage.action_locator import (
    FINGERPRINT_VERSION,
    K_WAY_SINGLE_RUN_VERSION,
    PACKED_SINGLE_RUN_FINGERPRINT_VERSION,
    RUN_SLOT_LOCATOR_VERSION,
    SEGMENTED_SINGLE_RUN_VERSION,
    SINGLE_RUN_FINGERPRINT_VERSION,
    SINGLE_RUN_ROW_LOCATOR_VERSION,
)
from marketworld.storage.evidence_reader import EvidenceReader
from marketworld.storage.group_commit import open_group_writer
from marketworld.storage.hybrid_candidate import rehydrate_hybrid
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.locator_migration import migrate_v10_to_v11
from marketworld.storage.packed_locator_migration import migrate_v11_to_v12
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import initialize_v10, read_manifest


def add_v10_commands(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="v10_command", required=True)
    serve = commands.add_parser("serve", help="serve a verified V10 experiment on loopback")
    serve.add_argument("--database", type=Path, required=True)
    serve.add_argument("--port", type=int, default=8000, metavar="PORT")
    preview = commands.add_parser(
        "preview", help="start a local browser preview with one-time bootstrap",
    )
    preview.add_argument("--output", type=Path, required=True, help="single-run V10 database path")
    preview.add_argument("--port", type=int, default=8000, metavar="PORT")
    preview.add_argument("--engine", choices=("v10", "v14-lab"), default="v14-lab")
    preview.add_argument("--codec", choices=("deflate", "zstd", "lz4"), default="deflate")
    demo = commands.add_parser(
        "demo", help="run two reference Agents through a local benchmark HTTP service",
    )
    demo.add_argument("--output", type=Path, required=True)
    demo.add_argument("--scenario", type=Path, help="optional deterministic scenario JSON")
    demo.add_argument("--run-id", default="demo")
    demo.add_argument("--engine", choices=("v10", "v14-lab"), default="v14-lab")
    init = commands.add_parser(
        "init", help="initialize one V14 Lab experiment (V10 baseline optional)",
    )
    init.add_argument("--manifest", type=Path, required=True)
    init.add_argument("--output", type=Path, required=True)
    init.add_argument("--engine", choices=("v10", "v14-lab"), default="v14-lab")
    init.add_argument("--codec", choices=("deflate", "zstd", "lz4"), default="deflate")
    build = commands.add_parser("build", help="construct a new V10 from a single-run V8")
    build.add_argument("--source", type=Path, required=True)
    build.add_argument("--output", type=Path, required=True)
    build.add_argument("--run-id", required=True)
    build.add_argument("--through-sequence", type=int, required=True)
    build.add_argument("--block-rows", type=int, default=1024)
    build.add_argument(
        "--codec", choices=("deflate", "zstd", "zstd-19", "lz4"), default="deflate",
    )
    build.add_argument(
        "--omit-locator-run-id", action="store_true",
        help="build schema 11's single-run locator layout",
    )
    build.add_argument(
        "--segmented-locator", action="store_true",
        help="build schema 13's appendable binary-carry locator",
    )
    build.add_argument(
        "--kway-locator-fanout", type=int, choices=(4, 8, 16),
        help="build isolated schema 14 with the selected k-way compaction fanout",
    )
    build.add_argument(
        "--run-slot-locator", action="store_true",
        help="build isolated schema 15 with a direct integer run-slot locator",
    )
    build.add_argument(
        "--single-run-row-locator", action="store_true",
        help="build isolated schema 16 with no per-row run owner or compatibility view",
    )
    build.add_argument("--omit-chain-hashes", action="store_true")
    build.add_argument("--compact-hex-identifiers", action="store_true")
    build.add_argument(
        "--reference-trade-order-ids", action="store_true",
        help="store same-range order IDs as checked v4 action-sequence references",
    )
    migrate = commands.add_parser(
        "migrate-v11", help="create a verified V11 single-run locator copy of a V10 database",
    )
    migrate.add_argument("--database", type=Path, required=True, help="V10 source to retain")
    migrate.add_argument("--output", type=Path, required=True, help="new V11 output path")
    migrate_packed = commands.add_parser(
        "migrate-v12",
        help="create a verified, read-only V12 packed-locator copy of a V11 database",
    )
    migrate_packed.add_argument("--database", type=Path, required=True, help="V11 source to retain")
    migrate_packed.add_argument(
        "--output", type=Path, required=True, help="new read-only V12 candidate path",
    )
    report = commands.add_parser("report", help="create a self-contained verified HTML report")
    report.add_argument("--database", type=Path, required=True)
    report.add_argument("--output", type=Path, required=True)
    for operation in ("backup", "restore"):
        sub = commands.add_parser(operation, help=f"{operation} an offline V10 workspace")
        sub.add_argument("--source", type=Path, required=True)
        sub.add_argument("--output", type=Path, required=True)
        if operation == "restore":
            sub.add_argument("--index-sha256", help="check against a separately retained digest")
    for command in ("inspect", "verify", "checkpoint", "seal", "export-v8"):
        sub = commands.add_parser(command)
        sub.add_argument("--database", type=Path, required=True)
        if command == "export-v8":
            sub.add_argument("--output", type=Path, required=True)
        if command == "seal":
            sub.add_argument("--through-sequence", type=int, required=True)
            sub.add_argument("--block-rows", type=int, default=1024)
            sub.add_argument(
                "--codec", choices=("deflate", "zstd", "zstd-19", "lz4"),
                default="deflate",
            )
            sub.add_argument("--hot-preflight", action="store_true")
            sub.add_argument(
                "--omit-chain-hashes", action="store_true",
                help="store compact ranges and reconstruct event hashes during verification",
            )
            sub.add_argument(
                "--compact-hex-identifiers", action="store_true",
                help="losslessly store 128-character hex identifiers as binary in v3 ranges",
            )
            sub.add_argument(
                "--reference-trade-order-ids", action="store_true",
                help="store same-range order IDs as checked v4 action-sequence references",
            )


def inspect_v10(path: Path) -> dict[str, object]:
    """Read metadata in a pinned snapshot; this is NOT evidence verification."""
    path = path.resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        version = int(db.execute("PRAGMA user_version").fetchone()[0])
        if version not in (
            FINGERPRINT_VERSION, SINGLE_RUN_FINGERPRINT_VERSION,
            PACKED_SINGLE_RUN_FINGERPRINT_VERSION, SEGMENTED_SINGLE_RUN_VERSION,
            K_WAY_SINGLE_RUN_VERSION,
            RUN_SLOT_LOCATOR_VERSION,
            SINGLE_RUN_ROW_LOCATOR_VERSION,
        ):
            raise StorageError("operator command requires V10 isolation for a supported candidate")
        runs = db.execute("SELECT run_id,status,current_tick FROM runs LIMIT 2").fetchall()
        if len(runs) != 1:
            raise StorageError("operator command requires exactly one run")
        run_id, status, tick = runs[0]
        reader = EvidenceReader(db, run_id)
        page_count = int(db.execute("PRAGMA page_count").fetchone()[0])
        page_size = int(db.execute("PRAGMA page_size").fetchone()[0])
        free_pages = int(db.execute("PRAGMA freelist_count").fetchone()[0])
        blocks = db.execute(
            "SELECT COUNT(*) FROM sealed_blocks WHERE run_id=?", (run_id,),
        ).fetchone()[0]
        return {
            "version": version, "run_id": run_id, "status": status,
            "current_tick": tick, "head_sequence": reader.head,
            "sealed_through": reader.prefix, "hot_events": reader.head - reader.prefix,
            "sealed_blocks": blocks, "database_page_bytes": page_count * page_size,
            "reusable_free_page_bytes": free_pages * page_size,
            "evidence_verified": False,
        }


def execute_v10(args: argparse.Namespace) -> dict[str, object]:
    command = args.v10_command
    if command == "report":
        from marketworld.evaluation.html_report import write_report

        return write_report(args.database, args.output)
    if command in ("backup", "restore"):
        from marketworld.storage.workspace_copy import copy_workspace

        return copy_workspace(
            args.source, args.output, restore=command == "restore",
            expected_sha256=getattr(args, "index_sha256", None),
        )
    if command == "demo":
        from marketworld.demo import run_demo

        return run_demo(
            args.output, scenario_path=args.scenario, run_id=args.run_id, engine=args.engine,
        )
    if command == "init":
        return initialize_v10(
            args.output, read_manifest(args.manifest), codec=args.codec, engine=args.engine,
        )
    if command == "migrate-v11":
        return migrate_v10_to_v11(args.database, args.output)
    if command == "migrate-v12":
        return migrate_v11_to_v12(args.database, args.output)
    if command == "build":
        built = build_hybrid_direct(
            args.source, args.output, args.run_id, through_sequence=args.through_sequence,
            block_rows=args.block_rows, codec=args.codec, compact=True,
            omit_locator_run_id=args.omit_locator_run_id,
            omit_chain_hashes=args.omit_chain_hashes,
            compact_hex_identifiers=args.compact_hex_identifiers,
            reference_trade_order_ids=args.reference_trade_order_ids,
            segmented_locator=args.segmented_locator,
            run_slot_locator=args.run_slot_locator,
            single_run_row_locator=args.single_run_row_locator,
            kway_locator_fanout=args.kway_locator_fanout,
        )
        # Raw equivalence precedes publication; semantic recovery is separate.
        # Retain a failed candidate for diagnosis; never silently delete it.
        return {"construction": built, "recovery": recover_hybrid(args.output)}
    info = inspect_v10(args.database)
    run_id = str(info["run_id"])
    version = info["version"]
    if not isinstance(version, int):
        raise StorageError("operator schema version is invalid")
    if command == "inspect":
        return info
    if command == "verify":
        return {"version": info["version"], "recovery": recover_hybrid(args.database)}
    if command == "export-v8":
        # Caller excludes writers throughout both operations.
        recover_hybrid(args.database)
        return rehydrate_hybrid(args.database, args.output)
    if command not in {"checkpoint", "seal"}:
        raise ValueError("unsupported V10 command")
    if version == PACKED_SINGLE_RUN_FINGERPRINT_VERSION:
        raise StorageError("schema 12 is a read-only migration candidate")
    with open_group_writer(
        args.database, run_id, required_version=version,
        checkpoint_layout=(
            RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
            if version == K_WAY_SINGLE_RUN_VERSION else DEFAULT_CHECKPOINT_LAYOUT
        ),
    ) as writer:
        if command == "checkpoint":
            return {"run_id": run_id, "checkpoint_sequence": writer.checkpoint()}
        # No external anchor is created or published implicitly.
        return dict(writer.seal(
            through_sequence=args.through_sequence, block_rows=args.block_rows,
            codec=args.codec, hot_preflight=args.hot_preflight,
            omit_chain_hashes=args.omit_chain_hashes,
            compact_hex_identifiers=args.compact_hex_identifiers,
            reference_trade_order_ids=args.reference_trade_order_ids,
        ))


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="marketworld")
    add_v10_commands(parser)
    try:
        args = parser.parse_args(argv)
        if args.v10_command == "serve":
            if not 1 <= args.port <= 65535:
                parser.error("port must be between 1 and 65535")
            import uvicorn

            from marketworld.api.app import create_app

            uvicorn.run(create_app(v10_path=args.database), host="127.0.0.1",
                        port=args.port, workers=1)
            return
        if args.v10_command == "preview":
            if not 1 <= args.port <= 65535:
                parser.error("port must be between 1 and 65535")
            from secrets import token_urlsafe

            import uvicorn

            from marketworld.api.app import create_app
            from marketworld.api.local_control import LocalControlAuthority
            from marketworld.api.local_run_backend import LocalRunBackend

            capability = token_urlsafe(32)
            host = f"127.0.0.1:{args.port}"
            app = create_app(
                local_control_backend=LocalRunBackend(
                    args.output, codec=args.codec, engine=args.engine,
                ),
                local_bootstrap_capability=capability,
                local_control_authority=LocalControlAuthority(host, f"http://{host}"),
            )
            print(f"MarketWorld Local Preview: http://{host}/local", flush=True)
            print(f"One-time local capability: {capability}", flush=True)
            uvicorn.run(
                app, host="127.0.0.1", port=args.port, workers=1, access_log=False,
            )
            return
        print(json.dumps(execute_v10(args), indent=2, ensure_ascii=False))
    except Exception as exc:
        parser.exit(2, f"marketworld: {type(exc).__name__}: {exc}\n")


if __name__ == "__main__":
    main()

"""Separate opt-in blind operator CLI; official ranking explicitly unavailable.

Usage: python -m marketworld.scenarios.blind_operator --help
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from marketworld.scenarios.blind_operator_plan import (
    VERSION,
    BlindPlan,
    canonical_reveal,
    check_private_path,
    create_manifest,
    hex64,
    load_manifest,
    require,
)
from marketworld.scenarios.product_research import canonical, digest


def create_exclusive(path: Path, payload: bytes, mode: int = 0o600) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags, mode), "wb") as f:
        f.write(payload)
        f.flush()
        os.fsync(f.fileno())


def prepare(root: Path) -> dict[str, Any]:
    root.mkdir(mode=0o700)
    check_private_path(root, directory=True)
    private = root / "private-commitment"
    private.mkdir(mode=0o700)
    check_private_path(private, directory=True)
    m = create_manifest()
    create_exclusive(private / "manifest.json", canonical(m) + b"\n")
    check_private_path(private / "manifest.json", directory=False)
    public = {"version": VERSION, "commitment_sha256": digest(m), "ranking_eligible": False}
    create_exclusive(root / "public-commitment.json", canonical(public) + b"\n")
    return public


def check(root: Path, expected: str) -> Path:
    require(hex64(expected), "an externally recorded SHA-256 commitment is mandatory")
    check_private_path(root, directory=True)
    public = json.loads((root / "public-commitment.json").read_bytes())
    require(
        public == {"version": VERSION, "commitment_sha256": expected, "ranking_eligible": False},
        "operator public commitment differs from external commitment",
    )
    private = root / "private-commitment" / "manifest.json"
    load_manifest(private, expected, private=True)
    return private


def start(root: Path, expected: str) -> dict[str, Any]:
    private = check(root, expected)
    market = root / "private-market"
    require(not market.exists(), "one-use committed market already opened; no retry or overwrite")
    # Dedicated trusted operator CLI process ONLY. Exact proven adapter, no changes
    # to existing known demo's runtime/Plan modules, no concurrent libraries/hosts.
    from marketworld.scenarios import paced_http_full_runtime as runtime

    namespace = vars(runtime)
    previous_plan, previous_seed = namespace["Plan"], namespace["SEED"]
    frozen_manifest = load_manifest(private, expected, private=True)

    def factory(profile: str, path: Path) -> BlindPlan:
        return BlindPlan(profile, path, expected)

    namespace["Plan"] = factory
    namespace["SEED"] = frozen_manifest["world_config"]["seed"]
    try:
        return runtime.run_session(market, "v2-scripted", private, expected)
    finally:
        namespace["Plan"] = previous_plan
        namespace["SEED"] = previous_seed


def reveal(root: Path, expected: str, output: Path) -> dict[str, Any]:
    private = check(root, expected)
    from marketworld.scenarios.blind_operator_verify import verify_completed

    require(not output.exists(), "reveal output already exists")
    raw, proof = verify_completed(private, expected, root / "private-market")
    # Only output after full actual independent durable verification and ACK.
    create_exclusive(output, raw)
    return proof


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--windows-acl-prepared",
        action="store_true",
        help="Confirm pre-provisioned separate operator-only Windows ACL; CLI does not certify ACL",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare", help="generate private plan; stdout only safe public commitment")
    p.add_argument("operator_dir", type=Path)
    for cmd in ("start", "reveal"):
        p = sub.add_parser(cmd)
        p.add_argument("operator_dir", type=Path)
        p.add_argument("--expected-commitment", required=True)
        if cmd == "reveal":
            p.add_argument("--output", type=Path, required=True)
    p = sub.add_parser(
        "check-reveal", help="public canonical commitment check only (not evidence replay)"
    )
    p.add_argument("revealed_file", type=Path)
    p.add_argument("--expected-commitment", required=True)
    args = parser.parse_args(argv)
    if not __debug__:
        parser.error("optimized Python disables guarded runtime assertions")
    if args.command != "check-reveal" and os.name == "nt" and not args.windows_acl_prepared:
        parser.error("Windows requires a pre-provisioned operator-only directory ACL")
    os.umask(0o077)
    try:
        if args.command == "prepare":
            result = prepare(args.operator_dir.absolute())
        elif args.command == "start":
            result = start(args.operator_dir.absolute(), args.expected_commitment)
        elif args.command == "reveal":
            result = reveal(
                args.operator_dir.absolute(), args.expected_commitment, args.output.absolute()
            )
        else:
            require(args.revealed_file.stat().st_size <= 65536, "reveal file exceeds bound")
            canonical_reveal(args.revealed_file.read_bytes(), args.expected_commitment)
            result = {
                "commitment_opened": True,
                "ranking_eligible": False,
                "independent_replay_verified": False,
            }
    except (ValueError, OSError, AssertionError, RuntimeError, TypeError, KeyError) as exc:
        # Never echo a primitive value or traceback that could expose the private
        # plan; retain protected operator-private files for diagnostics.
        print(
            f"blind operator request refused ({type(exc).__name__}); no rank admission",
            file=sys.stderr,
        )
        raise SystemExit(2) from None
    print(json.dumps(result, sort_keys=True), flush=True)


if __name__ == "__main__":
    main()

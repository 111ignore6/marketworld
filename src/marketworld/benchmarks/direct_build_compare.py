"""Compare clone and direct hybrid builds on the same synthetic source."""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marketworld.benchmarks.hybrid_advanced import RUN_ID
from marketworld.benchmarks.million_certification import _stage


def compare_builds(root: Path, pairs: int, codec: str = "zstd") -> dict[str, Any]:
    if type(pairs) is not int or not 1 <= pairs <= 500_000:
        raise ValueError("pairs must be 1..500000")
    root = root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=False)
    stages = {
        stage: _stage(stage, root, pairs, codec, "short")
        for stage in ("generate", "v9", "v9-direct", "recover-v9", "recover-v9-direct")
    }
    before = stages["generate"]["result"]["live_state_fingerprint"]
    for stage in ("recover-v9", "recover-v9-direct"):
        if stages[stage]["result"]["runs"][RUN_ID]["state_fingerprint"] != before:
            raise RuntimeError("candidate changed live recovered state")
    result = {
        "github_sha": os.environ.get("GITHUB_SHA"),
        "actions": pairs * 2, "codec": codec,
        "exact_recovery_match": True,
        "clone": stages["v9"], "direct": stages["v9-direct"],
        "notes": [
            "One source, single sample per build, fresh subprocesses.",
            "Additional peak subtracts initial workspace bytes for each stage; "
            "100 ms samples are lower bounds, not allocated disk quotas.",
            "Both candidates verify raw evidence and exact recovery; direct also "
            "explicitly compares every copied metadata field.",
            "No production switch; single-run direct path only.",
        ],
    }
    with (root / "build-compare.json").open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")
    return result


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--pairs", type=int, default=50_000)
    parser.add_argument("--codec", choices=("zstd", "deflate", "lz4"), default="zstd")
    args = parser.parse_args(argv)
    print(json.dumps(compare_builds(args.workdir, args.pairs, args.codec),
                     indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()

"""Stage A installed-runtime lock freeze; no exchange I/O or market."""
from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path

from marketworld.scenarios.runtime_source_lock_v1 import (
    ExpectedRuntimeArtifactsV1, RuntimeArtifactsV1,
    build_runtime_source_lock_v1, verify_runtime_source_lock_v1,
)


def main() -> None:
    p=argparse.ArgumentParser()
    p.add_argument("bundle",type=Path)
    p.add_argument("--expected-existing-lock-sha")
    x=p.parse_args()
    bundle=x.bundle
    expected=ExpectedRuntimeArtifactsV1(**json.loads((bundle/"expected-artifacts.json").read_bytes()))
    host=list((bundle/"host").glob("*.whl"))
    if len(host)!=1:raise ValueError("exactly one host wheel")
    artifacts=RuntimeArtifactsV1(bundle/"source.zip",host[0],bundle/"wheelhouse",bundle/"runtime-win-cp312-hashes.txt")
    lock_path=bundle/"runtime-source-lock.json"
    if x.expected_existing_lock_sha is None:
        if lock_path.exists():raise ValueError("external source lock already exists")
        raw=build_runtime_source_lock_v1(artifacts,expected,tooling_metadata_only=())
        lock_path.write_bytes(raw)
        expected_lock_sha=sha256(raw).hexdigest()
    else:
        raw=lock_path.read_bytes()
        expected_lock_sha=x.expected_existing_lock_sha
    admission=verify_runtime_source_lock_v1(raw,expected_lock_sha,artifacts=artifacts,expected_artifacts=expected)
    print(json.dumps({"scope":"installed source gate only, no exchange or market; external actual approval separate",
                      "admission":asdict(admission)},sort_keys=True))


if __name__=="__main__":
    main()

"""Source-only public-known pair identity check; no actual generator, DB or market."""
from pathlib import Path
from inspect import signature

from marketworld.scenarios.bound_policy_core import digest
from marketworld.scenarios.public_known_hold_pair import (
    PublicKnownHoldPairV1, build_public_known_hold_pair_bytes,
)
from marketworld.scenarios.public_known_hold_formal import PublicKnownHoldFormalEngineV1
from marketworld.scenarios.public_known_hold_runtime import run_public_known_hold_pair
from marketworld.scenarios.runtime_source_lock_v1 import ExpectedRuntimeArtifactsV1

root = Path(__file__).resolve().parents[2]
raw = (root / "tools" / "exam_stimulus_known_demo.json").read_bytes()
# Synthetic source artifact identities only; NOT actual admission/source lock.
artifacts = ExpectedRuntimeArtifactsV1("1"*40, "2"*40, "3"*64, "4"*64, "5"*64)
plan = build_public_known_hold_pair_bytes(raw, expected_source_lock_sha256="6"*64, expected_artifacts=artifacts)
pair = PublicKnownHoldPairV1(plan, digest(plan), raw, "6"*64, artifacts)
h, h0 = pair.arm("H"), pair.arm("H0")
assert h.commitment != h0.commitment and h.record()["physical_command"] and h.record()["fact_grant"]
assert h0.record()["physical_command"] is h0.record()["fact_grant"] is None
assert h.record()["same_public_authored_events_sha256"] == h0.record()["same_public_authored_events_sha256"]
try:
    build_public_known_hold_pair_bytes(raw.replace(b"314159265", b"314159266"),
                                     expected_source_lock_sha256="6"*64, expected_artifacts=artifacts)
except ValueError:
    print("changed known fixture / seed rejected")
else:
    raise AssertionError("changed known fixture accepted")
print("actual exact published known fixture source identity and distinct H/H0 typed plan, no nominal generation/DB")
print("runner signature", signature(run_public_known_hold_pair))

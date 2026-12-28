"""Produce pure legacy canonical manifest, config payload and known Plan identities."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from marketworld.market.instruments import InstrumentSpec
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import config_fingerprint
from marketworld.runs.experiment import ExperimentConfig
from marketworld.scenarios import paced_http_full_plan
from marketworld.scenarios.paced_http_full_plan import Plan
from marketworld.scenarios.paced_http_full_runtime import KNOWN_PLANS
from marketworld.storage.v10_init import InitManifest


FIXTURE = {
    "run_id": "fee-manifest-pure-fixture-v1", "seed": 20261229,
    "duration_ticks": 120, "equity_sample_interval_ticks": 1, "fee_bps": 5,
    "instruments": [{"instrument_id": "F01", "name": "fixture", "lot_size": 1,
                     "initial_price_ticks": 1972}],
    "participants": [{"participant_id": "entrants-fixture", "cash_minor": 31567}],
}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def reference():
    manifest = InitManifest.model_validate(FIXTURE)
    config = ExperimentConfig(
        manifest.run_id, manifest.seed,
        tuple(InstrumentSpec(**item.model_dump()) for item in manifest.instruments),
        manifest.duration_ticks, manifest.fee_bps, manifest.equity_sample_interval_ticks,
    )
    fixture = Path(paced_http_full_plan.__file__).resolve().parent / "fixtures/exam_stimulus_known_demo.json"
    ids = {profile: Plan(profile, fixture).commitment for profile in KNOWN_PLANS}
    assert ids == KNOWN_PLANS
    return {
        "manifest_canonical_sha256": sha(canonical(manifest.model_dump(mode="json"))),
        "manifest_schema_sha256": sha(canonical(InitManifest.model_json_schema())),
        "run_create_config_sha256": sha(canonical(RunManager._config_payload(config))),
        "config_fingerprint": config_fingerprint(config),
        "known_plan_ids": ids,
    }


if __name__ == "__main__":
    print(json.dumps(reference(), sort_keys=True))

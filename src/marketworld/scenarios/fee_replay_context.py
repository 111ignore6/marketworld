"""Small shared preflight and bound replay ledger digest, no market execution."""
from __future__ import annotations

import json
from collections.abc import Iterable
from hashlib import sha256

from marketworld.market.fee_policy import LEGACY_FEE_POLICY
from marketworld.participants.service import RunManager
from marketworld.runs.experiment import FeeBoundExperimentConfig, ExperimentConfig, ExperimentRun
from marketworld.storage.fee_policy_manifest import manifest_to_config
from marketworld.storage.sqlite import SQLiteStore
from marketworld.storage.v10_init import InitManifest


def require_legacy_replay_config(store: SQLiteStore, manifest: InitManifest) -> ExperimentConfig:
    """An old replay must not even construct a shadow market for carry data."""
    if type(manifest) is not InitManifest:
        raise ValueError("legacy replay requires unversioned legacy manifest")
    config = manifest_to_config(manifest)
    if type(config) is not ExperimentConfig or config.fee_policy != LEGACY_FEE_POLICY:
        raise ValueError("legacy replay refuses nonlegacy execution policy")
    row = store.run_record(config.run_id)
    first = store.timeline_record(config.run_id, 1, include_trades=False)
    if (
        row is None or row["run_id"] != config.run_id
        or not RunManager._matches_config_payload(config, row["config"])
        or first is None or first["sequence"] != 1 or first["tick"] != 0
        or first["event_type"] != "run_created"
        or not RunManager._matches_config_payload(config, first["payload"])
    ):
        raise ValueError("legacy replay opening config differs; no carry fallback")
    return config


def replayed_fee_state_sha256(run: ExperimentRun, participant_ids: Iterable[str]) -> str:
    """Digest of real replayed ledger state (not an independent fee reducer).

    Exposes no per-participant remainder in a public record. Independent paid
    settlement accounting and fee API are separate next steps.
    """
    if type(run.config) is not FeeBoundExperimentConfig:
        raise ValueError("bound replay fee state requires committed carry identity")
    accounts = []
    for pid in sorted(participant_ids):
        value = run.account(pid).fee_remainder
        if type(value) is not int or not 0 <= value < 10000:
            raise ValueError("invalid replayed fee remainder")
        accounts.append([pid, value])
    revenue = run._market.fee_revenue_minor
    if type(revenue) is not int or revenue < 0:
        raise ValueError("invalid replayed system fee balance")
    record = {
        "fee_execution_binding": run.config.fee_execution_binding.record(),
        "fee_policy": run.config.fee_policy,
        "fee_bps": run.config.fee_bps,
        "current_tick": run.current_tick,
        "system_fee_revenue_minor": revenue,
        "account_remainders": accounts,
    }
    return sha256(json.dumps(record, sort_keys=True, separators=(",", ":"),
                             allow_nan=False).encode()).hexdigest()

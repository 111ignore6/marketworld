"""Committed v2 fee execution genesis and independent read-only recovery.

Separate opt-in research entrypoints, not registered product/HTTP/CLI routes.
No implicit fee policy. Exact immutable input bytes are the only admission data.
"""
from __future__ import annotations

import json

from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Protocol

from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import config_fingerprint
from marketworld.runs.experiment import (
    FeeBoundExperimentConfig,
    FeeExecutionBinding,
    RunStatus,
    bind_fee_execution_config,
)
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.events import ScenarioEvent
from marketworld.storage.fee_policy_manifest import (
    FeePolicyInitManifestV2,
    parse_execution_manifest,
    verify_bound_config,
)
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import InitManifest, _initialize_v10_from_config


def _verified_genesis(
    *, manifest_bytes: bytes, edition_bytes: bytes, expected_edition_sha256: str,
    expected_economic_plan_sha256: str, expected_actual_source_sha256: str,
) -> tuple[InitManifest, FeeBoundExperimentConfig]:
    """Verify immutable external bytes then freshly parse all opening declarations."""
    config = verify_bound_config(
        manifest_bytes=manifest_bytes, edition_bytes=edition_bytes,
        expected_edition_sha256=expected_edition_sha256,
        expected_economic_plan_sha256=expected_economic_plan_sha256,
        expected_actual_source_sha256=expected_actual_source_sha256,
    )
    parsed = parse_execution_manifest(manifest_bytes)
    if type(parsed) is not FeePolicyInitManifestV2:
        raise ValueError("committed fee execution requires exact v2 envelope")
    binding = FeeExecutionBinding(
        schema_version=2,
        manifest_sha256=sha256(manifest_bytes).hexdigest(),
        edition_sha256=sha256(edition_bytes).hexdigest(),
    )
    return parsed.genesis, bind_fee_execution_config(config, binding)


@dataclass(frozen=True, slots=True)
class PreparedFeeExecution:
    """Immutable externally committed input retained across execution/replay.

    No mutable caller-supplied genesis object or override config is retained.
    Creating a new context re-verifies the external identity and source binding.
    """

    manifest_bytes: bytes
    edition_bytes: bytes
    expected_edition_sha256: str
    expected_economic_plan_sha256: str
    expected_actual_source_sha256: str
    config: FeeBoundExperimentConfig = field(init=False)

    def __post_init__(self) -> None:
        _, config = _verified_genesis(
            manifest_bytes=self.manifest_bytes, edition_bytes=self.edition_bytes,
            expected_edition_sha256=self.expected_edition_sha256,
            expected_economic_plan_sha256=self.expected_economic_plan_sha256,
            expected_actual_source_sha256=self.expected_actual_source_sha256,
        )
        object.__setattr__(self, "config", config)

    def genesis(self) -> InitManifest:
        parsed = parse_execution_manifest(self.manifest_bytes)
        if type(parsed) is not FeePolicyInitManifestV2:
            raise ValueError("committed fee execution requires v2 envelope")
        return parsed.genesis

    def verify_store_opening(self, store: _GenesisRecords) -> int:
        """Compare exact actual opening records before any replay/market actions."""
        return _verify_genesis_records(store, self.genesis(), self.config)


def initialize_fee_execution_v2(
    output: Path, *, manifest_bytes: bytes, edition_bytes: bytes,
    expected_edition_sha256: str, expected_economic_plan_sha256: str,
    expected_actual_source_sha256: str, codec: str = "zstd-19",
    participant_tokens: Mapping[str, str] | None = None,
) -> dict[str, object]:
    """Explicit committed research-only V14 Lab genesis; no unbound override.

    No caller-provided model object is passed after verification. The same
    immutable committed bytes supply config, accounts and scheduled events.
    Actual staged recovery and bound opening-record checks precede publication.
    """
    context = PreparedFeeExecution(
        manifest_bytes=manifest_bytes, edition_bytes=edition_bytes,
        expected_edition_sha256=expected_edition_sha256,
        expected_economic_plan_sha256=expected_economic_plan_sha256,
        expected_actual_source_sha256=expected_actual_source_sha256,
    )
    return _initialize_v10_from_config(
        output, context.genesis(), config=context.config, engine="v14-lab", codec=codec,
        participant_tokens=dict(participant_tokens) if participant_tokens is not None else None,
    )


class _GenesisRecords(Protocol):
    def list_runs(self) -> tuple[dict[str, object], ...]: ...
    def participants_for_run(self, run_id: str) -> tuple[dict[str, object], ...]: ...
    def timeline_record(
        self, run_id: str, sequence: int, include_trades: bool = True,
    ) -> dict[str, object] | None: ...


def _require(condition: bool, detail: str) -> None:
    if not condition:
        raise StorageError(detail)


def _verify_genesis_records(
    store: _GenesisRecords, genesis: InitManifest, config: FeeBoundExperimentConfig,
) -> int:
    """Check actual immutable ordered opening admission against exact commitment.

    This is independent of checkpoint state. It does not itself verify hash
    chain or replay; the read-only database verifier below also does both.
    """
    _require(type(config) is FeeBoundExperimentConfig, "bound fee config required")
    run_id = config.run_id
    expected_payload = RunManager._config_payload(config)
    runs = store.list_runs()
    _require(len(runs) == 1, "bound execution database must contain exactly one run")
    _require(
        runs[0]["run_id"] == run_id
        and RunManager._matches_config_payload(config, runs[0]["config"]),
        "persisted run config differs from exact bound commitment",
    )
    current_sequence = 1

    def same_json(left: object, right: object) -> bool:
        return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
            right, sort_keys=True, allow_nan=False
        )

    def event(event_type: str, payload: dict[str, object]) -> None:
        nonlocal current_sequence
        actual = store.timeline_record(run_id, current_sequence, include_trades=False)
        if actual is None:
            raise StorageError("missing committed genesis event")
        _require(
            type(actual["sequence"]) is int and actual["sequence"] == current_sequence
            and type(actual["tick"]) is int and actual["tick"] == 0
            and actual["event_type"] == event_type and same_json(actual["payload"], payload),
            "ordered committed genesis event differs",
        )
        if event_type == "start":
            _require(actual.get("response") == {"status": "running"}, "genesis start not admitted")
        current_sequence += 1

    event("run_created", expected_payload)
    participants = {r["participant_id"]: r for r in store.participants_for_run(run_id)}
    _require(len(participants) == len(genesis.participants), "opening participant roster differs")
    seen = set()
    for item in genesis.participants:
        _require(item.participant_id not in seen, "duplicate committed participant")
        seen.add(item.participant_id)
        row = participants.get(item.participant_id)
        if row is None:
            raise StorageError("missing committed opening participant")
        token_hash = row["token_hash"]
        if not isinstance(token_hash, bytes) or len(token_hash) != 32:
            raise StorageError("invalid participant token commitment")
        _require(
            same_json(row["initial_cash_minor"], item.cash_minor)
            and same_json(row["initial_positions"], item.positions)
            and same_json(row["scopes"], item.scopes),
            "persisted participant opening assets or scopes differ",
        )
        event("participant_registered", {
            "participant_id": item.participant_id,
            "initial_cash_minor": item.cash_minor,
            "initial_positions": item.positions,
            "scopes": item.scopes,
            "token_hash": token_hash.hex(),
        })
    for item in genesis.events:
        declared = ScenarioEvent(
            item.event_id, item.event_type, item.schema_version, item.tick, item.payload,
        )
        event("scenario_event_scheduled", declared.to_record())
    event("start", {})
    return current_sequence - 1


def _verify_bound_database(
    path: Path, genesis: InitManifest, config: FeeBoundExperimentConfig,
    *, expected_genesis_head: int | None = None,
) -> dict[str, object]:
    """Read-only actual database commitment check + independent full recovery."""
    with closing(_HybridReadStore(path)) as store:
        start_sequence = _verify_genesis_records(store, genesis, config)
        _require(store.verify_hash_chain(config.run_id), "bound market hash chain invalid")
        manager = RunManager(store)
        recovered = manager.get_run(config.run_id)
        _require(
            type(recovered.config) is FeeBoundExperimentConfig and recovered.config == config,
            "recovered config differs from exact externally committed execution identity",
        )
        head = store.timeline_head_sequence(config.run_id)
        if expected_genesis_head is not None:
            _require(
                head == expected_genesis_head and recovered.current_tick == 0
                and recovered.status is RunStatus.RUNNING,
                "published genesis head or status differs",
            )
        return {
            "verified": True,
            "run_id": config.run_id,
            "fee_policy": config.fee_policy,
            "fee_execution_binding": config.fee_execution_binding.record(),
            "bound_config_fingerprint": config_fingerprint(config),
            "state_fingerprint": stream_state_fingerprint(recovered),
            "start_sequence": start_sequence,
            "head_sequence": head,
            "current_tick": recovered.current_tick,
            "ranking_eligible": False,
        }


def verify_fee_execution_recovery(
    database: Path, *, manifest_bytes: bytes, edition_bytes: bytes,
    expected_edition_sha256: str, expected_economic_plan_sha256: str,
    expected_actual_source_sha256: str,
) -> dict[str, object]:
    """Require external edition identity again before independent read-only replay."""
    context = PreparedFeeExecution(
        manifest_bytes=manifest_bytes, edition_bytes=edition_bytes,
        expected_edition_sha256=expected_edition_sha256,
        expected_economic_plan_sha256=expected_economic_plan_sha256,
        expected_actual_source_sha256=expected_actual_source_sha256,
    )
    return _verify_bound_database(database, context.genesis(), context.config)

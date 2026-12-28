"""Initialize a single authoritative V10 run without a retained V8 database."""

from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY, LEGACY_FEE_POLICY
from marketworld.market.instruments import InstrumentSpec
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import (
    DEFAULT_CHECKPOINT_LAYOUT,
    EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
    RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
)
from marketworld.runs.experiment import ExperimentConfig, FeeBoundExperimentConfig
from marketworld.scenarios.events import ScenarioEvent
from marketworld.storage.archive import _destination, _publish
from marketworld.storage.hybrid_candidate import _seal
from marketworld.storage.hybrid_direct import build_hybrid_direct
from marketworld.storage.hybrid_recovery import recover_hybrid
from marketworld.storage.sqlite import SQLiteStore, StorageError
from marketworld.tokens import is_base64url_token

Identifier = Annotated[str, Field(min_length=1, max_length=128)]
Amount = Annotated[int, Field(ge=0, le=2**63 - 1)]
Positive = Annotated[int, Field(ge=1, le=2**63 - 1)]
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
ProductEngine = Literal["v10", "v14-lab"]


class InstrumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    instrument_id: Identifier
    name: Annotated[str, Field(min_length=1, max_length=256)]
    lot_size: Positive = 1
    min_price_ticks: Positive = 1
    max_price_ticks: Positive = 2_147_483_647
    initial_price_ticks: Positive | None = None


class ParticipantInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    participant_id: Identifier
    cash_minor: Amount = 0
    positions: dict[Identifier, Amount] = Field(default_factory=dict, max_length=512)
    scopes: list[str] = Field(
        default_factory=lambda: [RunManager.OBSERVATION_SCOPE, RunManager.TRADING_SCOPE],
        min_length=1, max_length=2,
    )


class EventInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    event_id: Identifier
    event_type: Identifier
    schema_version: Positive = 1
    tick: Amount
    payload: dict[str, object]


class InitManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    run_id: Identifier
    seed: int = Field(ge=0, lt=2**256)
    duration_ticks: Positive
    fee_bps: int = Field(default=0, ge=0, le=10000)
    equity_sample_interval_ticks: Positive | None = None
    instruments: list[InstrumentInput] = Field(min_length=1, max_length=512)
    participants: list[ParticipantInput] = Field(min_length=1, max_length=1024)
    events: list[EventInput] = Field(default_factory=list, max_length=10000)


def read_manifest(path: Path) -> InitManifest:
    with path.open("rb") as stream:
        data = stream.read(MAX_MANIFEST_BYTES + 1)
    if len(data) > MAX_MANIFEST_BYTES:
        raise ValueError("V10 initialization manifest exceeds byte limit")
    return InitManifest.model_validate_json(data)


def initialize_v10(
    output: Path, manifest: InitManifest, *, codec: str = "deflate",
    participant_tokens: Mapping[str, str] | None = None,
    local_control_request: tuple[bytes, bytes] | None = None,
    engine: ProductEngine = "v10",
    checkpoint_layout: str | None = None,
    research_fee_policy: str = LEGACY_FEE_POLICY,
) -> dict[str, object]:
    """Legacy product initializer; only naked legacy manifest and floor policy.

    The previous standalone carry fixture remains reproducible on its exact
    historical branch. In this version carry requires committed v2 admission.
    """
    if type(manifest) is not InitManifest:
        raise ValueError("legacy initialization requires an exact legacy manifest")
    if type(research_fee_policy) is not str or research_fee_policy != LEGACY_FEE_POLICY:
        raise ValueError("nonlegacy fee requires explicit committed v2 initialization")
    config = ExperimentConfig(
        manifest.run_id, manifest.seed,
        tuple(InstrumentSpec(**item.model_dump()) for item in manifest.instruments),
        manifest.duration_ticks, manifest.fee_bps, manifest.equity_sample_interval_ticks,
    )
    return _initialize_v10_from_config(
        output, manifest, config=config, codec=codec,
        participant_tokens=participant_tokens, local_control_request=local_control_request,
        engine=engine, checkpoint_layout=checkpoint_layout,
    )


def _initialize_v10_from_config(
    output: Path, manifest: InitManifest, *, config: ExperimentConfig,
    codec: str, participant_tokens: Mapping[str, str] | None = None,
    local_control_request: tuple[bytes, bytes] | None = None,
    engine: ProductEngine, checkpoint_layout: str | None = None,
) -> dict[str, object]:
    """Shared authoritative staging; internal, never an untrusted entry point."""
    if engine not in ("v10", "v14-lab"):
        raise ValueError("unsupported product engine")
    lab = engine == "v14-lab"
    bound = type(config) is FeeBoundExperimentConfig
    if bound:
        if (
            config.fee_policy != ACCOUNT_CARRY_FEE_POLICY or not lab
            or local_control_request is not None or checkpoint_layout is not None
        ):
            raise ValueError("committed carry requires explicit standalone V14 Lab initialization")
    elif type(config) is not ExperimentConfig or config.fee_policy != LEGACY_FEE_POLICY:
        raise ValueError("unsupported uncommitted fee configuration")
    if type(manifest) is not InitManifest:
        raise ValueError("expected exact validated genesis payload")
    instruments = tuple(InstrumentSpec(**item.model_dump()) for item in manifest.instruments)
    if (
        config.run_id != manifest.run_id or config.seed != manifest.seed
        or config.instruments != instruments or config.duration_ticks != manifest.duration_ticks
        or config.fee_bps != manifest.fee_bps
        or config.equity_sample_interval_ticks != manifest.equity_sample_interval_ticks
    ):
        raise ValueError("genesis payload differs from verified configuration")
    if type(config) is FeeBoundExperimentConfig:
        from marketworld.storage.fee_policy_manifest import (
            FeePolicyInitManifestV2, canonical_manifest,
        )

        envelope = FeePolicyInitManifestV2(
            schema_version=2, fee_policy="account-carry-fee-v1", genesis=manifest,
        )
        if (
            sha256(canonical_manifest(envelope)).hexdigest()
            != config.fee_execution_binding.manifest_sha256
        ):
            raise ValueError("genesis participants/events differ from committed manifest")
    layout = RESERVATION_HISTORY_CHECKPOINT_COMPRESSION if lab else DEFAULT_CHECKPOINT_LAYOUT
    if checkpoint_layout is not None:
        if not lab or checkpoint_layout != EQUITY_HISTORY_CHECKPOINT_COMPRESSION:
            raise ValueError("unsupported experimental genesis checkpoint layout")
        layout = checkpoint_layout
    instrument_ids = {item.instrument_id for item in manifest.instruments}
    participant_ids = {item.participant_id for item in manifest.participants}
    if len(instrument_ids) != len(instruments):
        raise ValueError("duplicate instrument identity")
    if len(participant_ids) != len(manifest.participants):
        raise ValueError("duplicate participant identity")
    for item in manifest.participants:
        if not item.positions.keys() <= instrument_ids:
            raise ValueError("unknown initial position instrument")
        if len(set(item.scopes)) != len(item.scopes):
            raise ValueError("duplicate participant scope")
    if participant_tokens is not None:
        if set(participant_tokens) != participant_ids:
            raise ValueError("participant token IDs must exactly match the manifest")
        values = tuple(participant_tokens.values())
        if (
            any(not is_base64url_token(value) for value in values)
            or len(set(values)) != len(values)
        ):
            raise ValueError("participant tokens must be unique base64url random tokens")
    if local_control_request is not None and (
        not isinstance(local_control_request, tuple)
        or len(local_control_request) != 2
        or any(type(digest) is not bytes or len(digest) != 32
               for digest in local_control_request)
        or participant_tokens is None
    ):
        raise ValueError("invalid local control request metadata")
    output = _destination(output)

    def check_sidecars() -> None:
        for suffix in ("-wal", "-shm", "-journal", ".writer-lock"):
            path = output.with_name(output.name + suffix)
            if path.exists() or path.is_symlink():
                raise FileExistsError("existing V10 output sidecar or writer lock")

    check_sidecars()
    tokens: dict[str, str] = {}
    with TemporaryDirectory(prefix=".mw-init-", dir=output.parent) as directory:
        bootstrap = Path(directory) / "bootstrap.db"
        staged = Path(directory) / "candidate.db" if lab else bootstrap
        store = SQLiteStore(bootstrap)
        try:
            manager = RunManager(store, checkpoint_interval_events=None, checkpoint_layout=layout)
            manager.create_run(config)
            for item in manifest.participants:
                if participant_tokens is None:
                    tokens[item.participant_id] = manager.register_participant(
                        config.run_id, item.participant_id, item.cash_minor,
                        item.positions, tuple(item.scopes),
                    )
                else:
                    tokens[item.participant_id] = manager._register_participant_with_token(
                        config.run_id, item.participant_id, item.cash_minor,
                        item.positions, tuple(item.scopes),
                        token=participant_tokens[item.participant_id],
                    )
            for event in manifest.events:
                manager.schedule_scenario_event(config.run_id, ScenarioEvent(
                    event.event_id, event.event_type, event.schema_version,
                    event.tick, event.payload,
                ))
            manager.start_run(config.run_id)
            head = manager.checkpoint_run(config.run_id)
            if not store.verify_hash_chain(config.run_id):
                raise StorageError("invalid genesis evidence")
            expected = _state_fingerprint(
                manager.get_run(config.run_id).export_state(include_journal=False),
            )
        finally:
            store.close()
        if lab:
            built = build_hybrid_direct(
                bootstrap, staged, config.run_id, through_sequence=head,
                codec=codec, compact=True, omit_chain_hashes=True,
                compact_hex_identifiers=True, reference_trade_order_ids=True,
                kway_locator_fanout=8,
            )
            if built.get("version") != 14 or built.get("exact_raw_evidence_match") is not True:
                raise StorageError("V14 genesis construction differs")
        with closing(sqlite3.connect(staged, isolation_level=None)) as db:
            if db.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                raise StorageError("V10 initialization requires DELETE journal")
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("PRAGMA synchronous=FULL")
            if not lab:
                _seal(db, config.run_id, head, 1024, codec, compact=True)
            if local_control_request is not None:
                key_digest, request_digest = local_control_request
                db.execute("BEGIN IMMEDIATE")
                try:
                    db.execute("""
                        CREATE TABLE marketworld_local_control_request (
                            schema_version INTEGER PRIMARY KEY CHECK (schema_version = 1),
                            run_id TEXT NOT NULL,
                            idempotency_key_digest BLOB NOT NULL
                                CHECK (length(idempotency_key_digest) = 32),
                            request_digest BLOB NOT NULL
                                CHECK (length(request_digest) = 32)
                        ) WITHOUT ROWID
                    """)
                    db.execute(
                        "INSERT INTO marketworld_local_control_request VALUES (1, ?, ?, ?)",
                        (config.run_id, key_digest, request_digest),
                    )
                    db.commit()
                except BaseException:
                    if db.in_transaction:
                        db.rollback()
                    raise
        report = recover_hybrid(staged)
        recovered = report["runs"][config.run_id]
        if (
            not report["verified"] or recovered["head_sequence"] != head
            or recovered["state_fingerprint"] != expected or recovered["status"] != "running"
        ):
            raise StorageError("V10 genesis recovery differs from initialized state")
        if type(config) is FeeBoundExperimentConfig:
            # External commitments have already been verified by the dedicated
            # entrypoint. Independently inspect actual sealed genesis identity
            # and recovered configuration before publishing any DB.
            from marketworld.storage.fee_execution_init import _verify_bound_database

            _verify_bound_database(staged, manifest, config, expected_genesis_head=head)
        check_sidecars()
        _publish(staged, output)
    return {
        "version": 14 if lab else 10, "run_id": config.run_id, "database": str(output),
        "head_sequence": head, "verified": True,
        "database_bytes": output.stat().st_size,
        "retained_v8_source": False,
        **({"fee_execution_binding": config.fee_execution_binding.record()}
           if type(config) is FeeBoundExperimentConfig else {}),
        "participant_tokens": tokens,
        "warning": "Save these tokens securely now; only their hashes are stored.",
    }

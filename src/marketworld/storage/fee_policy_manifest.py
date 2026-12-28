"""Additive committed fee-policy manifest/edition for isolated research.

Legacy InitManifest class/parser and its bytes remain unchanged. This module
has no I/O, no run creation and no market side effects. It is not yet wired
into the live initializer, history, transport or scoring paths.
"""
from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any, Final, Literal, TypeAlias, cast

from pydantic import BaseModel, ConfigDict, Field, model_validator

from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY
from marketworld.market.instruments import InstrumentSpec
from marketworld.runs.checkpoint import config_fingerprint
from marketworld.runs.experiment import ExperimentConfig
from marketworld.storage.v10_init import MAX_MANIFEST_BYTES, InitManifest

FeePolicyId = Literal["account-carry-fee-v1"]
Sha256 = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$", min_length=64, max_length=64)]
EDITION_VERSION: Final = "marketworld-fee-execution-edition-v2"
MAX_EDITION_BYTES = 65536


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _require(condition: bool, detail: str) -> None:
    if not condition:
        raise ValueError(detail)


def _unique_object(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in items:
        _require(key not in result, "duplicate manifest field")
        result[key] = value
    return result


def _reject_constant(value: str) -> Any:
    raise ValueError("nonfinite JSON value")


def _json_object(raw: bytes, max_bytes: int) -> dict[str, Any]:
    _require(type(raw) is bytes and 0 < len(raw) <= max_bytes, "invalid commitment bytes")
    value = json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    _require(type(value) is dict, "commitment must be a JSON object")
    return cast(dict[str, Any], value)


def _config(genesis: InitManifest, fee_policy: FeePolicyId | None = None) -> ExperimentConfig:
    instruments = tuple(InstrumentSpec(**item.model_dump()) for item in genesis.instruments)
    if fee_policy is None:
        # Preserve the original legacy constructor. Omitted policy retains
        # exact old per-fill-floor state/checkpoint/serialized config identity.
        return ExperimentConfig(
            genesis.run_id, genesis.seed, instruments, genesis.duration_ticks,
            genesis.fee_bps, genesis.equity_sample_interval_ticks,
        )
    _require(fee_policy == ACCOUNT_CARRY_FEE_POLICY, "unknown new fee policy")
    return ExperimentConfig(
        genesis.run_id, genesis.seed, instruments, genesis.duration_ticks,
        genesis.fee_bps, genesis.equity_sample_interval_ticks, fee_policy,
    )


class FeePolicyInitManifestV2(BaseModel):
    """Explicit execution envelope, deliberately NOT a legacy InitManifest subclass.

    Its nested genesis retains the old model exactly; old initializer cannot
    accidentally accept this wrapper as if it were an old naked manifest.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    schema_version: Literal[2]
    fee_policy: FeePolicyId
    genesis: InitManifest

    @model_validator(mode="before")
    @classmethod
    def check_raw_version(cls, value: Any) -> Any:
        if type(value) is dict:
            _require(type(value.get("schema_version")) is int, "v2 version must be integer")
            _require(type(value.get("fee_policy")) is str, "explicit fee policy required")
        return value

    @model_validator(mode="after")
    def check_version_and_policy(self) -> FeePolicyInitManifestV2:
        _require(type(self.schema_version) is int and self.schema_version == 2, "invalid version")
        _require(type(self.fee_policy) is str, "invalid fee policy type")
        _require("fee_bps" in self.genesis.model_fields_set, "v2 requires explicit fee rate")
        _require(type(self.genesis.fee_bps) is int, "v2 fee rate must be integer")
        _require(all(i.lot_size == 1 for i in self.genesis.instruments), "v2 requires unit lots")
        _config(self.genesis, self.fee_policy)
        return self


ExecutionManifest: TypeAlias = InitManifest | FeePolicyInitManifestV2


def canonical_manifest(manifest: ExecutionManifest) -> bytes:
    if type(manifest) not in (InitManifest, FeePolicyInitManifestV2):
        raise ValueError("unsupported manifest type")
    return _canonical(manifest.model_dump(mode="json"))


def parse_execution_manifest(raw: bytes) -> ExecutionManifest:
    """Strict dispatch for new path; existing legacy read_manifest() untouched.

    A legacy object has no schema/version/policy envelope at all. New v2
    must contain explicit matching policy+version and canonical full bytes.
    Unknown or incomplete versions never fall back to legacy.
    """
    value = _json_object(raw, MAX_MANIFEST_BYTES)
    versioned_fields = {"schema_version", "fee_policy", "genesis"}
    if not versioned_fields.intersection(value):
        return InitManifest.model_validate_json(raw)
    _require(type(value.get("schema_version")) is int, "explicit v2 version required")
    _require(value["schema_version"] == 2, "unsupported version")
    result = FeePolicyInitManifestV2.model_validate_json(raw)
    _require(canonical_manifest(result) == raw, "v2 manifest must have exact canonical bytes")
    return result


def manifest_to_config(manifest: ExecutionManifest) -> ExperimentConfig:
    """Shared pure genesis/history/recovery configuration constructor.

    Only actual validated types (not arbitrary subclasses) are accepted.
    Reparse new bytes to check mutable nested state after model construction;
    callers must verify the expected edition binding before any market I/O.
    """
    if type(manifest) is InitManifest:
        return _config(manifest)
    if type(manifest) is FeePolicyInitManifestV2:
        # Revalidate nested legacy model state instead of trusting mutation
        # under a frozen outer Pydantic envelope. No implicit fee-policy arg.
        validated = FeePolicyInitManifestV2.model_validate_json(canonical_manifest(manifest))
        return _config(validated.genesis, validated.fee_policy)
    raise ValueError("unsupported manifest type")


class FeeExecutionEditionV2(BaseModel):
    """New domain; old economic plan SHA is reference, NOT carry identity."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    version: Literal["marketworld-fee-execution-edition-v2"]
    economic_plan_sha256: Sha256
    execution_manifest_sha256: Sha256
    configuration_fingerprint: Sha256
    actual_source_sha256: Sha256
    manifest_schema_version: Literal[2]
    fee_policy: FeePolicyId
    fee_bps: Annotated[int, Field(ge=0, le=10000)]
    fee_denominator: Literal[10000]
    reserve_rule: Literal["unit-share-ceil-v1"]
    carry_scope: Literal["account-all-sides-instruments-from-genesis-v1"]
    settlement_order: Literal["durable-sequence-trade-index-v1"]
    engine: Literal["v14-lab"]
    ranking_eligible: Literal[False]

    @model_validator(mode="before")
    @classmethod
    def check_raw_types(cls, value: Any) -> Any:
        if type(value) is dict:
            _require(type(value.get("manifest_schema_version")) is int, "version must be integer")
            _require(type(value.get("fee_denominator")) is int, "denominator must be integer")
            _require(type(value.get("ranking_eligible")) is bool, "rank gate must be boolean")
        return value

    @model_validator(mode="after")
    def check_types(self) -> FeeExecutionEditionV2:
        _require(type(self.manifest_schema_version) is int, "version must be integer")
        _require(type(self.fee_denominator) is int, "denominator must be integer")
        _require(type(self.ranking_eligible) is bool, "ranking gate must be boolean")
        return self


def canonical_edition(edition: FeeExecutionEditionV2) -> bytes:
    if type(edition) is not FeeExecutionEditionV2:
        raise ValueError("unsupported edition type")
    return _canonical(edition.model_dump(mode="json"))


def build_fee_execution_edition(
    manifest: FeePolicyInitManifestV2,
    *, economic_plan_sha256: str, actual_source_sha256: str,
) -> FeeExecutionEditionV2:
    if type(manifest) is not FeePolicyInitManifestV2:
        raise ValueError("carry edition requires explicit v2 manifest")
    config = manifest_to_config(manifest)
    return FeeExecutionEditionV2(
        version=EDITION_VERSION,
        economic_plan_sha256=economic_plan_sha256,
        execution_manifest_sha256=_sha256(canonical_manifest(manifest)),
        configuration_fingerprint=config_fingerprint(config),
        actual_source_sha256=actual_source_sha256,
        manifest_schema_version=2,
        fee_policy="account-carry-fee-v1",
        fee_bps=config.fee_bps,
        fee_denominator=10000,
        reserve_rule="unit-share-ceil-v1",
        carry_scope="account-all-sides-instruments-from-genesis-v1",
        settlement_order="durable-sequence-trade-index-v1",
        engine="v14-lab",
        ranking_eligible=False,
    )


def verify_bound_config(
    *, manifest_bytes: bytes, edition_bytes: bytes, expected_edition_sha256: str,
    expected_economic_plan_sha256: str, expected_actual_source_sha256: str,
) -> ExperimentConfig:
    """Before any market I/O, verify external commitment and every binding.

    Source hash is the externally independently attested build identity;
    this pure adapter binds the expected value but does not attest source.
    Returned frozen config is the same input for genesis and independent replay.
    """
    _json_object(edition_bytes, MAX_EDITION_BYTES)
    _require(
        _sha256(edition_bytes) == expected_edition_sha256, "external edition commitment mismatch"
    )
    edition = FeeExecutionEditionV2.model_validate_json(edition_bytes)
    _require(canonical_edition(edition) == edition_bytes, "edition bytes not canonical")
    manifest = parse_execution_manifest(manifest_bytes)
    if type(manifest) is not FeePolicyInitManifestV2:
        raise ValueError("carry edition cannot admit legacy manifest")
    reconstructed = build_fee_execution_edition(
        manifest,
        economic_plan_sha256=expected_economic_plan_sha256,
        actual_source_sha256=expected_actual_source_sha256,
    )
    _require(
        canonical_edition(reconstructed) == edition_bytes, "edition/manifest/config/source mismatch"
    )
    return manifest_to_config(manifest)

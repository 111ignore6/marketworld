"""Single-run SQLite backend for the trusted loopback control surface."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import sqlite3
from collections.abc import Mapping
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from threading import RLock
from typing import cast

from marketworld.api.v10_gateway import ControlConflict, V10Gateway, open_v10_gateway
from marketworld.runs.experiment import RunStatus
from marketworld.storage.hybrid_recovery import _recover_hybrid
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import InitManifest, ProductEngine, initialize_v10
from marketworld.tokens import is_base64url_token

_IDEMPOTENCY_PATTERN = re.compile(r"^[A-Za-z0-9._~-]{1,128}$")
_LOCAL_CONTROL_REQUEST_TABLE = "marketworld_local_control_request"


class LocalRunConflict(ValueError):
    """A create request conflicts with an existing local run."""


class LocalRunBackend:
    """Own the only V10 writer session used by local run creation and API traffic.

    The path is fixed by the trusted CLI caller. The browser never supplies a
    filesystem path. SQLite remains the only authoritative run store; the
    request fingerprint stored in the same file contains only cryptographic
    digests, never participant credentials.
    """

    def __init__(
        self, output: Path, *, codec: str = "deflate", engine: ProductEngine = "v10",
    ) -> None:
        self._output = Path(output).absolute()
        self._codec = codec
        self._engine = engine
        self._lock = RLock()
        self._gateway_context: AbstractContextManager[V10Gateway] | None = None
        self._gateway: V10Gateway | None = None
        self._request_metadata: tuple[str, bytes, bytes] | None = None
        self._external_status: dict[str, object] | None = None
        self._started = False

    @property
    def gateway(self) -> V10Gateway | None:
        """The recovered single-run gateway, or None before the first create."""
        with self._lock:
            return self._gateway

    @property
    def output_path(self) -> Path:
        """The fixed CLI-owned SQLite path used by the preview lifetime lock."""
        return self._output

    def start(self) -> None:
        """Recover and exclusively open an existing run, if one is present."""
        with self._lock:
            if self._started:
                return
            if self._output.is_symlink():
                raise StorageError("local V10 database path cannot be a symlink")
            if self._output.exists():
                self._open_gateway()
                if self._request_metadata is None:
                    self.close()
                    raise StorageError(
                        "existing V10 database lacks local control request metadata"
                    )
            self._started = True

    def close(self) -> None:
        """Close the gateway and release the cooperative cross-process lock."""
        with self._lock:
            context = self._gateway_context
            self._gateway_context = None
            self._gateway = None
            self._request_metadata = None
            self._external_status = None
            self._started = False
            if context is not None:
                context.__exit__(None, None, None)

    def create_run(
        self,
        manifest: InitManifest,
        participant_tokens: dict[str, str],
        idempotency_key: str,
    ) -> dict[str, object]:
        """Create one V10 run, or replay a verified idempotent request."""
        key_digest, request_digest = self._request_digests(
            manifest, participant_tokens, idempotency_key,
        )
        with self._lock:
            if not self._started:
                self.start()

            if self._gateway is not None:
                self._require_same_request(
                    manifest, key_digest, request_digest, participant_tokens,
                )
                return self._create_response(participant_tokens)

            if self._output.exists() or self._output.is_symlink():
                # The path may have been published by another process between
                # startup and this request. Open and validate its durable request.
                try:
                    self._open_gateway()
                except StorageError:
                    return self._external_create_response(
                        manifest, key_digest, request_digest, participant_tokens,
                    )
                self._require_same_request(
                    manifest, key_digest, request_digest, participant_tokens,
                )
                return self._create_response(participant_tokens)

            try:
                initialize_v10(
                    self._output,
                    manifest,
                    codec=self._codec,
                    engine=self._engine,
                    participant_tokens=participant_tokens,
                    local_control_request=(key_digest, request_digest),
                )
            except FileExistsError:
                # _publish uses a no-overwrite hard link. A simultaneous creator
                # can win after our initial existence check; accept only if its
                # durable request is the same and its evidence recovers cleanly.
                if not self._output.exists() or self._output.is_symlink():
                    raise
                try:
                    self._open_gateway()
                except StorageError:
                    # If another first publisher already owns the writer lock,
                    # independently verify its completed DB and exact request.
                    return self._external_create_response(
                        manifest, key_digest, request_digest, participant_tokens,
                    )
                self._require_same_request(
                    manifest, key_digest, request_digest, participant_tokens,
                )
                return self._create_response(participant_tokens)

            self._open_gateway()
            self._require_same_request(
                manifest, key_digest, request_digest, participant_tokens,
            )
            return self._create_response(participant_tokens)

    def status(self) -> dict[str, object]:
        with self._lock:
            gateway = self._gateway
            if gateway is None:
                if self._external_status is not None:
                    return dict(self._external_status)
                return {
                    "run_id": None,
                    "status": "not_created",
                    "current_tick": None,
                    "duration_ticks": None,
                    "market_revision": None,
                }
            raw = gateway.status()
            return {
                "run_id": raw["run_id"],
                "status": raw["status"],
                "current_tick": raw["current_tick"],
                "duration_ticks": raw["duration_ticks"],
                "market_revision": raw["market_revision"],
            }

    def results(self) -> dict[str, object]:
        with self._lock:
            gateway = self._gateway
            if gateway is None:
                if self._external_status is not None:
                    return {
                        "run_id": self._external_status["run_id"],
                        "status": self._external_status["status"],
                        "participants": [],
                    }
                return {"run_id": None, "status": "not_created", "participants": []}
            status = self.status()
            result: dict[str, object] = {
                "run_id": status["run_id"],
                "status": status["status"],
                "participants": [],
            }
            if status["status"] != RunStatus.COMPLETED.value:
                return result

            with gateway._store.snapshot():
                rows = gateway._store._connection.execute(
                    "SELECT participant_id FROM participants WHERE run_id = ? "
                    "ORDER BY participant_id",
                    (gateway._run_id,),
                ).fetchall()
            participants: list[dict[str, object]] = []
            for row in rows:
                participant_id = str(row[0])
                try:
                    evaluation = gateway.evaluate(participant_id)
                    raw_metrics = cast(dict[str, object], evaluation["metrics"])
                except ValueError:
                    raw_metrics = {}
                metrics: dict[str, int | float | None] = {}
                for name, value in raw_metrics.items():
                    if type(value) is int:
                        metrics[name] = value
                    elif type(value) is float and math.isfinite(value):
                        metrics[name] = value
                participants.append({"participant_id": participant_id, "metrics": metrics})
            result["participants"] = participants
            return result

    def advance(self, until_tick: int, max_events: int) -> dict[str, object]:
        """Advance the deterministic clock and return the public status fields."""
        if (
            type(until_tick) is not int or not 0 <= until_tick <= 2**63 - 1
            or type(max_events) is not int or not 1 <= max_events <= 10_000
        ):
            raise ValueError("invalid local advance request")
        with self._lock:
            gateway = self._gateway
            if gateway is None:
                raise LocalRunConflict("a run must be created before advancing time")
            try:
                gateway.advance(until_tick, max_events)
            except ControlConflict as exc:
                raise LocalRunConflict("local advance conflicts with run state") from exc
            return self.status()

    def _open_gateway(self) -> None:
        if self._gateway is not None:
            return
        if self._output.is_symlink() or not self._output.is_file():
            raise StorageError("local V10 database is unavailable")
        context = open_v10_gateway(self._output)
        try:
            gateway = context.__enter__()
            metadata = self._read_request_metadata(gateway)
        except BaseException as exc:
            context.__exit__(type(exc), exc, exc.__traceback__)
            raise
        self._gateway_context = context
        self._gateway = gateway
        self._request_metadata = metadata

    @staticmethod
    def _read_request_metadata(gateway: V10Gateway) -> tuple[str, bytes, bytes] | None:
        db = gateway._store._connection
        with gateway._store.snapshot():
            found = db.execute(
                "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = ?",
                (_LOCAL_CONTROL_REQUEST_TABLE,),
            ).fetchone()
            if found is None:
                return None
            rows = db.execute(
                "SELECT schema_version, run_id, idempotency_key_digest, request_digest "
                f"FROM {_LOCAL_CONTROL_REQUEST_TABLE} ORDER BY schema_version"
            ).fetchall()
        if (
            len(rows) != 1 or rows[0][0] != 1
            or type(rows[0][1]) is not str or rows[0][1] != gateway._run_id
            or type(rows[0][2]) is not bytes or len(rows[0][2]) != 32
            or type(rows[0][3]) is not bytes or len(rows[0][3]) != 32
        ):
            raise StorageError("local control request metadata is invalid")
        return rows[0][1], rows[0][2], rows[0][3]

    def _require_same_request(
        self,
        manifest: InitManifest,
        key_digest: bytes,
        request_digest: bytes,
        participant_tokens: Mapping[str, str],
    ) -> None:
        gateway = self._gateway
        if gateway is None:
            raise StorageError("local V10 gateway is unavailable")
        self._verify_existing_create_request(
            gateway._store._connection,
            self._request_metadata,
            manifest,
            key_digest,
            request_digest,
            participant_tokens,
            snapshot=gateway._store.snapshot(),
        )

    @staticmethod
    def _verify_existing_create_request(
        db: sqlite3.Connection,
        metadata: tuple[object, ...] | None,
        manifest: InitManifest,
        key_digest: bytes,
        request_digest: bytes,
        participant_tokens: Mapping[str, str],
        *,
        snapshot: AbstractContextManager[None] | None = None,
    ) -> None:
        if (
            metadata is None
            or len(metadata) != 3
            or type(metadata[0]) is not str
            or type(metadata[1]) is not bytes
            or type(metadata[2]) is not bytes
            or len(metadata[1]) != 32
            or len(metadata[2]) != 32
            or metadata[0] != manifest.run_id
            or not hmac.compare_digest(metadata[1], key_digest)
            or not hmac.compare_digest(metadata[2], request_digest)
        ):
            raise LocalRunConflict("local create conflicts with the existing request")

        if snapshot is None:
            snapshot = nullcontext()
        with snapshot:
            rows = db.execute(
                "SELECT participant_id, token_hash FROM participants WHERE run_id = ?",
                (manifest.run_id,),
            ).fetchall()
            stored = {str(row[0]): bytes(row[1]) for row in rows}
            if set(stored) != set(participant_tokens):
                raise LocalRunConflict(
                    "local create participant set differs from the existing run"
                )
            for participant_id, token in participant_tokens.items():
                if not hmac.compare_digest(
                    stored[participant_id],
                    hashlib.sha256(token.encode("ascii")).digest(),
                ):
                    raise LocalRunConflict(
                        "local create credentials differ from the existing run"
                    )
            LocalRunBackend._verify_manifest_records(db, manifest)

    @staticmethod
    def _verify_manifest_records(
        db: sqlite3.Connection,
        manifest: InitManifest,
        *,
        snapshot: AbstractContextManager[None] | None = None,
    ) -> None:
        expected_config: dict[str, object] = {
            "run_id": manifest.run_id,
            "seed": manifest.seed,
            "duration_ticks": manifest.duration_ticks,
            "fee_bps": manifest.fee_bps,
            "instruments": [
                {
                    "instrument_id": item.instrument_id,
                    "name": item.name,
                    "lot_size": item.lot_size,
                    "min_price_ticks": item.min_price_ticks,
                    "max_price_ticks": item.max_price_ticks,
                    "initial_price_ticks": item.initial_price_ticks,
                }
                for item in manifest.instruments
            ],
        }
        if manifest.equity_sample_interval_ticks is not None:
            from marketworld.runs.experiment import EQUITY_SAMPLING_POLICY

            expected_config["equity_sample_interval_ticks"] = (
                manifest.equity_sample_interval_ticks
            )
            expected_config["equity_sampling_policy"] = EQUITY_SAMPLING_POLICY
        if snapshot is None:
            snapshot = nullcontext()
        with snapshot:
            config_row = db.execute(
                "SELECT config_json FROM runs WHERE run_id = ?", (manifest.run_id,),
            ).fetchone()
            participants = db.execute(
                "SELECT participant_id, scopes_json, initial_cash_minor, "
                "initial_positions_json FROM participants WHERE run_id = ? "
                "ORDER BY participant_id",
                (manifest.run_id,),
            ).fetchall()
            scheduled = db.execute(
                "SELECT payload_json FROM timeline WHERE run_id = ? "
                "AND event_type = 'scenario_event_scheduled' ORDER BY sequence",
                (manifest.run_id,),
            ).fetchall()
        if config_row is None:
            raise LocalRunConflict("local create run configuration is missing")
        try:
            stored_config = json.loads(config_row[0])
            stored_participants = [
                (
                    str(row[0]),
                    json.loads(row[1]),
                    int(row[2]),
                    json.loads(row[3]),
                )
                for row in participants
            ]
            stored_events = [json.loads(row[0]) for row in scheduled]
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise StorageError("local run initialization evidence is malformed") from exc
        expected_participants = [
            (
                item.participant_id,
                list(item.scopes),
                item.cash_minor,
                item.positions,
            )
            for item in sorted(manifest.participants, key=lambda value: value.participant_id)
        ]
        expected_events = [item.model_dump(mode="json") for item in manifest.events]
        if (
            stored_config != expected_config
            or stored_participants != expected_participants
            or stored_events != expected_events
        ):
            raise LocalRunConflict("local create does not match the verified run evidence")

    def _verify_external_published_request(
        self,
        manifest: InitManifest,
        key_digest: bytes,
        request_digest: bytes,
        participant_tokens: Mapping[str, str],
    ) -> None:
        """Verify a concurrently published DB without acquiring its writer lock."""
        if self._output.is_symlink() or not self._output.is_file():
            raise StorageError("concurrent V10 database path is unavailable")
        uri = f"{self._output.as_uri()}?mode=ro"
        try:
            with sqlite3.connect(uri, uri=True, timeout=5.0) as db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA query_only=ON")
                db.execute("BEGIN")
                report = _recover_hybrid(self._output, snapshot=db)
                runs = report.get("runs")
                if report.get("verified") is not True or not isinstance(runs, dict):
                    raise StorageError("concurrent V10 publication did not recover cleanly")
                run = runs.get(manifest.run_id)
                if len(runs) != 1 or not isinstance(run, dict):
                    raise LocalRunConflict("published V10 run does not match the local create")
                marker = db.execute(
                    "SELECT schema_version, run_id, idempotency_key_digest, request_digest "
                    f"FROM {_LOCAL_CONTROL_REQUEST_TABLE} ORDER BY schema_version"
                ).fetchall()
                if len(marker) != 1 or marker[0][0] != 1:
                    raise LocalRunConflict(
                        "published database lacks local control request metadata"
                    )
                self._verify_existing_create_request(
                    db,
                    (marker[0][1], marker[0][2], marker[0][3]),
                    manifest,
                    key_digest,
                    request_digest,
                    participant_tokens,
                )
                config_row = db.execute(
                    "SELECT config_json FROM runs WHERE run_id = ?", (manifest.run_id,),
                ).fetchone()
                if config_row is None:
                    raise LocalRunConflict("published run configuration is missing")
                duration_ticks = int(json.loads(config_row[0])["duration_ticks"])
                self._external_status = {
                    "run_id": manifest.run_id,
                    "status": run.get("status"),
                    "current_tick": run.get("current_tick"),
                    "duration_ticks": duration_ticks,
                    "market_revision": run.get("market_revision"),
                }
                db.rollback()
        except sqlite3.Error as exc:
            raise StorageError("cannot verify concurrently published V10 database") from exc

    def _external_create_response(
        self,
        manifest: InitManifest,
        key_digest: bytes,
        request_digest: bytes,
        participant_tokens: Mapping[str, str],
    ) -> dict[str, object]:
        self._verify_external_published_request(
            manifest, key_digest, request_digest, participant_tokens,
        )
        external_status = self._external_status
        if external_status is None:
            raise StorageError("verified external V10 status is unavailable")
        return {
            "run_id": manifest.run_id,
            "status": cast(str, external_status["status"]),
            "participant_tokens": dict(participant_tokens),
        }

    @staticmethod
    def _request_digests(
        manifest: InitManifest,
        participant_tokens: Mapping[str, str],
        idempotency_key: str,
    ) -> tuple[bytes, bytes]:
        if not isinstance(manifest, InitManifest):
            raise ValueError("manifest must be a validated InitManifest")
        if (
            not isinstance(idempotency_key, str)
            or _IDEMPOTENCY_PATTERN.fullmatch(idempotency_key) is None
            or idempotency_key != manifest.run_id
        ):
            raise ValueError("idempotency key must match the run ID")
        expected_ids = {item.participant_id for item in manifest.participants}
        if set(participant_tokens) != expected_ids:
            raise ValueError("participant token IDs must match the manifest")
        token_hashes: dict[str, str] = {}
        raw_tokens: set[str] = set()
        for participant_id, token in participant_tokens.items():
            if not is_base64url_token(token):
                raise ValueError("participant token must be a base64url random token")
            if token in raw_tokens:
                raise ValueError("participant tokens must be unique")
            raw_tokens.add(token)
            token_hashes[participant_id] = hashlib.sha256(token.encode("ascii")).hexdigest()

        canonical_request = json.dumps(
            {
                "manifest": manifest.model_dump(mode="json"),
                "participant_token_sha256": token_hashes,
            },
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        key_digest = hashlib.sha256(
            b"marketworld-local-idempotency-key-v1\0" + idempotency_key.encode("ascii")
        ).digest()
        request_digest = hashlib.sha256(
            b"marketworld-local-create-v1\0" + canonical_request
        ).digest()
        return key_digest, request_digest

    def _create_response(self, participant_tokens: Mapping[str, str]) -> dict[str, object]:
        gateway = self._gateway
        if gateway is None:
            raise StorageError("local V10 gateway is unavailable")
        status = gateway.status()
        return {
            "run_id": status["run_id"],
            "status": status["status"],
            # The only source of plaintext tokens is the current request body.
            "participant_tokens": dict(participant_tokens),
        }

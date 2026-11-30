"""Versioned, serializable scenario events and deterministic handler dispatch."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from marketworld.runs.experiment import ExperimentRun


class ScenarioEventError(ValueError):
    """Base class for invalid or unsupported scenario events."""


class UnknownScenarioEventError(ScenarioEventError):
    """No registered handler exists for an event type and schema version."""


@dataclass(frozen=True, slots=True, init=False)
class ScenarioEvent:
    """Immutable event envelope whose payload is stored as canonical JSON."""

    event_id: str
    event_type: str
    schema_version: int
    tick: int
    _payload_json: str

    def __init__(
        self,
        event_id: str,
        event_type: str,
        schema_version: int,
        tick: int,
        payload: Mapping[str, object],
    ) -> None:
        if not isinstance(event_id, str) or not event_id or event_id.strip() != event_id:
            raise ScenarioEventError("event_id must be non-empty without surrounding whitespace")
        if (
            not isinstance(event_type, str)
            or not event_type
            or event_type.strip() != event_type
        ):
            raise ScenarioEventError("event_type must be non-empty without surrounding whitespace")
        if isinstance(schema_version, bool) or not isinstance(schema_version, int):
            raise ScenarioEventError("schema_version must be a positive integer")
        if schema_version <= 0:
            raise ScenarioEventError("schema_version must be a positive integer")
        if isinstance(tick, bool) or not isinstance(tick, int) or tick < 0:
            raise ScenarioEventError("tick must be a non-negative integer")
        if not isinstance(payload, Mapping):
            raise ScenarioEventError("event payload must be a JSON object")
        try:
            payload_json = json.dumps(
                dict(payload),
                sort_keys=True,
                separators=(",", ":"),
                ensure_ascii=False,
                allow_nan=False,
            )
        except (TypeError, ValueError) as exc:
            raise ScenarioEventError("event payload must contain finite JSON values") from exc
        if not isinstance(json.loads(payload_json), dict):
            raise ScenarioEventError("event payload must be a JSON object")

        object.__setattr__(self, "event_id", event_id)
        object.__setattr__(self, "event_type", event_type)
        object.__setattr__(self, "schema_version", schema_version)
        object.__setattr__(self, "tick", tick)
        object.__setattr__(self, "_payload_json", payload_json)

    @property
    def payload(self) -> Mapping[str, object]:
        """Return a fresh payload mapping so callers cannot mutate the envelope."""
        return cast(Mapping[str, object], json.loads(self._payload_json))

    def to_record(self) -> dict[str, object]:
        return {
            "event_id": self.event_id,
            "event_type": self.event_type,
            "schema_version": self.schema_version,
            "tick": self.tick,
            "payload": json.loads(self._payload_json),
        }

    @classmethod
    def from_record(cls, record: Mapping[str, object]) -> ScenarioEvent:
        required = {"event_id", "event_type", "schema_version", "tick", "payload"}
        if set(record) != required:
            raise ScenarioEventError("stored scenario event has an invalid envelope")
        event_id = record["event_id"]
        event_type = record["event_type"]
        schema_version = record["schema_version"]
        tick = record["tick"]
        payload = record["payload"]
        if not isinstance(event_id, str) or not isinstance(event_type, str):
            raise ScenarioEventError("stored scenario event identifiers must be strings")
        if isinstance(schema_version, bool) or not isinstance(schema_version, int):
            raise ScenarioEventError("stored scenario event schema version must be an integer")
        if isinstance(tick, bool) or not isinstance(tick, int):
            raise ScenarioEventError("stored scenario event tick must be an integer")
        if not isinstance(payload, Mapping):
            raise ScenarioEventError("stored scenario event payload is not an object")
        return cls(event_id, event_type, schema_version, tick, payload)


ScenarioValidator = Callable[["ExperimentRun", Mapping[str, object]], None]
ScenarioHandler = Callable[["ExperimentRun", Mapping[str, object]], None]


@dataclass(frozen=True, slots=True)
class _HandlerDefinition:
    schema_version: int
    validator: ScenarioValidator
    handler: ScenarioHandler


class ScenarioEventRegistry:
    """Explicit registry of versioned, deterministic event validators and handlers."""

    def __init__(self) -> None:
        self._handlers: dict[tuple[str, int], _HandlerDefinition] = {}

    def register(
        self,
        event_type: str,
        schema_version: int,
        validator: ScenarioValidator,
        handler: ScenarioHandler,
    ) -> None:
        if not event_type or event_type.strip() != event_type:
            raise ScenarioEventError("event_type must be non-empty without surrounding whitespace")
        if isinstance(schema_version, bool) or not isinstance(schema_version, int):
            raise ScenarioEventError("schema_version must be a positive integer")
        if schema_version <= 0:
            raise ScenarioEventError("schema_version must be a positive integer")
        key = (event_type, schema_version)
        if key in self._handlers:
            raise ScenarioEventError(
                f"scenario handler already registered: {event_type} v{schema_version}"
            )
        self._handlers[key] = _HandlerDefinition(schema_version, validator, handler)

    def validate(self, run: ExperimentRun, event: ScenarioEvent) -> None:
        definition = self._definition_for(event)
        definition.validator(run, event.payload)

    def dispatch(self, run: ExperimentRun, event: ScenarioEvent) -> None:
        definition = self._definition_for(event)
        payload = event.payload
        definition.validator(run, payload)
        definition.handler(run, payload)

    def _definition_for(self, event: ScenarioEvent) -> _HandlerDefinition:
        definition = self._handlers.get((event.event_type, event.schema_version))
        if definition is None:
            raise UnknownScenarioEventError(
                f"scenario event is not registered: "
                f"{event.event_type} v{event.schema_version}"
            )
        return definition

    @property
    def registered_events(self) -> tuple[tuple[str, int], ...]:
        return tuple(sorted(self._handlers))


def _validate_market_trading_halt(
    run: ExperimentRun, payload: Mapping[str, object]
) -> None:
    allowed = {"instrument_id", "halted", "reason"}
    required = {"instrument_id", "halted"}
    if not required.issubset(payload) or not set(payload).issubset(allowed):
        raise ScenarioEventError(
            "market.trading_halt payload requires instrument_id and halted; "
            "only reason is optional"
        )
    instrument_id = payload["instrument_id"]
    halted = payload["halted"]
    reason = payload.get("reason")
    if not isinstance(instrument_id, str) or not instrument_id:
        raise ScenarioEventError("instrument_id must be a non-empty string")
    if not isinstance(halted, bool):
        raise ScenarioEventError("halted must be a boolean")
    if reason is not None and not isinstance(reason, str):
        raise ScenarioEventError("reason must be a string when provided")
    if halted and (reason is None or not reason.strip()):
        raise ScenarioEventError("reason is required when halting trading")
    if not halted and reason not in (None, ""):
        raise ScenarioEventError("reason must be omitted when resuming trading")
    if instrument_id not in run.instrument_ids:
        raise ScenarioEventError(f"unknown instrument in scenario event: {instrument_id}")


def _apply_market_trading_halt(
    run: ExperimentRun, payload: Mapping[str, object]
) -> None:
    instrument_id = str(payload["instrument_id"])
    halted = bool(payload["halted"])
    reason_value = payload.get("reason")
    reason = None if not halted or reason_value is None else str(reason_value)
    run.set_trading_halt(instrument_id, halted, reason)


def default_scenario_event_registry() -> ScenarioEventRegistry:
    """Build the standard event registry used by new and recovered runs."""
    registry = ScenarioEventRegistry()
    registry.register(
        "market.trading_halt",
        1,
        _validate_market_trading_halt,
        _apply_market_trading_halt,
    )
    return registry

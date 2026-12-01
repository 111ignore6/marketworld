"""Strict versioned reference-market scenario manifest."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from marketworld.market.instruments import InstrumentSpec
from marketworld.runs.experiment import MAX_EQUITY_SAMPLES, ExperimentConfig
from marketworld.scenarios.events import ScenarioEvent

Identifier = Annotated[str, Field(min_length=1, max_length=128)]
Positive = Annotated[int, Field(gt=0, le=1_000_000)]
MAX_REFERENCE_ACTIONS = 1_000_000
MAX_MANIFEST_BYTES = 1_048_576


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class ScenarioInstrument(StrictModel):
    instrument_id: Identifier
    name: Annotated[str, Field(min_length=1, max_length=256)]
    initial_price_ticks: Positive
    min_price_ticks: Positive = 1
    max_price_ticks: Positive = 1_000_000
    lot_size: Positive = 1

    def spec(self) -> InstrumentSpec:
        return InstrumentSpec(**self.model_dump())


class HaltEvent(StrictModel):
    event_id: Identifier
    instrument_id: Identifier
    tick: Annotated[int, Field(ge=0, le=1_000_000)]
    halted: bool
    reason: Annotated[str, Field(max_length=512)] | None = None

    def event(self) -> ScenarioEvent:
        payload: dict[str, object] = {
            "instrument_id": self.instrument_id, "halted": self.halted,
        }
        if self.reason is not None:
            payload["reason"] = self.reason
        return ScenarioEvent(self.event_id, "market.trading_halt", 1, self.tick, payload)


class ReferencePolicy(StrictModel):
    version: Literal["quoted-noise-v1"]
    interval_ticks: Positive
    half_spread_ticks: Positive
    max_mid_move_ticks: Annotated[int, Field(ge=0, le=1000)] = 1


class ScenarioManifest(StrictModel):
    schema_version: Literal[1]
    scenario_id: Identifier
    seed: Annotated[int, Field(ge=0, lt=2**256)]
    duration_ticks: Positive
    equity_sample_interval_ticks: Positive
    fee_bps: Annotated[int, Field(ge=0, le=10_000)] = 0
    instruments: Annotated[tuple[ScenarioInstrument, ...], Field(min_length=1, max_length=32)]
    events: Annotated[tuple[HaltEvent, ...], Field(max_length=10_000)] = ()
    reference_policy: ReferencePolicy

    def experiment(self, run_id: str) -> ExperimentConfig:
        return ExperimentConfig(
            run_id=run_id, seed=self.seed,
            instruments=tuple(item.spec() for item in self.instruments),
            duration_ticks=self.duration_ticks, fee_bps=self.fee_bps,
            equity_sample_interval_ticks=self.equity_sample_interval_ticks,
        )

    @property
    def rounds(self) -> int:
        return (self.duration_ticks - 1) // self.reference_policy.interval_ticks

    @model_validator(mode="after")
    def validate_contract(self) -> ScenarioManifest:
        if type(self.schema_version) is not int:
            raise ValueError("manifest version must be an integer")
        self.experiment("manifest-validation")
        if 2 * (self.duration_ticks // self.equity_sample_interval_ticks + 1) > MAX_EQUITY_SAMPLES:
            raise ValueError("reference equity sample budget exceeded")
        instrument_ids = {item.instrument_id for item in self.instruments}
        if len(instrument_ids) != len(self.instruments):
            raise ValueError("duplicate instrument ID")
        if self.rounds < 1 or self.rounds * len(self.instruments) * 4 > MAX_REFERENCE_ACTIONS:
            raise ValueError("reference action budget exceeded or no decision rounds")
        spread = self.reference_policy.half_spread_ticks
        for item in self.instruments:
            if item.max_price_ticks - item.min_price_ticks < 2 * spread:
                raise ValueError("price band too narrow for reference quotes")
        event_ids: set[str] = set()
        for event in self.events:
            event.event()
            if event.event_id in event_ids:
                raise ValueError("duplicate scenario event ID")
            event_ids.add(event.event_id)
            if event.instrument_id not in instrument_ids or event.tick > self.duration_ticks:
                raise ValueError("event outside declared market or duration")
            if event.halted and (event.reason is None or not event.reason.strip()):
                raise ValueError("halt requires a nonempty reason")
            if not event.halted and event.reason not in (None, ""):
                raise ValueError("resume event cannot carry a halt reason")
        # Cap initial funding below SQLite signed integer range, including fees.
        cash = sum(
            item.max_price_ticks * item.lot_size * self.rounds * 3
            for item in self.instruments
        )
        if cash >= 2**62:
            raise ValueError("reference cash budget exceeds durable integer range")
        return self

"""Operator-only information schedule for decision-window protocol v2."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, model_validator

from marketworld.scenarios.manifest import (
    MAX_MANIFEST_BYTES,
    Identifier,
    ScenarioManifest,
    StrictModel,
)

MAX_NEWS_PER_WINDOW = 16


class InformationEvent(StrictModel):
    event_id: Identifier
    instrument_id: Identifier
    release_tick: Annotated[int, Field(ge=0, le=1_000_000)]
    effect_tick: Annotated[int, Field(ge=0, le=1_000_000)]
    midpoint_shift_ticks: Annotated[int, Field(ge=-1_000_000, le=1_000_000)]
    audience: Literal["public", "entrant"]
    headline: Annotated[str, Field(min_length=1, max_length=160)]
    text: Annotated[str, Field(min_length=1, max_length=1024)]

    def message(self) -> dict[str, object]:
        """Do not expose the operator-only effect schedule or numeric shock."""
        return {
            "event_id": self.event_id,
            "instrument_id": self.instrument_id,
            "release_tick": self.release_tick,
            "audience": self.audience,
            "headline": self.headline,
            "text": self.text,
        }


class InformationPlan(StrictModel):
    schema_version: Literal[1]
    events: Annotated[tuple[InformationEvent, ...], Field(max_length=1024)] = ()

    @model_validator(mode="after")
    def unique_events(self) -> InformationPlan:
        if type(self.schema_version) is not int:
            raise ValueError("information version must be an integer")
        if len({event.event_id for event in self.events}) != len(self.events):
            raise ValueError("duplicate information event ID")
        return self

    def validate_for(self, manifest: ScenarioManifest) -> None:
        interval = manifest.reference_policy.interval_ticks
        last_tick = interval * manifest.rounds
        instruments = {item.instrument_id for item in manifest.instruments}
        windows: dict[int, int] = {}
        for event in self.events:
            if (
                event.instrument_id not in instruments
                or max(event.release_tick, event.effect_tick) > last_tick
            ):
                raise ValueError("information event outside decision horizon or instruments")
            window = max(1, (event.release_tick + interval - 1) // interval)
            windows[window] = windows.get(window, 0) + 1
            if windows[window] > MAX_NEWS_PER_WINDOW:
                raise ValueError("too many information messages in one decision window")
        if len(self.canonical().encode("utf-8")) > MAX_MANIFEST_BYTES:
            raise ValueError("information plan exceeds canonical input budget")

    def canonical(self) -> str:
        return json.dumps(
            self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        )


def load_information(path: Path) -> InformationPlan:
    with path.open("rb") as source:
        data = source.read(MAX_MANIFEST_BYTES + 1)
    if len(data) > MAX_MANIFEST_BYTES:
        raise ValueError("information plan exceeds input budget")
    return InformationPlan.model_validate_json(data)


class InformationSchedule:
    """One forward-only controller per independent run, O(events + rounds)."""

    def __init__(self, plan: InformationPlan) -> None:
        self._releases = iter(sorted(plan.events, key=lambda e: (e.release_tick, e.event_id)))
        self._effects = iter(sorted(plan.events, key=lambda e: (e.effect_tick, e.event_id)))
        self._release = next(self._releases, None)
        self._effect = next(self._effects, None)
        self._last_tick = -1

    def advance(self, tick: int) -> tuple[list[dict[str, object]], dict[str, int]]:
        if tick <= self._last_tick:
            raise ValueError("information schedule must advance strictly")
        self._last_tick = tick
        messages = []
        shifts: dict[str, int] = {}
        while self._release is not None and self._release.release_tick <= tick:
            messages.append(self._release.message())
            self._release = next(self._releases, None)
        while self._effect is not None and self._effect.effect_tick <= tick:
            event = self._effect
            shifts[event.instrument_id] = (
                shifts.get(event.instrument_id, 0) + event.midpoint_shift_ticks
            )
            self._effect = next(self._effects, None)
        return messages, shifts

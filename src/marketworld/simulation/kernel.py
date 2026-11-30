"""Stable discrete-event simulation kernel."""

from collections.abc import Callable
from dataclasses import dataclass, field
from heapq import heappop, heappush
from itertools import count

EventHandler = Callable[["SimulationKernel"], None]


@dataclass(order=True, frozen=True, slots=True)
class ScheduledEvent:
    tick: int
    sequence: int
    name: str = field(compare=False)
    handler: EventHandler = field(compare=False)


class SimulationKernel:
    """Events execute by logical tick, then insertion sequence."""

    def __init__(self) -> None:
        self._queue: list[ScheduledEvent] = []
        self._sequence = count()
        self.now = 0
        self.events_executed = 0

    def schedule(self, tick: int, name: str, handler: EventHandler) -> int:
        if tick < self.now:
            raise ValueError("cannot schedule an event in the past")
        sequence = next(self._sequence)
        heappush(self._queue, ScheduledEvent(tick, sequence, name, handler))
        return sequence

    def step(self) -> ScheduledEvent | None:
        if not self._queue:
            return None
        event = heappop(self._queue)
        self.now = event.tick
        event.handler(self)
        self.events_executed += 1
        return event

    def run(self, until: int | None = None, max_events: int | None = None) -> int:
        if until is not None and until < self.now:
            raise ValueError("until cannot be earlier than current time")
        if max_events is not None and max_events < 0:
            raise ValueError("max_events must be non-negative")
        executed = 0
        while self._queue and (max_events is None or executed < max_events):
            if until is not None and self._queue[0].tick > until:
                break
            self.step()
            executed += 1

        # Do not advance past an event left pending because max_events was reached.
        if until is not None and (not self._queue or self._queue[0].tick > until):
            self.now = max(self.now, until)
        return executed

    @property
    def pending_events(self) -> int:
        return len(self._queue)

    @property
    def next_event_tick(self) -> int | None:
        return None if not self._queue else self._queue[0].tick

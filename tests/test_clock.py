import pytest

from marketworld.simulation.clock import SimulationClock


def test_clock_is_monotonic() -> None:
    clock = SimulationClock()
    clock.advance(4)
    clock.advance_to(9)
    assert clock.tick == 9
    with pytest.raises(ValueError):
        clock.advance_to(8)


def test_clock_rejects_negative_delta() -> None:
    with pytest.raises(ValueError):
        SimulationClock().advance(-1)

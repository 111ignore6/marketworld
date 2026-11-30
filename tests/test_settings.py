import pytest

from marketworld.settings import (
    DEFAULT_CHECKPOINT_INTERVAL_EVENTS,
    checkpoint_interval_events_from_environment,
)


def test_checkpoint_interval_defaults_to_one_thousand_events(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS", raising=False)
    assert checkpoint_interval_events_from_environment() == (
        DEFAULT_CHECKPOINT_INTERVAL_EVENTS
    )


@pytest.mark.parametrize("value", ["0", "off", "disabled", "none"])
def test_checkpoint_interval_can_be_disabled(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS", value)
    assert checkpoint_interval_events_from_environment() is None


@pytest.mark.parametrize(("value", "expected"), [("1", 1), ("2500", 2500), (" 42 ", 42)])
def test_checkpoint_interval_accepts_positive_integer(
    monkeypatch: pytest.MonkeyPatch, value: str, expected: int
) -> None:
    monkeypatch.setenv("MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS", value)
    assert checkpoint_interval_events_from_environment() == expected


@pytest.mark.parametrize("value", ["", "-1", "many"])
def test_checkpoint_interval_rejects_invalid_values(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS", value)
    with pytest.raises(ValueError, match="MARKETWORLD_CHECKPOINT_INTERVAL_EVENTS"):
        checkpoint_interval_events_from_environment()

"""Opt-in scientific research schedule; not a scored-benchmark release.

Ranges specified independent of observed economic/trading outcomes. Named
streams separate timeline, sector, severity, and public interpretation.
Six-session release coordinate scales identically to the 24-window model.
"""

from hashlib import sha256
from random import Random

from marketworld.scenarios.economic_world import INDUSTRIES, Shock, WorldConfig
from marketworld.scenarios.randomness import SeededRandomStreams

SCHEDULE_VERSION = "stochastic-shock-v1-research"
RANGES: dict[str, dict[str, tuple[int, int]]] = {
    "supply_crisis": {
        "onset": (3, 12),
        "duration": (4, 12),
        "capacity_bps": (2500, 6500),
        "release_lag": (1, 4),
        "signal_bps": (-2500, -800),
    },
    "speculation": {"onset": (2, 14), "signal_bps": (800, 3200)},
    "information_noise": {"onset": (2, 12), "correction_lag": (2, 6), "signal_bps": (-2600, -700)},
    "transition": {
        "onset": (3, 10),
        "duration": (10, 18),
        "release_lag": (1, 4),
        "decline_bps": (6000, 9000),
        "increase_bps": (11000, 15000),
        "decline_signal_bps": (-2200, -500),
        "increase_signal_bps": (500, 2200),
    },
}


def stochastic_events(config: WorldConfig) -> tuple[Shock, ...]:
    scene = config.scenario
    if scene == "normal":
        return ()
    streams = SeededRandomStreams(config.seed)

    def rng(field: str) -> Random:
        return streams.stream(f"{SCHEDULE_VERSION}/{scene}/{field}")

    def draw(field: str) -> int:
        lo, hi = RANGES[scene][field]
        return rng(field).randint(lo, hi)

    def event_id(slot: int) -> str:
        # Stable opaque representation, not a semantic schedule label.
        material = streams.stream(f"{SCHEDULE_VERSION}/{scene}/event-id/{slot}").getrandbits(128)
        return sha256(material.to_bytes(16, "big")).hexdigest()[:24]

    def window(field: str = "release-window") -> int:
        return rng(field).randint(0, 5)

    onset = draw("onset")
    first = event_id(1)
    sector = rng("sector").choice(INDUSTRIES)
    events: tuple[Shock, ...]
    if scene == "supply_crisis":
        sector = rng("primary-sector").choice(("materials", "energy"))
        events = (
            Shock(
                first,
                onset,
                onset + draw("release_lag"),
                window(),
                sector,
                capacity_bps=draw("capacity_bps"),
                duration_days=draw("duration"),
                headline=f"{sector.capitalize()} producers disclose production disruption",
                signal_bps=draw("signal_bps"),
            ),
        )
    elif scene == "speculation":
        events = (
            Shock(
                first,
                onset,
                onset,
                window(),
                sector,
                headline=f"Unverified rumor of {sector} demand surge",
                unverified=True,
                signal_bps=draw("signal_bps"),
            ),
        )
    elif scene == "information_noise":
        correction = onset + draw("correction_lag")
        events = (
            Shock(
                first,
                onset,
                onset,
                window(),
                sector,
                headline=f"Unverified report of {sector} disruption",
                unverified=True,
                signal_bps=draw("signal_bps"),
            ),
            Shock(
                event_id(2),
                correction,
                correction,
                window("correction-window"),
                sector,
                headline=f"{sector.capitalize()} disruption report not substantiated",
                corrects_event_id=first,
            ),
        )
    elif scene == "transition":
        rise = rng("rise-sector").choice(tuple(s for s in INDUSTRIES if s != sector))
        release, duration, at = onset + draw("release_lag"), draw("duration"), window()
        events = (
            Shock(
                first,
                onset,
                release,
                at,
                sector,
                demand_bps=draw("decline_bps"),
                duration_days=duration,
                headline=f"{sector.capitalize()} sector reports structural demand decline",
                signal_bps=draw("decline_signal_bps"),
            ),
            Shock(
                event_id(2),
                onset,
                release,
                at,
                rise,
                demand_bps=draw("increase_bps"),
                duration_days=duration,
                headline=f"{rise.capitalize()} sector reports stronger demand",
                signal_bps=draw("increase_signal_bps"),
            ),
        )
    else:
        raise ValueError("unsupported stochastic scenario")
    for event in events:
        assert 0 <= event.effective_day <= event.release_day < config.trading_days
        assert event.effective_day + event.duration_days <= config.trading_days
        assert 0 <= event.release_window < 6
    return events

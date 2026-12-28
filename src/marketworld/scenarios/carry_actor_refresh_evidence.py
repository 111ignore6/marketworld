"""Independent durable actor submission sequence for bound carry history/formal evidence.

Checks actual emitted actor/slot sequence is a subsequence of the frozen
canonical per-phase schedule; does not claim every potential actor emitted.
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from hashlib import sha256
from typing import Any, Protocol

from marketworld.scenarios.randomness import SeededRandomStreams
from marketworld.storage.sqlite import SQLiteStore


class RosterActor(Protocol):
    @property
    def participant_id(self) -> str: ...
    @property
    def role(self) -> str: ...


def verify_carry_actor_refresh_order(
    store: SQLiteStore, run_id: str, roster: Sequence[RosterActor], seed: int, total_ticks: int,
    *, prefix_only: bool,
) -> dict[str, Any]:
    """Verify exact emitted subsequence, with explicit historical prefix mode.

    Chain and bound-config verification are supplied by the bound replay caller.
    """
    by_id = {a.participant_id: a.role for a in roster}
    if (len(by_id) != len(roster) or type(total_ticks) is not int or total_ticks < 1
            or type(prefix_only) is not bool):
        raise ValueError("invalid actor schedule identity")
    expected_hash = sha256()
    actual_hash = sha256()
    counts = 0
    current_tick = 0
    ranks: dict[str, int] = {}
    last = (-1, -1)

    def line(value: object) -> bytes:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"

    def schedule(tick: int) -> dict[str, int]:
        combined: list[str] = []
        for maker, phase in ((True, "maker"), (False, "taker")):
            ids = sorted(actor for actor, role in by_id.items() if (role == "maker") == maker)
            rng = SeededRandomStreams(seed).stream(
                f"background-refresh:seeded-phase-permutation-v1:{phase}:{tick}"
            )
            rng.shuffle(ids)
            combined.extend(ids)
            expected_hash.update(line([tick, phase, ids]))
        return {actor: i for i, actor in enumerate(combined)}

    for row in store.iter_timeline(run_id, include_trades=False):
        who, tick = row.get("participant_id"), row.get("tick")
        # The independently audited bound historical prefix stops before the
        # first later logical tick. Full mode never silently truncates.
        if type(tick) is not int:
            raise ValueError("unexpected schedule tick")
        if prefix_only and tick > total_ticks:
            break
        if row.get("event_type") != "submit_order" or who not in by_id:
            continue
        payload = row.get("payload")
        if not isinstance(who, str) or type(tick) is not int or not 1 <= tick <= total_ticks:
            raise ValueError("unexpected background action coordinates")
        if tick < current_tick:
            raise ValueError("background submit chronology differs")
        while current_tick < tick:
            current_tick += 1
            ranks = schedule(current_tick)
            last = (-1, -1)
        if not isinstance(payload, dict):
            raise ValueError("background action lacks payload")
        oid = payload.get("order_id")
        stem = f"world:{who}:{tick}:"
        if not isinstance(oid, str) or not oid.startswith(stem) or row.get("action_id") != oid:
            raise ValueError("background order identity differs")
        slot = oid[len(stem):]
        if (by_id[who] == "maker" and slot not in ("bid", "ask")) or (
            by_id[who] != "maker" and slot != "act"
        ):
            raise ValueError("background order slot differs")
        accepted = row.get("accepted")
        if type(accepted) is not bool:
            raise ValueError("background receipt not boolean")
        slot_index = 1 if slot == "ask" else 0
        current = (ranks[who], slot_index)
        if current <= last:
            raise ValueError("actual durable actor submissions violate seeded schedule")
        last = current
        actual_hash.update(line([tick, who, slot, accepted]))
        counts += 1
    while current_tick < total_ticks:
        current_tick += 1
        schedule(current_tick)
    return {
        "version": "actual-carry-actor-schedule-subsequence-v1",
        "prefix_only": prefix_only,
        "expected_schedule_sha256": expected_hash.hexdigest(),
        "durable_submit_subsequence_sha256": actual_hash.hexdigest(),
        "logical_ticks": total_ticks,
        "durable_background_submissions": counts,
        "policy_action_generation_certified": False,
    }

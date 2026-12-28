"""Strict precommitted engineering exam stimuli; no runtime operator or score admission."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any, Literal

from marketworld.scenarios.economic_world import INDUSTRIES, PublicNews, WorldConfig, build_firms
from marketworld.scenarios.physical_selective_fact import PhysicalFactGrant
from marketworld.scenarios.physical_shock_contract import PhysicalShock
from marketworld.scenarios.research_edition_contract import ResearchEditionPlan

VERSION = "marketworld-exam-stimulus-research-v1"
MODE = "scripted-exam-demo"
PROFILE = "canonical-normal-v2"
BASE_COMMIT = "3d3d62372dedb30d8da13854183c10a8849643fb"
SEED_VISIBILITY = "public-known-engineering"
MAX_PLAN_BYTES = 65536
MAX_EVENTS = 64
MAX_PER_ROUND = 8


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def digest(value: Any) -> str:
    return sha256(canonical(value)).hexdigest()


def _hex64(value: Any) -> bool:
    return type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) is not None


@dataclass(frozen=True, slots=True)
class ExamPublicEvent:
    """One precommitted public rumor or correction, not discretionary runtime truth."""

    event_id: str
    kind: Literal["rumor", "correction"]
    audience: Literal["public"]
    industry: str
    release_round: int
    headline: str | None = None
    signal_bps: int | None = None
    corrects_event_id: str | None = None

    def __post_init__(self) -> None:
        if (
            type(self.event_id) is not str
            or re.fullmatch(r"director-[a-z0-9-]{1,40}", self.event_id) is None
            or type(self.kind) is not str or self.kind not in ("rumor", "correction")
            or type(self.audience) is not str or self.audience != "public"
            or type(self.industry) is not str or self.industry not in INDUSTRIES
            or type(self.release_round) is not int or not 1 <= self.release_round <= 180
        ):
            raise ValueError("invalid exam public event")
        if self.kind == "rumor":
            if (
                type(self.headline) is not str or not 1 <= len(self.headline) <= 256
                or not self.headline.isprintable()
                or type(self.signal_bps) is not int
                or not 0 < abs(self.signal_bps) <= 10000
                or self.corrects_event_id is not None
            ):
                raise ValueError("invalid unverified exam rumor")
        elif (
            type(self.corrects_event_id) is not str
            or self.headline is not None or self.signal_bps is not None
        ):
            raise ValueError("invalid exam correction fields")

    def record(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "event_id": self.event_id, "kind": self.kind, "audience": self.audience,
            "industry": self.industry, "release_round": self.release_round,
        }
        if self.kind == "rumor":
            body.update(headline=self.headline, signal_bps=self.signal_bps)
        else:
            body["corrects_event_id"] = self.corrects_event_id
        return body

    def news(self) -> PublicNews:
        if self.kind == "rumor":
            assert self.headline is not None and self.signal_bps is not None
            return PublicNews(self.event_id, self.headline, True, self.industry, self.signal_bps)
        target = self.corrects_event_id
        assert target is not None
        return PublicNews(
            self.event_id, f"Retract unverified claim {target}.", False, self.industry, 0, target,
        )


@dataclass(frozen=True, slots=True)
class ExamStimulusPlan:
    """Trusted operator-only manifest. Never serialize identity to a live entrant."""

    seed: int
    seed_nonce: str
    events: tuple[ExamPublicEvent, ...] = ()
    physical_command: PhysicalShock | None = None
    fact_grant: PhysicalFactGrant | None = None
    profile: Literal["canonical-normal-v2"] = "canonical-normal-v2"
    scenario: Literal["normal"] = "normal"
    seed_visibility: Literal["public-known-engineering"] = "public-known-engineering"
    engine_base_commit: str = BASE_COMMIT

    def __post_init__(self) -> None:
        if (
            type(self.seed) is not int or not 0 <= self.seed < 2**256
            or not _hex64(self.seed_nonce)
            or type(self.profile) is not str or self.profile != PROFILE
            or type(self.scenario) is not str or self.scenario != "normal"
            or type(self.seed_visibility) is not str or self.seed_visibility != SEED_VISIBILITY
            or type(self.engine_base_commit) is not str or self.engine_base_commit != BASE_COMMIT
            or type(self.events) is not tuple or len(self.events) > MAX_EVENTS
            or any(type(event) is not ExamPublicEvent for event in self.events)
        ):
            raise ValueError("unsupported exact exam edition, seed or immutable events")
        if self.events != tuple(sorted(self.events, key=lambda e: (e.release_round, e.event_id))):
            raise ValueError("events require canonical release-round/id order")
        seen: dict[str, ExamPublicEvent] = {}
        corrected: set[str] = set()
        per_round: dict[int, int] = {}
        for event in self.events:
            if event.event_id in seen:
                raise ValueError("duplicate event id")
            per_round[event.release_round] = per_round.get(event.release_round, 0) + 1
            if per_round[event.release_round] > MAX_PER_ROUND:
                raise ValueError("too many simultaneous event releases")
            if event.kind == "correction":
                target = event.corrects_event_id
                assert target is not None
                prior = seen.get(target)
                if (
                    prior is None or prior.kind != "rumor" or target in corrected
                    or prior.release_round >= event.release_round
                    or prior.industry != event.industry or prior.audience != event.audience
                ):
                    raise ValueError("correction target not prior released same-scope rumor")
                corrected.add(target)
            seen[event.event_id] = event
        if self.physical_command is not None:
            if type(self.physical_command) is not PhysicalShock:
                raise ValueError("exact typed physical command required")
            cfg = self.world_config()
            self.physical_command.validate(cfg, build_firms(cfg))
            if self.physical_command.accepted_after_day != 5:
                raise ValueError("scripted physical command requires verified D5 boundary")
        if self.fact_grant is not None:
            if type(self.fact_grant) is not PhysicalFactGrant or self.physical_command is None:
                raise ValueError("exact fact grant requires committed physical command")
            self.fact_grant.validate()
            p = self.physical_command
            g = self.fact_grant
            if not p.accepted_after_day < g.release_day < p.effective_day or (
                g.release_day, g.release_window
            ) >= (p.release_day, p.release_window):
                raise ValueError(
                    "fact grant must precede scheduled action and public release",
                )

    def world_config(self) -> WorldConfig:
        return WorldConfig(**ResearchEditionPlan(self.profile, self.seed, self.scenario).config())

    def edition_identity(self) -> dict[str, Any]:
        plan = ResearchEditionPlan(self.profile, self.seed, self.scenario)
        # Adopt the canonical V2 world/policy contract, not its direct-process runner.
        return {
            "base_source_commit": self.engine_base_commit,
            "canonical_world_profile": self.profile,
            "world_config": plan.config(),
            "options": plan.options(),
            "transport": "authenticated-external-http",
            "decision_timeout_seconds": 30,
            "mode": MODE,
            "timing": "fast-forward",
            "ranking_eligible": False,
        }

    @property
    def seed_commitment(self) -> str:
        return digest({"domain": VERSION, "seed": self.seed, "nonce": self.seed_nonce})

    def script(self) -> dict[str, Any]:
        return {
            "events": [e.record() for e in self.events],
            "physical_command": asdict(self.physical_command) if self.physical_command else None,
            "fact_grant": asdict(self.fact_grant) if self.fact_grant else None,
        }

    @property
    def script_sha256(self) -> str:
        return digest(self.script())

    @property
    def edition_sha256(self) -> str:
        return digest(self.edition_identity())

    def identity(self) -> dict[str, Any]:
        return {
            "version": VERSION, "mode": MODE, "profile": self.profile,
            "scenario": self.scenario, "engine_base_commit": self.engine_base_commit,
            "seed": self.seed, "seed_nonce": self.seed_nonce,
            "seed_visibility": self.seed_visibility, "seed_commitment": self.seed_commitment,
            "edition_sha256": self.edition_sha256, "script_sha256": self.script_sha256,
            "ranking_eligible": False,
            **self.script(),
        }

    def canonical_bytes(self) -> bytes:
        return canonical(self.identity()) + b"\n"

    @property
    def commitment(self) -> str:
        return sha256(self.canonical_bytes()).hexdigest()

    def public_commitment(self) -> dict[str, Any]:
        """Optional pre-exam identity metadata, not secret-plan or seed-reveal content."""
        return {
            "version": VERSION, "mode": MODE, "profile": self.profile,
            "plan_sha256": self.commitment, "seed_commitment": self.seed_commitment,
            "ranking_eligible": False,
        }

    def compiled_events(self) -> tuple[dict[str, Any], ...]:
        """Fresh records with same canonical news semantics as verified simulator director."""
        return tuple({**event.record(), "news": asdict(event.news())} for event in self.events)

    @classmethod
    def from_bytes(cls, raw: bytes, expected_sha256: str) -> ExamStimulusPlan:
        if (
            cls is not ExamStimulusPlan or type(raw) is not bytes or len(raw) > MAX_PLAN_BYTES
            or not _hex64(expected_sha256)
            or sha256(raw).hexdigest() != expected_sha256
        ):
            raise ValueError("exact precommitted exam manifest bytes differ")
        try:
            value = json.loads(raw)
            if type(value) is not dict or type(value["events"]) is not list:
                raise ValueError("exam manifest object/events required")
            p = cls(
                seed=value["seed"],
                seed_nonce=value["seed_nonce"],
                events=tuple(ExamPublicEvent(**event) for event in value["events"]),
                physical_command=(
                    PhysicalShock(**value["physical_command"])
                    if value["physical_command"] is not None else None
                ),
                fact_grant=(
                    PhysicalFactGrant(**value["fact_grant"])
                    if value["fact_grant"] is not None else None
                ),
                profile=value["profile"], scenario=value["scenario"],
                seed_visibility=value["seed_visibility"],
                engine_base_commit=value["engine_base_commit"],
            )
        except (KeyError, TypeError, RecursionError, UnicodeError) as exc:
            raise ValueError("invalid exact exam manifest schema") from exc
        if p.canonical_bytes() != raw:
            raise ValueError("exam manifest noncanonical or derived commitment differs")
        return p


def load_exam_plan(path: Path, expected_sha256: str) -> ExamStimulusPlan:
    with path.open("rb") as f:
        return ExamStimulusPlan.from_bytes(f.read(MAX_PLAN_BYTES + 1), expected_sha256)


def require_same_plan(expected_sha256: str, *plans: ExamStimulusPlan) -> None:
    """Trusted independent-launch coordinator compares exact manifests, never score admission."""
    if (
        not _hex64(expected_sha256) or not plans
        or any(type(plan) is not ExamStimulusPlan or plan.commitment != expected_sha256
               for plan in plans)
    ):
        raise ValueError("exam independent entrants do not share exact precommitted plan")

"""Explicit versioned V1/V2 24-window accelerated engineering plan and causal mapping."""

from __future__ import annotations

from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path
from typing import Any

from marketworld.scenarios.economic_world import (
    EconomicWorld,
    PublicNews,
    PublicWindow,
    WorldConfig,
    generate_world,
)
from marketworld.scenarios.exam_stimulus import load_exam_plan
from marketworld.scenarios.network_world import NetworkWorld, generate_network_world
from marketworld.scenarios.physical_research_world import (
    PhysicalResearchWorld,
    branch_physical_world,
)
from marketworld.scenarios.product_research import digest

PLAN_SHA = "2f6d211acd96bdb3643d51b59734061c552ac0a53025ad5d4d0f7f4137e918f5"
SEED = 314159265
V1 = "economic-world-v1"
V2 = "economic-network-accounting-v2"
LADDER_SHAPE = "maker-ladder-v1"
LADDER_SOURCE_SHA = "e1c12884b27299807e668ad33f649d1cda3d7de1000b3da960131658ee6235b7"
ROLE_SIZING = "role-notional-sizing-v1"
ROLE_SIZING_SOURCE_SHA = "439c79e4b82cacbdb5ae82f3a68fa3dd5a880fba073c916bcc54d3a3ec1d4782"
MOMENTUM_ANCHOR = "prior-traded-close-v1"
MOMENTUM_SOURCE_SHA = "e16d28f055bf2c4792fd8de82dccb378bdbf6fd48352c4bc1bd2601664438a46"
MOMENTUM_EVIDENCE_SHA = "12b87475cab3c31cea0222560adfff9728eb8f7285bb78c8386c92f447bd9ac5"


class Plan:
    def __init__(
        self,
        profile: str,
        path: Path,
        *,
        market_shape: str | None = None,
        role_sizing: str | None = None,
        momentum_anchor: str | None = None,
    ) -> None:
        if profile not in ("v1", "v2-scripted"):
            raise ValueError("invalid explicit profile")
        if market_shape is not None and (market_shape != LADDER_SHAPE or profile != "v2-scripted"):
            raise ValueError("only explicit maker-ladder-v1 on v2-scripted research is supported")
        if role_sizing is not None and (
            role_sizing != ROLE_SIZING or profile != "v2-scripted" or market_shape is not None
        ):
            raise ValueError("role-notional-sizing-v1 requires v2-scripted without maker-ladder-v1")
        if momentum_anchor is not None and (
            momentum_anchor != MOMENTUM_ANCHOR
            or profile != "v2-scripted"
            or market_shape is not None
        ):
            raise ValueError("prior-traded-close-v1 requires v2-scripted without maker-ladder-v1")
        self.momentum_anchor = momentum_anchor
        if momentum_anchor is not None:
            folder = Path(__file__).resolve().parent
            for name, expected in (
                ("background_market_momentum_anchor_research.py", MOMENTUM_SOURCE_SHA),
                ("paced_momentum_anchor_evidence.py", MOMENTUM_EVIDENCE_SHA),
            ):
                if sha256((folder / name).read_bytes()).hexdigest() != expected:
                    raise ValueError("frozen momentum source or proof differs")
        self.role_sizing = role_sizing
        if role_sizing is not None:
            source = Path(__file__).resolve().parent / "background_market_role_sizing_research.py"
            if sha256(source.read_bytes()).hexdigest() != ROLE_SIZING_SOURCE_SHA:
                raise ValueError("frozen role sizing candidate source differs")
        self.market_shape = market_shape
        if market_shape is not None:
            source = Path(__file__).resolve().parent / "background_market_ladder_research.py"
            if sha256(source.read_bytes()).hexdigest() != LADDER_SOURCE_SHA:
                raise ValueError("frozen ladder candidate source differs")
        self.profile = profile
        self.model = V1 if profile == "v1" else V2
        self.source = load_exam_plan(path, PLAN_SHA)
        if self.source.seed != SEED:
            raise ValueError("unexpected known engineering seed")
        self.config = WorldConfig(
            SEED, "normal", firms=20, background_traders=100, windows_per_day=24
        )
        self.events = (
            tuple(
                {**e, "market_window": 1 + 4 * (e["release_round"] - 1)}
                for e in self.source.compiled_events()
            )
            if profile == "v2-scripted"
            else ()
        )
        self.command = self.source.physical_command if profile == "v2-scripted" else None
        self.grant = self.source.fact_grant if profile == "v2-scripted" else None
        if self.command is not None and (
            self.command.release_window != 0
            or self.command.accepted_after_day != 5
            or self.grant is None
            or self.grant.release_day != 6
            or self.grant.release_window != 0
        ):
            raise ValueError(
                "only predeclared zero-window physical release supported in this 24-grid version"
            )
        self.identity: dict[str, Any] = {
            "version": "marketworld-accelerated-24x6-engineering-plan-v1",
            "profile": profile,
            "model": self.model,
            "source_plan_sha256": PLAN_SHA,
            "world_config": asdict(self.config),
            "market_windows": 720,
            "decisions": 180,
            "nominal_market_period_seconds": 5,
            "clock_mode": "accelerated-no-real-window-wait",
            "actual_decision_budget_seconds": 2,
            "explicit_news_mapping": "decision_round -> 1+4*(round-1)",
            "public_events": self.events,
            "physical": asdict(self.command) if self.command else None,
            "physical_boundary_tick": 264 if self.command else None,
            "authorized_grant": asdict(self.grant) if self.grant else None,
            "authorized_fact_origin_tick": 265 if self.grant else None,
            "ranking_eligible": False,
        }
        if market_shape is not None:
            self.identity["market_shape"] = {
                "version": LADDER_SHAPE,
                "history_maker_policy": "inventory-v1",
                "formal_maker_policy": "inventory-ladder-research-v1",
                "formal_activation_logical_tick": 121,
                "candidate_source_sha256": LADDER_SOURCE_SHA,
                "anchor_policy": "reference-on-untraded-v1",
                "ranking_eligible": False,
            }
        if role_sizing is not None:
            from marketworld.scenarios.background_market_role_sizing_research import (
                ROLE_INTENSITY_BPS,
            )

            self.identity["role_sizing"] = {
                "version": ROLE_SIZING,
                "history_role_sizing": "fixed-lots-v1",
                "formal_role_sizing": ROLE_SIZING,
                "formal_maker_policy": "inventory-v1",
                "formal_activation_logical_tick": 121,
                "candidate_source_sha256": ROLE_SIZING_SOURCE_SHA,
                "role_intensity_bps": dict(ROLE_INTENSITY_BPS),
                "risk_budget": (
                    "min(initial_cash_minor,initial_quantity*public_mark)"
                    "*actor_intensity_bps//10000"
                ),
                "ranking_eligible": False,
            }
        if momentum_anchor is not None:
            self.identity["momentum_anchor"] = {
                "version": MOMENTUM_ANCHOR,
                "candidate_source_sha256": MOMENTUM_SOURCE_SHA,
                "independent_evidence_source_sha256": MOMENTUM_EVIDENCE_SHA,
                "history_momentum_anchor": "genesis-open-v1",
                "formal_activation_logical_tick": 121,
                "formal_tick_offset": 120,
                "windows_per_day": 24,
                "capture": "last actual trade at or before latest completed prior day",
                "no_trade": "carry prior actual print; never traded means no momentum intent",
                "formal_role_sizing": ROLE_SIZING if role_sizing else "fixed-lots-v1",
                "ranking_eligible": False,
            }
        self.commitment = digest(self.identity)

    def world(self) -> EconomicWorld | NetworkWorld:
        return (
            generate_world(self.config)
            if self.profile == "v1"
            else generate_network_world(self.config)
        )

    def public(self, world: EconomicWorld | NetworkWorld, w: int) -> PublicWindow:
        value = world.trading[w - 1]
        due = tuple(PublicNews(**e["news"]) for e in self.events if e["market_window"] == w)
        return replace(value, news=value.news + due)

    def branch(self, boundary: dict[str, Any]) -> PhysicalResearchWorld:
        if (
            self.command is None
            or boundary["tick"] != 264
            or boundary["completed_decisions"] != 36
            or boundary["market_window"] != 144
        ):
            raise ValueError("wrong actual 24-grid physical boundary")
        return branch_physical_world(self.config, self.command)

    def fact(self, receipt: dict[str, Any]) -> dict[str, Any]:
        if (
            self.grant is None
            or self.command is None
            or receipt["boundary"]["tick"] != 264
            or receipt["plan_sha256"] != self.commitment
        ):
            raise ValueError("fact requires actual accepted precommitted physical action")
        b = {
            "version": "marketworld-paced-precommitted-physical-fact-v1",
            "issuer": "committed-script-operator",
            "kind": "committed_future_physical_action",
            "recipient_id": self.grant.recipient_id,
            "release_day": self.grant.release_day,
            "release_window": 0,
            "action": {
                "target_kind": self.command.target_kind,
                "target": self.command.target,
                "effective_day": self.command.effective_day,
                "duration_days": self.command.duration_days,
                "capacity_bps": self.command.capacity_bps,
                "demand_bps": self.command.demand_bps,
                "service_bps": self.command.service_bps,
                "public_release_day": self.command.release_day,
                "public_release_window": 0,
            },
        }
        return {**b, "content_sha256": digest(b)}

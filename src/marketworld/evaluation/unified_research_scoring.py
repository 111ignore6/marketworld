"""Source-only common independent research valuation boundary; never ranks/dispatches.

Trusted profile-specific regeneration is distinct from common market replay.
Do not promote old reports, trust report verification booleans or treat this
module as a competition qualification certificate.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from contextlib import closing
from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from marketworld.evaluation.research_scoring import research_score
from marketworld.market.models import Trade
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
from marketworld.scenarios.continuous_history import verify_continuous_history
from marketworld.scenarios.economic_world import EconomicWorld, WorldConfig, generate_world
from marketworld.scenarios.network_world import (
    NetworkWorld,
    generate_network_world,
    verify_network_ledger,
)
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.v10_init import InitManifest

if TYPE_CHECKING:
    from marketworld.scenarios.research_edition_contract import ResearchEditionPlan

MAX_JSON: Final = 8 * 1024**2
MAX_DB: Final = 1024**3
SCHEMA: Final = "marketworld-unified-independent-research-valuation-v1"
RESEARCH_REPORT: Final = "research-report.json"
COMMON_FILES: Final = frozenset(
    {
        "market.sqlite3",
        RESEARCH_REPORT,
        "world-config.json",
        "market-manifest.json",
        "private-unified-edition.json",
        "public-window-evidence.jsonl",
        "public-traded-history.json",
    }
)
LEDGER_FILE: Final = "private-network-ledger.jsonl"
SCHEDULE_FILE: Final = "private-research-schedule.json"
JOINT_FILE: Final = "private-research-joint.json"
SCHEDULE_VERSION: Final = "stochastic-shock-v1-research"
JOINT_VERSION: Final = "joint-schedule-anchor-role-willingness-v2-research"
SERVICE_VERSION: Final = "service-cost-market-composition-v1"
EXTRA_FILES: Final = {
    "canonical-normal-v1": frozenset(),
    "canonical-normal-v2": frozenset({LEDGER_FILE}),
    "stochastic-v1": frozenset({SCHEDULE_FILE, JOINT_FILE}),
    "stochastic-v2": frozenset({SCHEDULE_FILE, JOINT_FILE, LEDGER_FILE}),
    "service-cost-v2": frozenset({LEDGER_FILE}),
}
PROOF_VERSIONS: Final = {
    "stochastic-v1": JOINT_VERSION,
    "stochastic-v2": JOINT_VERSION,
    "service-cost-v2": SERVICE_VERSION,
}
ACTION_NAMES: Final = (
    "background_submitted",
    "background_accepted",
    "background_cancelled",
    "background_cancelled_accepted",
    "background_rejected",
    "background_fills_on_actions",
    "entrant_actions",
    "entrant_accepted",
    "entrant_fills_on_actions",
)

World = EconomicWorld | NetworkWorld


@dataclass(frozen=True, slots=True)
class RegeneratedProfile:
    """Actual regenerated projection and independently recomputed report fields.

    Not a capability token; returned only by trusted, source-reviewed code. A
    caller-supplied verification bool, opaque digest or report dict alone is not
    sufficient. For service V2 world is the service-specific NetworkWorld
    projection; the service-ledger verifier must separately prove its header.
    """

    world: World
    report_fields: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class VersionProof:
    """Explicit trusted code hook for currently unintegrated research profiles."""

    profile: str
    version: str
    regenerate: Callable[[ResearchEditionPlan, WorldConfig, Path], RegeneratedProfile]


def _canonical(value: Any) -> bytes:
    # Keep old canonical encoding instead of inventing another score/tape identity.
    from marketworld.scenarios.economic_trial import _canonical as encode

    return encode(value)


def _file(root: Path, name: str) -> Path:
    from marketworld.evaluation.research_durable import _file as read_file

    return read_file(root, name)


def _read(root: Path, name: str) -> Any:
    from marketworld.evaluation.research_durable import _read as read_json

    return read_json(root, name)


def _parse(value: bytes) -> Any:
    from marketworld.evaluation.research_durable import _parse as parse_json

    return parse_json(value)


def _count(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("invalid independent action count")
    return value


def _same(a: Any, b: Any, reason: str) -> None:
    if _canonical(a) != _canonical(b):
        raise ValueError(reason)


def _hash(path: Path, limit: int) -> str:
    count = 0
    digest = sha256()
    with path.open("rb") as source:
        while block := source.read(1024**2):
            count += len(block)
            if count > limit:
                raise ValueError("unified research evidence exceeds byte budget")
            digest.update(block)
    return digest.hexdigest()


def unified_artifact_commitment(root: Path, profile: str) -> dict[str, str]:
    """Freeze exact retained artifacts; never treat it as an external signature."""
    if profile not in EXTRA_FILES:
        raise ValueError("unknown unified profile")
    if root.is_symlink() or not root.is_dir():
        raise ValueError("regular research directory required")
    for name in (
        "report.json",
        "failure.json",
        "market.sqlite3-wal",
        "market.sqlite3-shm",
        "market.sqlite3-journal",
    ):
        path = root / name
        if path.exists() or path.is_symlink():
            raise ValueError("official, failed or unsealed evidence forbidden")
    extras = EXTRA_FILES[profile]
    for name in {LEDGER_FILE, SCHEDULE_FILE, JOINT_FILE} - extras:
        path = root / name
        if path.exists() or path.is_symlink():
            raise ValueError("unexpected cross-profile evidence")
    return {
        name: _hash(
            _file(root, name), MAX_DB if name in ("market.sqlite3", LEDGER_FILE) else MAX_JSON
        )
        for name in sorted(COMMON_FILES | extras)
    }


def audit_market_snapshot(
    root: Path,
    world: World,
    expected_manifest: InitManifest,
    report: Mapping[str, Any],
) -> dict[str, Any]:
    """Common read-only valuation core for actual, sealed completed market.

    Caller owns independent exogenous world/version regeneration and input hash
    freeze. This core does not admit a profile or assert policy reproduction.
    It can also be used by the research-only writer before serializing its
    draft report, and by old archived research tests for invariance.
    """
    # Lazy import prevents circular dependency in future economic_trial writer.
    from marketworld.evaluation.research_durable import _public_reference
    from marketworld.scenarios.economic_trial import RUN_ID, _audit_recovered_economic

    if (
        report.get("storage_engine") != "v14-lab"
        or report.get("history_mode") != "continuous-v1"
        or report.get("formal_tick_offset") != 120
        or report.get("decision_windows") != 180
        or report.get("paced") is not False
        or world.config.history_days != 120
        or world.config.trading_days != 30
        or world.config.windows_per_day != 6
        or len(world.history) != 120
        or len(world.trading) != 180
    ):
        raise ValueError("unsupported independent market cadence or evidence")
    if any(key not in report for key in ACTION_NAMES):
        raise ValueError("missing formal action counters")
    actions = {key: _count(report[key]) for key in ACTION_NAMES}
    history = report.get("traded_prehistory")
    storage = report.get("storage_profile")
    if not isinstance(history, dict) or not isinstance(storage, dict):
        raise ValueError("missing history or durable action evidence")
    required_actions = _count(storage.get("durable_submit_cancel_actions"))
    manifest = InitManifest.model_validate(_read(root, "market-manifest.json"))
    if manifest != expected_manifest:
        raise ValueError("retained genesis differs from independently regenerated manifest")
    # Existing reference helper is structural: both EconomicWorld and NetworkWorld
    # have the same config/history/trading PublicWindow projection. Do not
    # substitute canonical V1 public evidence for a network/research projection.
    refs = _public_reference(root, cast(EconomicWorld, world), dict(report))
    with closing(_HybridReadStore(_file(root, "market.sqlite3"))) as store:
        if store._connection.execute("PRAGMA user_version").fetchone()[0] != 14:
            raise ValueError("unified market requires V14")
        manager = RunManager(store)
        score = _audit_recovered_economic(
            store,
            manager,
            world,
            expected_manifest,
            "continuous-v1",
            120,
            actions,
            RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
            False,
        )
        if report.get("state_fingerprint") != score[0]:
            raise ValueError("independently replayed state differs")
        if not store.verify_hash_chain(RUN_ID):
            raise ValueError("complete durable market chain invalid")
        reader = store._reader(RUN_ID)
        if reader.prefix != reader.head or reader.prefix_hash != reader.head_hash:
            raise ValueError("market evidence not fully sealed")
        head, head_hash = reader.head, reader.head_hash.hex()
        action_count = trade_count = 0
        tape_sha = sha256()

        def tape() -> Iterator[Trade]:
            nonlocal action_count, trade_count
            for row in store.iter_timeline(RUN_ID, include_trades=True):
                if row["event_type"] in ("submit_order", "cancel_order"):
                    action_count += 1
                    tape_sha.update(
                        _canonical(
                            {
                                key: row[key]
                                for key in (
                                    "event_type",
                                    "tick",
                                    "participant_id",
                                    "action_id",
                                    "accepted",
                                    "payload",
                                    "trades",
                                )
                            }
                        )
                        + b"\n"
                    )
                for trade in cast(list[dict[str, Any]], row["trades"]):
                    trade_count += 1
                    yield Trade(**trade)

        research = research_score(
            manager.get_run(RUN_ID),
            ENTRANT,
            formal_start_tick=120,
            authenticated_ordered_tape=tape(),
            tape_provenance=(
                f"complete chain/locator and ledger replay verified, sealed head {head}:{head_hash}"
            ),
            published_reference=refs,
            reference_provenance=(
                "180 regenerated public windows matched sequential release digests"
            ),
        )
        if action_count != required_actions:
            raise ValueError("durable action count differs")
        verify_continuous_history(store, expected_manifest, ENTRANT, history)
        if sha256(_canonical(_read(root, "public-traded-history.json"))).hexdigest() != history.get(
            "public_bars_sha256"
        ):
            raise ValueError("retained public history differs")
    return {
        "legacy_marked_curve_diagnostic": score[1],
        "legacy_evaluation_error": score[2],
        "legacy_liquidation_diagnostic": score[3],
        "research_report": research,
        "provenance": {
            "complete_sealed_head_sequence": head,
            "complete_sealed_head_sha256": head_hash,
            "complete_tape_trade_count": trade_count,
            "durable_action_count": action_count,
            "ordered_actions_and_trades_sha256": tape_sha.hexdigest(),
            "public_projection_sha256": report["public_projection_sha256"],
            "ledger_and_tape_replayed": True,
        },
    }


def _canonical_profile(root: Path, profile: str, config: WorldConfig) -> RegeneratedProfile:
    if profile == "canonical-normal-v1":
        return RegeneratedProfile(generate_world(config), {})
    if profile != "canonical-normal-v2":
        raise ValueError("not a canonical profile")
    world = generate_network_world(config)
    ledger_sha, recovered = verify_network_ledger(world, _file(root, LEDGER_FILE))
    if recovered != world:
        raise ValueError("independent network world differs")
    return RegeneratedProfile(
        recovered,
        {
            "network_accounting": {
                **recovered.summary,
                "ledger_sha256": ledger_sha,
                "independent_recovery_verified": True,
            },
        },
    )


def _verify_service_projection(world: NetworkWorld, plan: ResearchEditionPlan, path: Path) -> None:
    """Check actual service ledger rows against the regenerated projection.

    The trusted service callback still must regenerate the private schedule and
    verify the service-specific ledger header/bytes with the versioned source.
    This cross-check prevents substitution of an unrelated canonical projection.
    """
    lines = world.ledger_chunks()
    canonical_header = _parse(next(lines))
    with path.open("rb") as source:
        first = source.readline(MAX_JSON + 1)
        if len(first) > MAX_JSON:
            raise ValueError("service header exceeds evidence budget")
        header = _parse(first)
        if not isinstance(header, dict):
            raise ValueError("invalid service ledger header")
        research = header.pop("research", None)
        if (
            header.get("version") != plan.actual_world_model
            or not isinstance(research, dict)
            or research.get("severity") != plan.severity
            or research.get("schedule_rule") != "daily-uniform-integer-bps-v1"
            or research.get("public_notice_rule") != "realized-daily-rate-T+2-no-sentiment-v1"
        ):
            raise ValueError("service ledger model/severity/notice evidence differs")
        header["version"] = canonical_header["version"]
        _same(header, canonical_header, "service projection opening or config differs")
        for expected in lines:
            if source.readline(len(expected) + 1) != expected:
                raise ValueError("service ledger row differs from regenerated projection")
        if source.read(1):
            raise ValueError("unexpected trailing service ledger evidence")


def _regenerate(
    root: Path,
    plan: ResearchEditionPlan,
    config: WorldConfig,
    report: Mapping[str, Any],
    committed: Mapping[str, str],
    version_proof: VersionProof | None,
) -> RegeneratedProfile:
    profile = plan.profile
    if profile not in EXTRA_FILES:
        raise ValueError("unknown unified profile")
    if profile in PROOF_VERSIONS:
        version = PROOF_VERSIONS[profile]
        if (
            version_proof is None
            or version_proof.profile != profile
            or version_proof.version != version
        ):
            raise ValueError("missing matching source-reviewed version-specific proof callback")
        regenerated = version_proof.regenerate(plan, config, root)
    else:
        if version_proof is not None:
            raise ValueError("canonical world regenerators cannot be overridden")
        regenerated = _canonical_profile(root, profile, config)
    if not isinstance(regenerated, RegeneratedProfile):
        raise ValueError("version proof returned no regenerated world")
    world = regenerated.world
    expected_type: type[World]
    if profile == "service-cost-v2":
        # Service projection deliberately cannot enter ordinary V2 ledgers.
        # Identity is the exact trusted source class, never a class-name match,
        # broad isinstance() or a report-provided type. Older sources without
        # the isolated subtype fail closed until integrated.
        from marketworld.scenarios import network_world

        service_type = getattr(network_world, "_ResearchServiceProjection", None)
        if (
            not isinstance(service_type, type)
            or service_type is NetworkWorld
            or not issubclass(service_type, NetworkWorld)
        ):
            raise ValueError("isolated service projection type is not integrated")
        expected_type = service_type
    else:
        expected_type = EconomicWorld if profile.endswith("-v1") else NetworkWorld
    if type(world) is not expected_type or world.config != config:
        raise ValueError("regenerated actual world type or configuration differs")

    fields = regenerated.report_fields
    expected_fields = set()
    if isinstance(world, NetworkWorld):
        expected_fields.add("network_accounting")
        ledger = fields.get("network_accounting")
        expected_network = {
            **world.summary,
            "ledger_sha256": committed[LEDGER_FILE],
            "independent_recovery_verified": True,
        }
        _same(ledger, expected_network, "recomputed network/ledger proof differs")
        if profile == "service-cost-v2":
            _verify_service_projection(world, plan, _file(root, LEDGER_FILE))
        elif world.ledger_sha256 != committed[LEDGER_FILE]:
            raise ValueError("regenerated network ledger bytes differ from frozen ledger")
    if profile.startswith("stochastic-"):
        expected_fields |= {"research_schedule_commitment", "research_joint_manifest"}
        if getattr(world, "schedule_version", None) != SCHEDULE_VERSION:
            raise ValueError("regenerated stochastic schedule version differs")
        schedule = fields.get("research_schedule_commitment")
        joint = fields.get("research_joint_manifest")
        if not isinstance(schedule, Mapping) or not isinstance(joint, Mapping):
            raise ValueError("missing regenerated stochastic commitments")
        _same(schedule, _read(root, SCHEDULE_FILE), "retained schedule differs")
        _same(joint, _read(root, JOINT_FILE), "retained joint manifest differs")
        if (
            schedule.get("schedule_version") != SCHEDULE_VERSION
            or joint.get("joint_version") != JOINT_VERSION
            or joint.get("schedule") != schedule
        ):
            raise ValueError("stochastic proof version differs")
        # Verify what the regenerated world actually exposes, not a supplied
        # canonical comparator. The version-specific callback must additionally
        # regenerate private truth/events and exact source/joint/ledger evidence.
        projection = {
            "history": [asdict(v) for v in world.history],
            "trading": [asdict(v) for v in world.trading],
        }
        actual_schedule_facts = {
            "world_model": plan.world_model,
            "world_config_sha256": sha256(_canonical(asdict(config))).hexdigest(),
            "public_projection_sha256": sha256(_canonical(projection)).hexdigest(),
            "private_events_sha256": sha256(
                _canonical([asdict(e) for e in world.private_events])
            ).hexdigest(),
            "private_truth_sha256": sha256(
                _canonical([asdict(d) for d in world.truth])
            ).hexdigest(),
        }
        if any(schedule.get(k) != v for k, v in actual_schedule_facts.items()):
            raise ValueError(
                "stochastic regenerated config, events, truth or public projection differs"
            )
        source_hashes = joint.get("source_module_sha256")
        required_sources = {
            "research_joint.py",
            "research_schedule.py",
            "stochastic_schedule.py",
            "economic_trial.py",
            "economic_world.py",
            "network_world.py",
            "background_market.py",
            "continuous_history.py",
            "randomness.py",
        }
        if not isinstance(source_hashes, Mapping) or not required_sources <= source_hashes.keys():
            raise ValueError("stochastic joint source commitments incomplete")
        source_root = Path(__file__).resolve().parent.parent / "scenarios"
        for name, digest in source_hashes.items():
            if not isinstance(name, str) or Path(name).name != name or not name.endswith(".py"):
                raise ValueError("invalid stochastic source module identity")
            if _hash(_file(source_root, name), MAX_JSON) != digest:
                raise ValueError("stochastic joint source module bytes differ")
        settings = joint.get("market_policy_settings")
        if not isinstance(settings, Mapping) or any(
            settings.get(key) != plan.options()[key]
            for key in (
                "maker_policy",
                "maker_quote_anchor_policy",
                "background_role_allocation_policy",
                "willingness_policy",
                "liquidity_profile",
                "history_mode",
                "background_group_traders",
                "maker_depth_multiplier",
                "range_codec",
                "enable_public_sentiment",
                "compact_terminal_storage",
            )
        ):
            raise ValueError("stochastic joint model and willingness settings differ")
    if set(fields) != expected_fields:
        raise ValueError("unknown or incomplete independently regenerated profile proof")
    for key in expected_fields:
        _same(fields[key], report.get(key), f"reported profile proof differs: {key}")
    for key in {
        "network_accounting",
        "research_schedule_commitment",
        "research_joint_manifest",
    } - expected_fields:
        if key in report:
            raise ValueError("cross-profile report evidence forbidden")
    return regenerated


def verify_unified_edition(
    root: Path,
    plan: ResearchEditionPlan,
    expected_sha256: Mapping[str, str],
    *,
    version_proof: VersionProof | None = None,
) -> dict[str, Any]:
    """Independent common research valuation; fail closed before qualification.

    Requires a trusted, independently retained artifact commitment and the
    versioned edition contract. External profile hooks must be reviewed source
    code, not results from participants, files, or report-supplied callbacks.
    """
    # This module intentionally depends on the separately reviewed edition
    # contract only for the new entry point, not historical market audits.
    from marketworld.scenarios.economic_trial import _init_manifest
    from marketworld.scenarios.research_edition_contract import (
        ResearchEditionPlan,
        edition_manifest,
        validate_quarantined_payload,
    )

    if type(plan) is not ResearchEditionPlan:
        raise ValueError("exact validated unified edition plan required")
    frozen = dict(expected_sha256)
    if unified_artifact_commitment(root, plan.profile) != frozen:
        raise ValueError("unified artifact commitment differs")
    report = _read(root, RESEARCH_REPORT)
    if not isinstance(report, dict):
        raise ValueError("research report object required")
    validate_quarantined_payload(plan, report)
    config = WorldConfig(**_read(root, "world-config.json"))
    _same(
        asdict(config), plan.config(), "private world configuration differs from committed edition"
    )
    regenerated = _regenerate(root, plan, config, report, frozen, version_proof)
    options = plan.options()
    expected = _init_manifest(
        regenerated.world,
        options["maker_depth_multiplier"],
        options["liquidity_profile"],
        options["history_mode"],
        background_role_allocation_policy=options["background_role_allocation_policy"],
    )
    if plan.profile.startswith("stochastic-"):
        joint = regenerated.report_fields["research_joint_manifest"]
        if (
            joint["market_genesis_manifest_sha256"]
            != sha256(_canonical(expected.model_dump(mode="json"))).hexdigest()
        ):
            raise ValueError("stochastic regenerated market genesis commitment differs")
    public_projection = sha256(
        _canonical(
            {
                "history": [asdict(v) for v in regenerated.world.history],
                "trading": [asdict(v) for v in regenerated.world.trading],
            }
        )
    ).hexdigest()
    edition = edition_manifest(
        plan,
        expected.model_dump(mode="json"),
        public_projection,
    )
    _same(
        edition,
        _read(root, "private-unified-edition.json"),
        "regenerated unified edition manifest differs from retained bytes",
    )
    _same(
        edition,
        report.get("research_edition_manifest"),
        "regenerated unified edition manifest differs from report",
    )
    audited = audit_market_snapshot(root, regenerated.world, expected, report)
    research = audited["research_report"]
    _same(
        report["research_metrics"],
        research["marked_curve_diagnostic"],
        "unified reported 180-period curve differs from actual evidence",
    )
    _same(
        report["research_terminal_liquidation"],
        research["terminal_execution"],
        "unified reported settlement differs from actual evidence",
    )
    _same(
        report.get("research_evaluation_error"),
        research["marked_curve_error"],
        "unified reported evaluation error differs",
    )
    if unified_artifact_commitment(root, plan.profile) != frozen:
        raise ValueError("unified source evidence changed during audit")
    return {
        "schema": SCHEMA,
        "scope": "research valuation integrity only; not model quality, sandbox or ranking proof",
        "ranking_eligible": False,
        "score_eligible": False,
        "research_edition_plan_sha256": plan.commitment,
        "profile": plan.profile,
        "artifact_commitment": frozen,
        "regenerated_profile_fields": dict(regenerated.report_fields),
        "research_report": research,
        "legacy_marked_curve_diagnostic_not_official": audited["legacy_marked_curve_diagnostic"],
        "provenance": {
            **audited["provenance"],
            "all_artifact_hashes_unchanged": True,
            "external_signature_verified": False,
            "policy_action_generation_certified": False,
            "sandbox_certified": False,
        },
    }

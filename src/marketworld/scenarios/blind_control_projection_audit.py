"""Blind/control independent actual public depth/as-of replay at quote cuts.

H0 verifies a genuine null physical branch, not a zero-impact surrogate.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

from marketworld.market.models import Side
from marketworld.participants.service import ParticipantPrincipal
from marketworld.runs.experiment import ExperimentRun
from marketworld.runs.state_stream import stream_state_fingerprint
from marketworld.scenarios.background_market_carry_actor_research import PriorTradedClose
from marketworld.scenarios.bound_policy_core import canonical, digest
from marketworld.scenarios.blind_control_plan import PreparedBlindArmGenesisV1
from marketworld.scenarios.blind_control_projection import BlindNominalArmAdapterV1
from marketworld.scenarios.blind_control_formal import NullControlBoundary
from marketworld.scenarios.bound_formal_engine import DurableCut
from marketworld.scenarios.intraday_audit import (
    BoundTapeAudit, _audit_bound_market_tape_with_callbacks,
)
from marketworld.scenarios.nominal_physical_adapter import AcceptedPhysicalBoundary, NominalPhysicalBranchV1
from marketworld.scenarios.stimulus_projection import StimulusOrigin
from marketworld.scenarios.windows import ENTRANT
from marketworld.storage.sqlite import SQLiteStore

MAX_FRAME_ROW = 512 * 1024


@dataclass(frozen=True, slots=True)
class BlindFullProjectionAudit:
    quote_tape: BoundTapeAudit
    frame_tape_sha256: str
    actual_public_windows: int
    actual_prior_close_days: int
    independently_verified_baseline_ledger_sha256: str
    independently_verified_physical_ledger_sha256: str | None
    independently_verified_own_fact_sha256: str | None
    independently_verified_null_control_boundary: bool
    independently_verified_depth: bool = True


def audit_blind_full_projection_tape(
    store: SQLiteStore, prepared: PreparedBlindArmGenesisV1, *, quote_path: Path,
    expected_quote_sha256: str, frame_path: Path, expected_frame_sha256: str,
    baseline_ledger_path: Path, physical_ledger_path: Path | None,
    actual_branch: NominalPhysicalBranchV1 | None,
    actual_null_control_boundary: NullControlBoundary | None,
    expected_own_fact_sha256: str | None,
) -> BlindFullProjectionAudit:
    """Replay actual frozen pre-entrant quotes, depth and public stimulus in one scan.

    No live writer proof; caller must independently seal/recover first. The
    physical branch is independently reconstructed at the actual D5 replay cut,
    rather than trusting submitted dates or a caller-provided replay hook.
    """
    if type(prepared) is not PreparedBlindArmGenesisV1 or type(prepared.economy) is not BlindNominalArmAdapterV1:
        raise ValueError("exact prepared private blind/control policy required")
    adapter = prepared.economy
    shocked = adapter.has_physical
    if shocked:
        if (type(actual_branch) is not NominalPhysicalBranchV1 or physical_ledger_path is None
                or actual_null_control_boundary is not None or type(expected_own_fact_sha256) is not str):
            raise ValueError("shocked arm requires actual physical branch and own fact evidence")
    elif (prepared.arm.kind != "H0" or actual_branch is not None or physical_ledger_path is not None
          or expected_own_fact_sha256 is not None or type(actual_null_control_boundary) is not NullControlBoundary):
        raise ValueError("H0 requires genuine null branch/fact evidence and actual matched boundary")
    stimulus = prepared.stimulus()
    world = adapter.verify_baseline(baseline_ledger_path)
    issuers = [{"symbol": f.symbol, "industry": f.industry, "shares": f.shares} for f in world.firms]
    count, anchor_days = 0, 0
    frame_digest = sha256()
    anchor: dict[str, Any] | None = None
    branch_sha: str | None = None
    fact_sha: str | None = None
    null_boundary_verified = False
    entrant_manifest = next(p for p in prepared.fee.genesis().participants if p.participant_id == ENTRANT)
    replay_principal = ParticipantPrincipal(prepared.fee.config.run_id, ENTRANT, frozenset(entrant_manifest.scopes))
    with frame_path.open("rb") as frames:
        def before_advance(run: ExperimentRun, next_tick: int) -> None:
            nonlocal anchor, anchor_days
            if not 121 <= next_tick <= 840 or (next_tick - 121) % 24:
                return
            if run.current_tick != next_tick - 1:
                raise ValueError("independent prior-close boundary differs")
            mapping = {}
            for spec in run.config.instruments:
                q = run.snapshot(spec.instrument_id)
                price = q.last_price_ticks if q.last_trade_tick is not None else None
                mapping[spec.instrument_id] = asdict(PriorTradedClose(
                    price, q.last_trade_tick, run.current_tick,
                ))
            anchor = {
                "market_window": next_tick - 120, "boundary": run.current_tick,
                "mapping": mapping, "sha256": digest(canonical(mapping)),
            }
            anchor_days += 1

        def capture(run: ExperimentRun, w: int, head: int, head_hash: bytes) -> None:
            nonlocal count, branch_sha, fact_sha, null_boundary_verified
            if w != count + 1 or run.current_tick != 120 + w or len(head_hash) != 32 or anchor is None:
                raise ValueError("independent public cut missing or unordered")
            count = w
            public = asdict(stimulus.next_public(w, run.current_tick))
            quotes, depth = [], []
            for spec in run.config.instruments:
                q = run.snapshot(spec.instrument_id)
                quotes.append(asdict(q))
                bid = run.top_price_depth(spec.instrument_id, Side.BUY)
                ask = run.top_price_depth(spec.instrument_id, Side.SELL)
                depth.append({
                    "instrument_id": spec.instrument_id, "trading_halted": q.trading_halted,
                    "bid": asdict(bid) if bid is not None else None,
                    "ask": asdict(ask) if ask is not None else None,
                })
            tape = {
                "market_window": w, "logical_tick": run.current_tick,
                "market_revision": run.market_revision, "quotes": quotes,
            }
            payload = {**tape, "world": public, "aggregate_top_depth": depth, "prior_traded_close": anchor}
            actual_cut = {
                "logical_tick": run.current_tick, "head_sequence": head,
                "head_sha256": head_hash.hex(), "revision": run.market_revision,
            }
            projection = {**tape, "world": public, "issuers": issuers}
            row = {
                "cut": actual_cut, "payload": payload, "public_sha256": digest(canonical(payload)),
                "bridge_public_projection_sha256": digest(canonical(projection)),
            }
            raw = frames.readline(MAX_FRAME_ROW + 1)
            if raw != canonical(row) + b"\n":
                raise ValueError("actual frozen public/depth/anchor/bridge projection differs from replay")
            frame_digest.update(raw)
            if (w - 1) % 4 == 0:
                own_fact = stimulus.own_fact(replay_principal, StimulusOrigin(
                    w, run.current_tick, 1 + (w - 1) // 4, run.market_revision,
                ))
                if own_fact is not None:
                    if not shocked or w != 145 or fact_sha is not None or digest(own_fact) != expected_own_fact_sha256:
                        raise ValueError("actual private fact commitment/visibility differs from replay")
                    fact_sha = digest(own_fact)
            if w == 144:
                # w144 is not a designated decision origin: this replay quote
                # cut is the exact closed matched D5 durable exchange boundary.
                state = stream_state_fingerprint(run)
                if shocked:
                    if branch_sha is not None:
                        raise ValueError("duplicate nominal physical branch")
                    assert actual_branch is not None and physical_ledger_path is not None
                    boundary = AcceptedPhysicalBoundary(
                        run.current_tick, w, 36, head, head_hash.hex(), state, run.market_revision,
                    )
                    if actual_branch.boundary != boundary:
                        raise ValueError("physical receipt not bound to actual D5 replay boundary")
                    rebuilt = adapter.verify_branch(
                        boundary, physical_ledger_path, actual_branch.candidate_ledger_sha256,
                    )
                    if rebuilt != actual_branch:
                        raise ValueError("physical receipt/ledger/prefix evidence differs")
                    stimulus.bind_accepted_branch(rebuilt)
                    branch_sha = rebuilt.candidate_ledger_sha256
                else:
                    actual_null = NullControlBoundary(
                        DurableCut(run.current_tick, head, head_hash.hex(), run.market_revision),
                        w, 36, state,
                    )
                    if actual_null != actual_null_control_boundary or null_boundary_verified:
                        raise ValueError("actual H0 matched boundary differs; no branch exists")
                    null_boundary_verified = True

        result = _audit_bound_market_tape_with_callbacks(
            store, prepared.fee, ENTRANT, path=quote_path, expected_digest=expected_quote_sha256,
            capture_extra=capture, before_advance_extra=before_advance,
        )
        if (count != 720 or anchor_days != 30 or (branch_sha is not None) != shocked
                or (fact_sha is not None) != shocked or null_boundary_verified == shocked
                or frames.read(1) or frame_digest.hexdigest() != expected_frame_sha256):
            raise ValueError("independent public/depth/anchor/physical replay incomplete")
    return BlindFullProjectionAudit(
        result, expected_frame_sha256, count, anchor_days, world.ledger_sha256,
        branch_sha, fact_sha, null_boundary_verified,
    )

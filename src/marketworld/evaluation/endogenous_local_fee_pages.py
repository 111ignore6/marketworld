"""Opt-in, sealed local participant receipt reconstruction in one bounded scan.

No wire API changes. This is the same independent fee reducer and immutable
snapshot as FeeSettlementTraceV2.private_fee_receipts, but sequential pages
share a reducer. Only the trusted local participant host replay should use it.
The caller must exhaust this iterator through the final page before relying
on any result; the old arbitrary cursor API remains untouched.
"""
from __future__ import annotations

import hashlib
from collections.abc import Iterable, Iterator

from marketworld.evaluation.fee_settlement_trace_v2 import (
    FEE_DENOMINATOR,
    PROVENANCE,
    FeeReceiptV2,
    FeeSettlementCutV2,
    FeeSettlementTraceV2,
    PrivateFeePageV2,
    _Reducer,
    _identifier,
    _require,
)
from marketworld.participants.service import RunManager


def iter_local_final_fee_pages(
    trace: FeeSettlementTraceV2, token: str, *, limit: int = 256,
    expected_snapshot_head_sha256: str,
) -> Iterator[PrivateFeePageV2]:
    """Replay one full sealed snapshot once; preserve exact own page/cursor law.

    Initially there is no arbitrary cursor: start at (1,0), through the exact
    committed terminal head only. A single lookahead own receipt sets the
    legacy next inclusive cursor, even for multiple trades at one sequence.
    Other participants' receipts are never buffered or yielded here.
    """
    trace._check_snapshot()
    if type(token) is not str or not token or not token.isascii() or len(token) > 128:
        raise PermissionError("invalid participant token")
    token_digest = hashlib.sha256(token.encode()).digest()
    row = trace._store.participant_by_token_hash(token_digest)
    if (
        row is None
        or row["token_hash"] != token_digest
        or row["run_id"] != trace._config.run_id
        or not isinstance(row["scopes"], list)
        or RunManager.OBSERVATION_SCOPE not in row["scopes"]
    ):
        raise PermissionError("own observation scope required")
    pid = _identifier(row["participant_id"])
    _require(
        pid in {p.participant_id for p in trace._genesis.participants},
        "invalid own account",
    )
    through = trace.head_sequence
    head = trace.head_sha256
    _require(
        type(through) is int
        and trace.start_sequence <= through
        and expected_snapshot_head_sha256 == head
        and type(limit) is int and 1 <= limit <= 256,
        "invalid exact final fee page snapshot/budget",
    )

    def page(
        selected: list[FeeReceiptV2], next_sequence: int, next_index: int, has_more: bool,
    ) -> PrivateFeePageV2:
        return PrivateFeePageV2(
            trace._config.run_id,
            trace._config.fee_execution_binding,
            trace._config.fee_policy,
            trace._config.fee_bps,
            FEE_DENOMINATOR,
            PROVENANCE,
            through,
            head,
            through,
            tuple(selected),
            next_sequence,
            next_index,
            has_more,
        )

    pending: list[FeeReceiptV2] = []
    reducer = _Reducer(trace._genesis, trace._config)
    for _, receipts in trace._scan(reducer, through):
        for account, receipt in receipts:
            if account != pid:
                continue
            if len(pending) == limit:
                # Same inclusive next cursor as the old limit+1 lookahead.
                # The following page must start with precisely this receipt.
                trace._check_snapshot()
                yield page(pending, receipt.sequence, receipt.trade_index, True)
                pending = []
            pending.append(receipt)

    # _scan must be completely consumed before final publication; it verifies
    # the exact durable sequence and normalized trade rows at its tail.
    trace._check_snapshot()
    _require(reducer.cut() == trace._head_cut, "streamed final fee state differs")
    yield page(pending, through + 1, 0, False)


def iter_local_fee_cuts_with_receipts(
    trace: FeeSettlementTraceV2, token: str, sequences: Iterable[int], *,
    expected_snapshot_head_sha256: str,
) -> Iterator[tuple[FeeSettlementCutV2 | None, tuple[FeeReceiptV2, ...]]]:
    """Fuse local host's exact ordered cuts and own receipts in one sealed scan.

    This is NOT a public paging API. It emits only requested independent cuts
    and receipts belonging to the authenticated own principal. At most one
    event's receipt tuple is retained per yield. The caller must consume the
    generator to exhaustion before publishing any result, so all normalized
    durable rows, exact terminal cut and fixed snapshot are still verified.
    """
    trace._check_snapshot()
    if type(token) is not str or not token or not token.isascii() or len(token) > 128:
        raise PermissionError("invalid participant token")
    token_digest = hashlib.sha256(token.encode()).digest()
    row = trace._store.participant_by_token_hash(token_digest)
    if (
        row is None
        or row["token_hash"] != token_digest
        or row["run_id"] != trace._config.run_id
        or not isinstance(row["scopes"], list)
        or RunManager.OBSERVATION_SCOPE not in row["scopes"]
    ):
        raise PermissionError("own observation scope required")
    pid = _identifier(row["participant_id"])
    _require(pid in {p.participant_id for p in trace._genesis.participants}, "invalid own account")
    through = trace.head_sequence
    requested = tuple(sequences)
    _require(
        type(through) is int
        and expected_snapshot_head_sha256 == trace.head_sha256
        and bool(requested)
        and all(type(s) is int and trace.start_sequence <= s <= through for s in requested)
        and tuple(sorted(set(requested))) == requested
        and requested[-1] == through,
        "invalid local fused final fee cuts/snapshot",
    )
    wanted = iter(requested)
    target = next(wanted, None)
    reducer = _Reducer(trace._genesis, trace._config)
    for seq, receipts in trace._scan(reducer, through):
        own = tuple(receipt for account, receipt in receipts if account == pid)
        cut = None
        if seq == target:
            cut = reducer.cut()
            target = next(wanted, None)
        if cut is not None or own:
            yield cut, own
    _require(target is None and reducer.cut() == trace._head_cut, "fused final fee state/cuts differ")
    trace._check_snapshot()

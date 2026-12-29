"""Independent ordered carry-fee audit over a verified, fixed V14 read snapshot.

Operator-only trace; private projection authenticates the actual own token.
No existing API, score, market execution, or fee calculator is changed.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Self, cast

from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY
from marketworld.market.journal_digest import journal_entry_record
from marketworld.participants.service import RunManager
from marketworld.runs.checkpoint import config_fingerprint
from marketworld.runs.experiment import ExperimentRun, FeeBoundExperimentConfig, FeeExecutionBinding
from marketworld.storage.fee_execution_init import PreparedFeeExecution
from marketworld.storage.hybrid_recovery import _HybridReadStore
from marketworld.storage.sqlite import StorageError
from marketworld.storage.v10_init import InitManifest
from marketworld.storage.wire_schema import TRADES

FEE_DENOMINATOR = 10000
PROVENANCE = "verified-durable-ordered-reconstruction-v2"
_TRADE_KEYS = tuple(name for name, _ in TRADES)


def _require(condition: bool, detail: str) -> None:
    if not condition:
        raise StorageError(detail)


def _canonical(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _number(value: Any, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise StorageError("invalid integer settlement field")
    return cast(int, value)


def _identifier(value: Any) -> str:
    if type(value) is not str or not value:
        raise StorageError("invalid settlement identifier")
    return cast(str, value)


def _hash_bytes(value: Any) -> bytes:
    if type(value) is not bytes or len(value) != 32:
        raise StorageError("invalid durable hash")
    return cast(bytes, value)


def project_carry_fee(notional_minor: int, fee_bps: int, remainder: int) -> tuple[int, int]:
    """Independent pure arithmetic; callers retain hypothetical remainder locally."""
    n = _number(notional_minor)
    rate = _number(fee_bps)
    old = _number(remainder)
    _require(rate <= FEE_DENOMINATOR and old < FEE_DENOMINATOR, "invalid fee or remainder")
    return divmod(old + n * rate, FEE_DENOMINATOR)


def _positions(values: Mapping[str, int]) -> tuple[tuple[str, int], ...]:
    return tuple((p, q) for p, q in sorted(values.items()) if q)


@dataclass(frozen=True, slots=True)
class FeeAccountStateV2:
    account_id: str
    cash_minor: int
    positions: tuple[tuple[str, int], ...]
    fee_remainder: int
    cumulative_paid_fee_minor: int
    cumulative_turnover_minor: int
    reserved_cash_minor: int
    reserved_positions: tuple[tuple[str, int], ...]


@dataclass(frozen=True, slots=True)
class FeeSettlementCutV2:
    sequence: int
    event_hash_sha256: str
    tick: int
    fee_execution_binding: FeeExecutionBinding
    bound_config_fingerprint: str
    fee_policy: str
    fee_bps: int
    fee_denominator: int
    accounts: tuple[FeeAccountStateV2, ...]
    system_fee_revenue_minor: int
    journal_sha256: str
    journal_entries: int
    trade_count: int
    last_settlement_cursor: tuple[int, int] | None
    independent_fee_state_sha256: str
    state_sha256: str


@dataclass(frozen=True, slots=True)
class FeeTraceIdentityV2:
    run_id: str
    fee_execution_binding: FeeExecutionBinding
    bound_config_fingerprint: str
    actual_source_sha256: str
    economic_plan_sha256: str
    fee_policy: str
    fee_bps: int
    fee_denominator: int
    verified_head_sequence: int
    verified_head_sha256: str


@dataclass(frozen=True, slots=True)
class FeeReceiptV2:
    sequence: int
    trade_index: int
    trade_id: str
    instrument_id: str
    order_id: str
    side: str
    price_ticks: int
    quantity: int
    executed_at: int
    notional_minor: int
    paid_fee_minor: int
    remainder_before: int
    remainder_after: int
    passive: bool


@dataclass(frozen=True, slots=True)
class PrivateFeePageV2:
    run_id: str
    fee_execution_binding: FeeExecutionBinding
    fee_policy: str
    fee_bps: int
    fee_denominator: int
    settlement_provenance: str
    snapshot_head_sequence: int
    snapshot_head_sha256: str
    through_sequence: int
    receipts: tuple[FeeReceiptV2, ...]
    next_sequence: int
    next_trade_index: int
    has_more: bool


@dataclass(slots=True)
class _Account:
    cash: int
    positions: dict[str, int]
    carry: int = 0
    fees: int = 0
    turnover: int = 0
    reserved_cash: int = 0
    reserved_positions: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class _Order:
    participant: str
    symbol: str
    side: str
    price: int
    remaining: int


class _JournalHash:
    """Independent canonical journal hashing; no ledger fee function called."""

    def __init__(self) -> None:
        self.digest = hashlib.sha256(b"marketworld-ledger-journal-v1\x00[")
        self.count = 0

    def add_record(self, record: Mapping[str, object]) -> None:
        if self.count:
            self.digest.update(b",")
        self.digest.update(_canonical(record))
        self.count += 1

    def add(self, reason: str, ref: str, postings: Iterable[tuple[str, str, int]]) -> None:
        self.add_record(
            {
                "entry_id": f"J{self.count + 1:012d}",
                "reason": reason,
                "reference_id": ref,
                "postings": [{"account_id": a, "asset": s, "delta": d} for a, s, d in postings],
            }
        )

    def hexdigest(self) -> str:
        result = self.digest.copy()
        result.update(b"]")
        return result.hexdigest()


class _Reducer:
    """Independent mutable scan accumulator; immutable cuts are the outputs."""

    def __init__(self, genesis: InitManifest, config: FeeBoundExperimentConfig):
        _require(
            type(config) is FeeBoundExperimentConfig
            and config.fee_policy == ACCOUNT_CARRY_FEE_POLICY,
            "ordered fee trace requires committed carry config",
        )
        self.config = config
        self.symbols = {i.instrument_id for i in genesis.instruments}
        self.specs = {i.instrument_id: i for i in genesis.instruments}
        self.opening = {p.participant_id: p for p in genesis.participants}
        _require(
            len(self.opening) == len(genesis.participants)
            and len(self.specs) == len(genesis.instruments),
            "duplicate committed opening identity",
        )
        self.accounts: dict[str, _Account] = {}
        self.orders: dict[str, _Order] = {}
        self.seen_orders: set[str] = set()
        self.seen_actions: set[tuple[str, str]] = set()
        self.seen_trades: set[str] = set()
        self.system_fees = 0
        self.trade_count = 0
        self.last_settlement_cursor: tuple[int, int] | None = None
        self.sequence = 0
        self.previous: bytes | None = None
        self.tick = 0
        self.started = False
        self.status = "created"
        self.journal = _JournalHash()
        self.total_cash = 0
        self.total_positions = dict.fromkeys(self.symbols, 0)

    def _reserve_unit(self, price: int) -> int:
        # Independent integer worst case; never asks current engine remainder.
        return price + (price * self.config.fee_bps + FEE_DENOMINATOR - 1) // FEE_DENOMINATOR

    def _check_account(self, a: _Account) -> None:
        _require(
            0 <= a.carry < FEE_DENOMINATOR
            and a.fees >= 0
            and 0 <= a.reserved_cash <= a.cash
            and divmod(a.turnover * self.config.fee_bps, FEE_DENOMINATOR) == (a.fees, a.carry),
            "invalid settled/reserved cash or carry",
        )
        _require(
            all(v >= 0 for v in a.positions.values())
            and all(0 <= q <= a.positions.get(s, 0) for s, q in a.reserved_positions.items()),
            "invalid settled/reserved holdings",
        )

    def _register(self, payload: Mapping[str, Any]) -> None:
        pid = _identifier(payload.get("participant_id"))
        expected = self.opening.get(pid)
        _require(
            not self.started
            and expected is not None
            and pid not in self.accounts
            and not pid.startswith("SYSTEM:"),
            "invalid duplicate opening account",
        )
        assert expected is not None
        cash = _number(payload.get("initial_cash_minor"))
        positions = payload.get("initial_positions")
        _require(
            type(positions) is dict
            and _canonical(positions) == _canonical(expected.positions)
            and cash == expected.cash_minor
            and payload.get("scopes") == expected.scopes,
            "opening balances/scopes differ",
        )
        pos = {s: _number(q) for s, q in positions.items()}
        _require(pos.keys() <= self.symbols, "unknown opening instrument")
        self.accounts[pid] = _Account(cash, pos)
        self.total_cash += cash
        postings = []
        if cash:
            postings.extend([(pid, "CASH", cash), ("SYSTEM:ISSUANCE", "CASH", -cash)])
        for sym, q in sorted(pos.items()):
            self.total_positions[sym] += q
            if q:
                postings.extend(
                    [(pid, "POSITION:" + sym, q), ("SYSTEM:ISSUANCE", "POSITION:" + sym, -q)]
                )
        if postings:
            self.journal.add("account_opening", pid, postings)

    def _submit(self, pid: str, payload: Mapping[str, Any]) -> str:
        oid = _identifier(payload.get("order_id"))
        symbol = _identifier(payload.get("instrument_id"))
        side = payload.get("side")
        price = _number(payload.get("price_ticks"), 1)
        qty = _number(payload.get("quantity"), 1)
        _require(
            oid not in self.seen_orders and symbol in self.specs and side in ("buy", "sell"),
            "accepted order duplicate or invalid instrument/side",
        )
        spec = self.specs[symbol]
        _require(
            spec.lot_size == 1 and spec.min_price_ticks <= price <= spec.max_price_ticks,
            "accepted order outside unit lot/price band",
        )
        acct = self.accounts[pid]
        if side == "buy":
            acct.reserved_cash += qty * self._reserve_unit(price)
        else:
            acct.reserved_positions[symbol] = acct.reserved_positions.get(symbol, 0) + qty
        self._check_account(acct)
        self.seen_orders.add(oid)
        self.orders[oid] = _Order(pid, symbol, side, price, qty)
        return oid

    def _cancel(self, pid: str, oid: str) -> None:
        o = self.orders.get(oid)
        _require(
            o is not None and o.participant == pid, "accepted cancellation has no owned open order"
        )
        assert o is not None
        acct = self.accounts[pid]
        if o.side == "buy":
            acct.reserved_cash -= o.remaining * self._reserve_unit(o.price)
        else:
            acct.reserved_positions[o.symbol] -= o.remaining
        del self.orders[oid]
        self._check_account(acct)

    def _trade(
        self, raw: Mapping[str, Any], trade_index: int, current_order: str, active_pid: str
    ) -> tuple[tuple[str, FeeReceiptV2], tuple[str, FeeReceiptV2]]:
        tid = _identifier(raw["trade_id"])
        symbol = _identifier(raw["instrument_id"])
        buyer = _identifier(raw["buyer_id"])
        seller = _identifier(raw["seller_id"])
        bid = _identifier(raw["buy_order_id"])
        ask = _identifier(raw["sell_order_id"])
        price = _number(raw["price_ticks"], 1)
        qty = _number(raw["quantity"], 1)
        _require(
            tid not in self.seen_trades
            and buyer != seller
            and buyer in self.accounts
            and seller in self.accounts,
            "duplicate or invalid counterparties",
        )
        _require(
            _number(raw["executed_at"]) == self.tick and current_order in (bid, ask) and bid != ask,
            "trade not attached to triggering durable accepted order",
        )
        bo = self.orders.get(bid)
        so = self.orders.get(ask)
        _require(bo is not None and so is not None, "trade references missing/canceled order")
        assert bo is not None and so is not None
        _require(
            bo.side == "buy"
            and so.side == "sell"
            and bo.participant == buyer
            and so.participant == seller
            and bo.symbol == so.symbol == symbol
            and so.price <= price <= bo.price
            and qty <= min(bo.remaining, so.remaining),
            "trade violates order owner, side, instrument, quantity or price",
        )
        _require(
            (bid == current_order and buyer == active_pid)
            or (ask == current_order and seller == active_pid),
            "trade active participant does not own triggering order",
        )
        _require(
            price == (so.price if bid == current_order else bo.price),
            "trade price does not match passive order",
        )
        b = self.accounts[buyer]
        s = self.accounts[seller]
        n = qty * price
        rb = b.carry
        rs = s.carry
        # Independent account-wide state. Both legs start from their own previous remainder.
        fb, b.carry = project_carry_fee(n, self.config.fee_bps, rb)
        fs, s.carry = project_carry_fee(n, self.config.fee_bps, rs)
        reserve_release = qty * self._reserve_unit(bo.price)
        _require(n + fb <= reserve_release, "paid debit exceeds independent worst-case reserve")
        b.cash -= n + fb
        s.cash += n - fs
        b.fees += fb
        s.fees += fs
        b.turnover += n
        s.turnover += n
        self.system_fees += fb + fs
        b.positions[symbol] = b.positions.get(symbol, 0) + qty
        s.positions[symbol] = s.positions.get(symbol, 0) - qty
        b.reserved_cash -= reserve_release
        s.reserved_positions[symbol] -= qty
        bo.remaining -= qty
        so.remaining -= qty
        if not bo.remaining:
            del self.orders[bid]
        if not so.remaining:
            del self.orders[ask]
        self._check_account(b)
        self._check_account(s)
        self.journal.add(
            "trade_settlement",
            tid,
            [
                (buyer, "CASH", -(n + fb)),
                (seller, "CASH", n - fs),
                ("SYSTEM:FEES", "CASH", fb + fs),
                (buyer, "POSITION:" + symbol, qty),
                (seller, "POSITION:" + symbol, -qty),
            ],
        )
        self.seen_trades.add(tid)
        self.trade_count += 1
        self.last_settlement_cursor = (self.sequence, trade_index)

        def receipt(oid, side, fee, old, new):
            return FeeReceiptV2(
                self.sequence,
                trade_index,
                tid,
                symbol,
                oid,
                side,
                price,
                qty,
                self.tick,
                n,
                fee,
                old,
                new,
                oid != current_order,
            )

        return (buyer, receipt(bid, "buy", fb, rb, b.carry)), (
            seller,
            receipt(ask, "sell", fs, rs, s.carry),
        )

    def apply(
        self, event: Mapping[str, Any], normalized: Iterator[tuple[Any, ...]]
    ) -> Iterator[tuple[str, FeeReceiptV2]]:
        seq = _number(event["sequence"], 1)
        tick = _number(event["tick"])
        eh = _hash_bytes(event["event_hash"])
        _require(
            seq == self.sequence + 1
            and tick >= self.tick
            and event.get("previous_hash") == self.previous,
            "duplicate, unordered or wrong predecessor event",
        )
        self.sequence = seq
        self.previous = eh
        self.tick = tick
        kind = event["event_type"]
        payload = event["payload"]
        trades = event["trades"]
        _require(
            type(payload) is dict and isinstance(trades, (tuple, list)),
            "invalid durable event data",
        )
        if kind == "run_created":
            _require(
                seq == 1
                and tick == 0
                and RunManager._matches_config_payload(self.config, payload)
                and not trades,
                "wrong committed creation",
            )
        elif kind == "participant_registered":
            _require(tick == 0 and not trades, "late opening registration")
            self._register(payload)
        elif kind == "start":
            _require(
                not self.started
                and tick == 0
                and set(self.accounts) == set(self.opening)
                and not trades
                and event.get("response") == {"status": "running"}
                and not payload,
                "wrong opening start",
            )
            self.started = True
            self.status = "running"
        elif kind in ("submit_order", "cancel_order"):
            pid = _identifier(event["participant_id"])
            aid = _identifier(event["action_id"])
            accepted = event["accepted"]
            key = (pid, aid)
            _require(
                self.started
                and pid in self.accounts
                and key not in self.seen_actions
                and type(accepted) is bool
                and payload.get("action_type") == kind
                and event.get("request_hash") == RunManager._request_fingerprint(payload),
                "invalid/duplicate durable action",
            )
            _require(
                "market:trade" in self.opening[pid].scopes,
                "action not authorized by committed opening scope",
            )
            self.seen_actions.add(key)
            if not accepted:
                _require(not trades, "rejected order generated settlement")
            elif kind == "cancel_order":
                _require(
                    not trades and self.status == "running",
                    "cancel generated settlement or not running",
                )
                self._cancel(pid, _identifier(payload.get("order_id")))
            else:
                _require(self.status == "running", "accepted submit outside running state")
                oid = self._submit(pid, payload)
                for idx, trade in enumerate(trades):
                    _require(
                        type(trade) is dict and set(trade) == set(_TRADE_KEYS[3:]),
                        "invalid durable trade shape",
                    )
                    try:
                        actual = next(normalized)
                    except StopIteration as exc:
                        raise StorageError("missing normalized durable trade row") from exc
                    _require(
                        len(actual) == len(_TRADE_KEYS)
                        and _canonical(dict(zip(_TRADE_KEYS, actual, strict=True)))
                        == _canonical(
                            {
                                "run_id": self.config.run_id,
                                "sequence": seq,
                                "trade_index": idx,
                                **trade,
                            }
                        ),
                        "normalized durable sequence/trade-index or row differs",
                    )
                    yield from self._trade(trade, idx, oid, pid)
        elif kind in (
            "scenario_event_scheduled",
            "advance",
            "checkpoint_created",
            "pause",
            "resume",
            "failure",
        ):
            _require(not trades, "non-action lifecycle event generated settlement")
            response = event.get("response")
            if kind in ("advance", "pause", "resume", "failure"):
                _require(
                    isinstance(response, dict)
                    and response.get("status") in ("running", "paused", "completed", "failed"),
                    "invalid lifecycle status",
                )
                self.status = response["status"]
        else:
            raise StorageError("unsupported durable settlement event type")

    def cut(self) -> FeeSettlementCutV2:
        _require(
            self.started and self.previous is not None, "settlement cut before committed start"
        )
        assert self.previous is not None
        states = tuple(
            FeeAccountStateV2(
                pid,
                a.cash,
                _positions(a.positions),
                a.carry,
                a.fees,
                a.turnover,
                a.reserved_cash,
                _positions(a.reserved_positions),
            )
            for pid, a in sorted(self.accounts.items())
        )
        for a in self.accounts.values():
            self._check_account(a)
        _require(
            sum(a.cash_minor for a in states) + self.system_fees == self.total_cash
            and sum(a.cumulative_paid_fee_minor for a in states) == self.system_fees,
            "cash/fee conservation mismatch",
        )
        holdings = dict.fromkeys(self.symbols, 0)
        for a in states:
            for symbol, qty in a.positions:
                holdings[symbol] += qty
        _require(holdings == self.total_positions, "aggregate holdings conservation mismatch")
        binding = self.config.fee_execution_binding
        event_hash = self.previous.hex()
        journal_hash = self.journal.hexdigest()
        fp = config_fingerprint(self.config)
        fee_state = {
            "fee_execution_binding": binding.record(),
            "fee_policy": self.config.fee_policy,
            "fee_bps": self.config.fee_bps,
            "current_tick": self.tick,
            "system_fee_revenue_minor": self.system_fees,
            "account_remainders": [[a.account_id, a.fee_remainder] for a in states],
        }
        # Same wire digest format as bound replay snapshot, independently reconstructed.
        fee_state_sha = hashlib.sha256(
            json.dumps(fee_state, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest()
        record = {
            "sequence": self.sequence,
            "tick": self.tick,
            "event_hash_sha256": event_hash,
            "fee_execution_binding": binding.record(),
            "bound_config_fingerprint": fp,
            "fee_policy": self.config.fee_policy,
            "fee_bps": self.config.fee_bps,
            "fee_denominator": FEE_DENOMINATOR,
            "accounts": [
                [
                    a.account_id,
                    a.cash_minor,
                    a.positions,
                    a.fee_remainder,
                    a.cumulative_paid_fee_minor,
                    a.cumulative_turnover_minor,
                    a.reserved_cash_minor,
                    a.reserved_positions,
                ]
                for a in states
            ],
            "system_fee_revenue_minor": self.system_fees,
            "journal_sha256": journal_hash,
            "journal_entries": self.journal.count,
            "trade_count": self.trade_count,
            "last_settlement_cursor": self.last_settlement_cursor,
            "independent_fee_state_sha256": fee_state_sha,
        }
        return FeeSettlementCutV2(
            self.sequence,
            event_hash,
            self.tick,
            binding,
            fp,
            self.config.fee_policy,
            self.config.fee_bps,
            FEE_DENOMINATOR,
            states,
            self.system_fees,
            journal_hash,
            self.journal.count,
            self.trade_count,
            self.last_settlement_cursor,
            fee_state_sha,
            _digest(record),
        )

    def reconcile(self, recovered: ExperimentRun, cut: FeeSettlementCutV2) -> None:
        """Post-check only: never source independent remainder from current ledger."""
        _require(
            recovered.config == self.config
            and recovered.current_tick == cut.tick
            and recovered.status.value == self.status,
            "recovered state identity/tick/status differs",
        )
        for account in cut.accounts:
            actual = recovered.account(account.account_id)
            _require(
                (
                    actual.cash_minor,
                    _positions(actual.positions),
                    actual.fee_remainder,
                    actual.reserved_cash_minor,
                    _positions(actual.reserved_positions),
                )
                == (
                    account.cash_minor,
                    account.positions,
                    account.fee_remainder,
                    account.reserved_cash_minor,
                    account.reserved_positions,
                ),
                "actual cash/holdings/reserve/remainder differs from independent settlement",
            )
        _require(
            recovered._market.fee_revenue_minor == cut.system_fee_revenue_minor,
            "actual SYSTEM:FEES differs",
        )
        issuance = recovered.account("SYSTEM:ISSUANCE")
        fee_account = recovered.account("SYSTEM:FEES")
        _require(
            issuance.cash_minor == -self.total_cash
            and _positions(issuance.positions)
            == _positions({s: -q for s, q in self.total_positions.items()})
            and issuance.fee_remainder == 0
            and fee_account.fee_remainder == 0
            and not any(fee_account.positions.values()),
            "system issuance or fee account differs",
        )
        reservations = {
            o.order_id: (
                o.participant_id,
                o.instrument_id,
                o.side.value,
                o.limit_price_ticks,
                o.remaining_quantity,
                o.cash_reserved_minor,
            )
            for o in recovered._market._exchange._ledger.iter_reservations()
        }
        expected = {
            oid: (
                o.participant,
                o.symbol,
                o.side,
                o.price,
                o.remaining,
                o.remaining * self._reserve_unit(o.price) if o.side == "buy" else 0,
            )
            for oid, o in self.orders.items()
        }
        _require(
            reservations == expected,
            "actual open order reservations differ from independent reconstruction",
        )
        journal = _JournalHash()
        for actual in recovered._market._exchange._ledger._journal:  # lazy compact entries
            journal.add_record(journal_entry_record(actual))
        _require(
            journal.count == cut.journal_entries and journal.hexdigest() == cut.journal_sha256,
            "actual reconstructed journal fee postings differ",
        )


def _reuse_file_identity(database: Path) -> tuple[Path, int, int, int, int]:
    """Private immutable-file check for explicitly shared live trace instance."""
    path = database.resolve(strict=True)
    stat = path.stat()
    if not path.is_file() or stat.st_ino <= 0 or stat.st_size <= 0:
        raise ValueError("shared fee replay requires identifiable regular sealed DB")
    return path, stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


class FeeSettlementTraceV2:
    """One fixed, chain-verified read-only snapshot; operator-only cut provider.

    `private_fee_receipts` authenticates real bearer token against the same
    snapshot and returns own records only. Not mounted on any current API.
    Use on sealed/stable offline snapshot, not a long-lived live writer cursor.
    """

    def __init__(
        self, database: Path, context: PreparedFeeExecution, *,
        reusable_snapshot: bool = False,
    ):
        if type(reusable_snapshot) is not bool:
            raise ValueError("exact optional shared snapshot flag required")
        if type(context) is not PreparedFeeExecution:
            raise ValueError("verified immutable execution context required")
        self._context = context
        self._reusable_file_identity = _reuse_file_identity(database) if reusable_snapshot else None
        self._genesis = context.genesis()
        self._config = context.config
        self._store = _HybridReadStore(database)
        self._closed = False
        try:
            _require(
                self._store._connection.in_transaction
                and self._store._connection.execute("PRAGMA query_only").fetchone()[0] == 1
                and self._store._connection.execute("PRAGMA user_version").fetchone()[0] == 14,
                "fee trace requires fixed read-only V14 snapshot",
            )
            self.start_sequence = context.verify_store_opening(self._store)
            _require(
                self._store.verify_hash_chain(self._config.run_id),
                "fee trace hash chain validation failed",
            )
            head_sequence = self._store.timeline_head_sequence(self._config.run_id)
            head = self._store.timeline_record(
                self._config.run_id, head_sequence, include_trades=False
            )
            if head is None:
                raise StorageError("missing fee trace head")
            self._identity = FeeTraceIdentityV2(
                self._config.run_id,
                self._config.fee_execution_binding,
                config_fingerprint(self._config),
                context.expected_actual_source_sha256,
                context.expected_economic_plan_sha256,
                self._config.fee_policy,
                self._config.fee_bps,
                FEE_DENOMINATOR,
                head_sequence,
                _hash_bytes(head["event_hash"]).hex(),
            )
            reducer = _Reducer(self._genesis, self._config)
            for _event, _receipts in self._scan(reducer, self.head_sequence):
                pass
            self._head_cut = reducer.cut()
            _require(
                self._head_cut.event_hash_sha256 == self.head_sha256, "fee trace scan head changed"
            )
            # Independent computation completed first; then compare against
            # actual normal engine recovery/journal strictly as a postcondition.
            recovered = RunManager(self._store).get_run(self._config.run_id)
            reducer.reconcile(recovered, self._head_cut)
            self._check_snapshot()
            if reusable_snapshot:
                self.require_reusable_snapshot(database, context)
        except BaseException:
            self.close()
            raise

    def require_reusable_snapshot(
        self, database: Path, context: PreparedFeeExecution,
    ) -> Self:
        """Only an explicitly reusable, still-open verified exact source snapshot."""
        if (
            self._reusable_file_identity is None or type(context) is not PreparedFeeExecution
            or self._context != context or self._config != context.config
            or _reuse_file_identity(database) != self._reusable_file_identity
        ):
            raise ValueError("shared fee snapshot DB or exact context differs")
        self._check_snapshot()
        return self

    @property
    def identity(self) -> FeeTraceIdentityV2:
        return self._identity

    @property
    def head_sequence(self) -> int:
        return self._identity.verified_head_sequence

    @property
    def head_sha256(self) -> str:
        return self._identity.verified_head_sha256

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def close(self) -> None:
        if not self._closed:
            self._store.close()
            self._closed = True

    def _check_snapshot(self) -> None:
        _require(
            not self._closed
            and self._store._connection.in_transaction
            and self._store._connection.execute("PRAGMA query_only").fetchone()[0] == 1,
            "fee trace snapshot closed or no longer read-only",
        )
        head = self._store.timeline_record(
            self._config.run_id, self.head_sequence, include_trades=False
        )
        _require(
            self._store.timeline_head_sequence(self._config.run_id) == self.head_sequence
            and head is not None
            and _hash_bytes(head["event_hash"]).hex() == self.head_sha256,
            "fee trace fixed head changed",
        )

    def _scan(
        self, reducer: _Reducer, through: int
    ) -> Iterator[tuple[int, tuple[tuple[str, FeeReceiptV2], ...]]]:
        normalized = iter(
            self._store.iter_checkpoint_journal_trade_rows(self._config.run_id, through)
        )
        for event in self._store.iter_timeline(self._config.run_id, include_trades=True):
            if _number(event["sequence"], 1) > through:
                break
            receipts = tuple(reducer.apply(event, normalized))
            yield reducer.sequence, receipts
        _require(reducer.sequence == through, "settlement scan omitted durable sequence")
        _require(next(normalized, None) is None, "extra normalized durable trade row")

    def cut_at(self, sequence: int) -> FeeSettlementCutV2:
        """Privileged operator cut at inclusive committed event sequence."""
        return tuple(self.iter_cuts((sequence,)))[0]

    def iter_cuts(self, sequences: Iterable[int]) -> Iterator[FeeSettlementCutV2]:
        """Privileged requested increasing event cuts with one genesis scan."""
        self._check_snapshot()
        requested = tuple(sequences)
        if not requested:
            return
        _require(
            all(
                type(s) is int and self.start_sequence <= s <= self.head_sequence for s in requested
            )
            and tuple(sorted(set(requested))) == requested,
            "invalid, duplicate or unordered cuts",
        )
        if requested == (self.head_sequence,):
            yield self._head_cut
            return
        wanted = iter(requested)
        target = next(wanted, None)
        reducer = _Reducer(self._genesis, self._config)
        for seq, _ in self._scan(reducer, requested[-1]):
            if seq == target:
                yield reducer.cut()
                target = next(wanted, None)
        _require(target is None, "missing requested cut")
        self._check_snapshot()

    def private_fee_receipts(
        self,
        token: str,
        *,
        sequence: int = 1,
        trade_index: int = 0,
        limit: int = 128,
        through_sequence: int | None = None,
        expected_snapshot_head_sha256: str | None = None,
    ) -> PrivateFeePageV2:
        """Own actual paid fee reconstruction only; inclusive durable trade cursor."""
        self._check_snapshot()
        if type(token) is not str or not token or not token.isascii() or len(token) > 128:
            raise PermissionError("invalid participant token")
        token_digest = hashlib.sha256(token.encode()).digest()
        row = self._store.participant_by_token_hash(token_digest)
        if (
            row is None
            or row["token_hash"] != token_digest
            or row["run_id"] != self._config.run_id
            or not isinstance(row["scopes"], list)
            or RunManager.OBSERVATION_SCOPE not in row["scopes"]
        ):
            raise PermissionError("own observation scope required")
        pid = _identifier(row["participant_id"])
        _require(
            pid in {p.participant_id for p in self._genesis.participants}, "invalid own account"
        )
        through = self.head_sequence if through_sequence is None else through_sequence
        if sequence != 1 or trade_index != 0:
            _require(
                through_sequence is not None and expected_snapshot_head_sha256 == self.head_sha256,
                "continuation requires exact snapshot head and through sequence",
            )
        elif expected_snapshot_head_sha256 is not None:
            _require(
                expected_snapshot_head_sha256 == self.head_sha256, "fee page snapshot head mismatch"
            )
        _require(
            type(through) is int
            and self.start_sequence <= through <= self.head_sequence
            and type(sequence) is int
            and 1 <= sequence <= through + 1
            and type(trade_index) is int
            and trade_index >= 0
            and type(limit) is int
            and 1 <= limit <= 256,
            "invalid fee page cursor/budget",
        )
        if trade_index:
            event = self._store.timeline_record(self._config.run_id, sequence, include_trades=True)
            _require(
                sequence <= through
                and event is not None
                and isinstance(event["trades"], (tuple, list))
                and trade_index < len(event["trades"]),
                "invalid trade-index cursor",
            )
        selected = []
        reducer = _Reducer(self._genesis, self._config)
        for _, receipts in self._scan(reducer, through):
            for account, receipt in receipts:
                if (
                    account == pid
                    and (receipt.sequence, receipt.trade_index) >= (sequence, trade_index)
                    and len(selected) <= limit
                ):
                    selected.append(receipt)
        self._check_snapshot()
        has_more = len(selected) > limit
        if has_more:
            next_sequence, next_index = selected[-1].sequence, selected[-1].trade_index
        else:
            next_sequence, next_index = through + 1, 0
        return PrivateFeePageV2(
            self._config.run_id,
            self._config.fee_execution_binding,
            self._config.fee_policy,
            self._config.fee_bps,
            FEE_DENOMINATOR,
            PROVENANCE,
            self.head_sequence,
            self.head_sha256,
            through,
            tuple(selected[:limit]),
            next_sequence,
            next_index,
            has_more,
        )

"""Versioned, JSON-only experiment state snapshots.

Checkpoints deliberately avoid pickle. They capture only registered scenario
events, validate accounting and order-book invariants on restore, and reject
opaque callback events that cannot be reconstructed deterministically.
"""

from __future__ import annotations

import importlib
import json
import struct
import zlib
from collections import defaultdict
from collections.abc import Iterable, Iterator
from hashlib import sha256
from heapq import heapify
from io import BytesIO
from operator import itemgetter
from random import Random
from typing import Any, cast

from marketworld.evaluation.metrics import EquityPoint
from marketworld.market.accounting import (
    AccountState,
    JournalEntry,
    JournalPosting,
    OrderReservation,
    PortfolioLedger,
    _CompactJournal,
)
from marketworld.market.compact_book import CompactOrderBook
from marketworld.market.compact_ledger import CompactLedger
from marketworld.market.exchange import Exchange
from marketworld.market.fee_policy import (
    ACCOUNT_CARRY_FEE_POLICY, FEE_DENOMINATOR, LEGACY_FEE_POLICY,
    account_carry_charge, unit_lot_buy_reserve,
)
from marketworld.market.journal_digest import JournalDigest as _JournalDigest
from marketworld.market.journal_digest import journal_entry_record as _journal_entry_record
from marketworld.market.market import Market, _InstrumentState
from marketworld.market.models import Order, Side
from marketworld.market.order_book import OrderBook, _RestingOrder
from marketworld.runs.experiment import (
    EQUITY_SAMPLING_POLICY,
    EquitySample,
    ExperimentConfig,
    ExperimentRun,
    RunStatus,
    fee_execution_binding_record,
)
from marketworld.scenarios.events import ScenarioEvent, ScenarioEventRegistry
from marketworld.scenarios.randomness import SeededRandomStreams
from marketworld.simulation.kernel import ScheduledEvent, SimulationKernel
from marketworld.storage.stage_profile import profile_stage

CHECKPOINT_SCHEMA_VERSION = 1
ACCOUNT_CARRY_CHECKPOINT_SCHEMA_VERSION = 2
DEFAULT_CHECKPOINT_INTERVAL_EVENTS = 1_000
DEFAULT_CHECKPOINT_LAYOUT = "default"
RESERVATION_HISTORY_CHECKPOINT_COMPRESSION = "lab-reservation-history-v1"
RESERVATION_HISTORY_CHECKPOINT_MAGIC = b"MWIDX03\x00"
EQUITY_HISTORY_CHECKPOINT_COMPRESSION = "lab-equity-history-v1"
EQUITY_HISTORY_CHECKPOINT_MAGIC = b"MWEQCP1\x00"
CHECKPOINT_COMPRESSION = "zlib-json-v1"
ZSTD_CHECKPOINT_COMPRESSION = "zstd-json-v1"
DEFAULT_ZSTD_CHECKPOINT_LEVEL = 3
SUPPORTED_CHECKPOINT_LAYOUTS = frozenset({
    DEFAULT_CHECKPOINT_LAYOUT,
    RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
})
SUPPORTED_CHECKPOINT_COMPRESSIONS = frozenset({
    CHECKPOINT_COMPRESSION,
    ZSTD_CHECKPOINT_COMPRESSION,
    RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
    EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
})
_ZSTD_CHECKPOINT_MAGIC = b"MWCPZ1\x00\x00"
_ZSTD_CHECKPOINT_HEADER = struct.Struct(">8sI")
MAX_CHECKPOINT_BYTES = 64 * 1024 * 1024


class CheckpointError(ValueError):
    """A checkpoint is unsupported, malformed, or violates a domain invariant."""


class CheckpointSizeBudgetError(CheckpointError):
    """A checkpoint cannot be taken because its payload exceeds the size budget."""


def _integer(value: object, field: str, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise CheckpointError(f"{field} must be an integer")
    if minimum is not None and value < minimum:
        raise CheckpointError(f"{field} must be at least {minimum}")
    return value


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise CheckpointError(f"{field} must be a non-empty string")
    return value


def _mapping(value: object, field: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise CheckpointError(f"{field} must be an object")
    # Called several times per live order. Avoid a generator per record.
    for key in value:
        if not isinstance(key, str):
            raise CheckpointError(f"{field} must be an object")
    return cast(dict[str, object], value)


def _sequence(value: object, field: str) -> list[object]:
    if not isinstance(value, list):
        raise CheckpointError(f"{field} must be an array")
    return cast(list[object], value)


def _optional_integer(value: object, field: str) -> int | None:
    return None if value is None else _integer(value, field, 0)


def _config_record(config: ExperimentConfig) -> dict[str, object]:
    return {
        "run_id": config.run_id,
        "seed": config.seed,
        "duration_ticks": config.duration_ticks,
        "fee_bps": config.fee_bps,
        **({"fee_policy": config.fee_policy} if config.fee_policy != LEGACY_FEE_POLICY else {}),
        **fee_execution_binding_record(config),
        "equity_sample_interval_ticks": config.equity_sample_interval_ticks,
        "equity_sampling_policy": (
            EQUITY_SAMPLING_POLICY
            if config.equity_sample_interval_ticks is not None
            else None
        ),
        "instruments": [
            {
                "instrument_id": item.instrument_id,
                "name": item.name,
                "lot_size": item.lot_size,
                "min_price_ticks": item.min_price_ticks,
                "max_price_ticks": item.max_price_ticks,
                "initial_price_ticks": item.initial_price_ticks,
            }
            for item in config.instruments
        ],
    }


def config_fingerprint(config: ExperimentConfig) -> str:
    encoded = json.dumps(
        _config_record(config), sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return sha256(encoded).hexdigest()


def _order_record(order: Order) -> dict[str, object]:
    return {
        "order_id": order.order_id,
        "participant_id": order.participant_id,
        "instrument_id": order.instrument_id,
        "side": order.side.value,
        "price_ticks": order.price_ticks,
        "quantity": order.quantity,
        "submitted_at": order.submitted_at,
    }


def _order_fields(value: object) -> tuple[str, str, str, Side, int, int, int]:
    """Validate order fields once for both object and columnar restore."""
    data = _mapping(value, "order")
    try:
        return (
            _text(data["order_id"], "order.order_id"),
            _text(data["participant_id"], "order.participant_id"),
            _text(data["instrument_id"], "order.instrument_id"),
            Side(_text(data["side"], "order.side")),
            _integer(data["price_ticks"], "order.price_ticks", 1),
            _integer(data["quantity"], "order.quantity", 1),
            _integer(data["submitted_at"], "order.submitted_at", 0),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise CheckpointError("invalid order in checkpoint") from exc


def _account_record(account: AccountState, *, fee_policy: str = LEGACY_FEE_POLICY) -> dict[str, object]:
    return {
        "account_id": account.account_id,
        "cash_minor": account.cash_minor,
        **({"fee_remainder": account.fee_remainder} if fee_policy == ACCOUNT_CARRY_FEE_POLICY else {}),
        "positions": dict(sorted(account.positions.items())),
        "reserved_cash_minor": account.reserved_cash_minor,
        "reserved_positions": dict(sorted(account.reserved_positions.items())),
    }


def _journal_fingerprint(journal: Iterable[JournalEntry]) -> str:
    """Hash canonical journal JSON without retaining a second journal."""
    if isinstance(journal, _CompactJournal):
        return journal.fingerprint()
    digest = _JournalDigest()
    for entry in journal:
        digest.append(entry)
    return digest.hexdigest()


def _ledger_record(
    ledger: PortfolioLedger, *, include_journal: bool = True
) -> dict[str, object]:
    record: dict[str, object] = {
        "fee_bps": ledger.fee_bps,
        **({"fee_policy": ledger.fee_policy} if ledger.fee_policy != LEGACY_FEE_POLICY else {}),
        "entry_sequence": ledger._entry_sequence,
        "accounts": [
            _account_record(ledger._accounts[key], fee_policy=ledger.fee_policy)
            for key in sorted(ledger._accounts)
        ],
        "reservations": [
            {
                "order_id": item.order_id,
                "participant_id": item.participant_id,
                "side": item.side.value,
                "instrument_id": item.instrument_id,
                "limit_price_ticks": item.limit_price_ticks,
                "remaining_quantity": item.remaining_quantity,
                "cash_reserved_minor": item.cash_reserved_minor,
            }
            for item in ledger.iter_reservations()
        ],
    }
    if include_journal:
        record["journal"] = [
            _journal_entry_record(entry) for entry in ledger._journal
        ]
    else:
        record["journal_externalized"] = True
        record["journal_digest"] = _journal_fingerprint(ledger._journal)
    return record


def _drain_records(values: list[object], consume: bool) -> Iterator[object]:
    """Iterate records, optionally releasing each decoded JSON record as it is used."""
    if consume:
        for index in range(len(values)):
            raw = values[index]
            values[index] = None
            yield raw
        values.clear()
    else:
        yield from values


def _unique_text_set(
    value: object, field: str, *, consume: bool = False
) -> set[str]:
    """Validate unique text identifiers without building an intermediate list."""
    result: set[str] = set()
    for raw in _drain_records(_sequence(value, field), consume):
        item = _text(raw, field)
        if item in result:
            raise CheckpointError(f"duplicate {field}")
        result.add(item)
    return result


def _drain_mapping(
    values: dict[str, object], consume: bool
) -> Iterator[tuple[str, object]]:
    """Iterate decoded mappings, optionally releasing each value as it is used."""
    if consume:
        while values:
            yield values.popitem()
    else:
        yield from values.items()


def _reconcile_carry_from_journal(
    accounts: dict[str, AccountState], journal: Iterable[JournalEntry], rate: int
) -> None:
    """Independently invert charged buyer cash to recover unique gross and carry.

    Normalized source rows reconstruct postings independently for durable restore.
    Full-journal checkpoints also reconcile exact account carry from the journal;
    a forged carry cannot hide under an otherwise balanced cash journal.
    """
    remainders: dict[str, int] = defaultdict(int)
    for entry in journal:
        if entry.reason == "account_opening":
            continue
        if entry.reason != "trade_settlement" or len(entry.postings) != 5:
            raise CheckpointError("invalid account-carry journal shape")
        buyer, seller, fees, buyer_pos, seller_pos = entry.postings
        if (
            buyer.account_id == seller.account_id
            or buyer.account_id.startswith("SYSTEM:")
            or seller.account_id.startswith("SYSTEM:")
            or buyer.asset != "CASH" or seller.asset != "CASH"
            or fees.account_id != "SYSTEM:FEES" or fees.asset != "CASH"
            or buyer.delta >= 0 or seller.delta < 0 or fees.delta < 0
            or buyer_pos.account_id != buyer.account_id
            or seller_pos.account_id != seller.account_id
            or not buyer_pos.asset.startswith("POSITION:")
            or seller_pos.asset != buyer_pos.asset
            or buyer_pos.delta <= 0 or seller_pos.delta != -buyer_pos.delta
        ):
            raise CheckpointError("invalid account-carry settlement postings")
        old = remainders[buyer.account_id]
        debit = -buyer.delta
        # D = floor(((10000+rate)*gross+old)/10000), strictly increasing
        # for integer gross, hence at most one actual gross can yield D.
        gross = ((debit + 1) * FEE_DENOMINATOR - 1 - old) // (FEE_DENOMINATOR + rate)
        if gross <= 0 or gross % buyer_pos.delta:
            raise CheckpointError("impossible account-carry gross")
        buyer_fee, buyer_rem = account_carry_charge(gross, rate, old)
        seller_fee, seller_rem = account_carry_charge(gross, rate, remainders[seller.account_id])
        if gross + buyer_fee != debit or gross - seller_fee != seller.delta or buyer_fee + seller_fee != fees.delta:
            raise CheckpointError("account-carry fee journal does not reconcile")
        remainders[buyer.account_id], remainders[seller.account_id] = buyer_rem, seller_rem
    for account_id, account in accounts.items():
        if account.fee_remainder != remainders.get(account_id, 0):
            raise CheckpointError(f"fee remainder does not reconcile for {account_id}")


def _restore_ledger(
    value: object,
    instrument_ids: set[str],
    *,
    consume: bool = False,
    journal_source: Iterable[JournalEntry] | None = None,
    compact: bool = False,
    fee_policy: str = LEGACY_FEE_POLICY,
) -> PortfolioLedger | CompactLedger:
    """Rebuild the ledger, optionally consuming decoded JSON to cap peak memory."""
    data = _mapping(value, "ledger")
    fee_bps = _integer(data.get("fee_bps"), "ledger.fee_bps", 0)
    if fee_bps > 10_000:
        raise CheckpointError("ledger.fee_bps exceeds 10000")
    if data.get("fee_policy", LEGACY_FEE_POLICY) != fee_policy or (
        fee_policy == LEGACY_FEE_POLICY and "fee_policy" in data
    ):
        raise CheckpointError("ledger fee policy does not match experiment configuration")
    ledger = (CompactLedger(fee_bps, fee_policy=fee_policy) if compact
              else PortfolioLedger(fee_bps, fee_policy=fee_policy))

    accounts_value = data.pop("accounts") if consume else data.get("accounts")
    accounts_raw = _sequence(accounts_value, "ledger.accounts")
    accounts: dict[str, AccountState] = {}
    for raw in _drain_records(accounts_raw, consume):
        item = _mapping(raw, "ledger account")
        account_id = _text(item.get("account_id"), "account.account_id")
        positions_value = (
            item.pop("positions") if consume else item.get("positions")
        )
        reserved_value = (
            item.pop("reserved_positions")
            if consume
            else item.get("reserved_positions")
        )
        positions_raw = _mapping(positions_value, "account.positions")
        reserved_raw = _mapping(reserved_value, "account.reserved_positions")
        positions = {
            _text(key, "position instrument"): _integer(amount, "position quantity")
            for key, amount in positions_raw.items()
        }
        account_reserved_positions = {
            _text(key, "reserved instrument"): _integer(
                amount, "reserved position quantity", 1
            )
            for key, amount in reserved_raw.items()
        }
        if consume:
            positions_raw.clear()
            reserved_raw.clear()
        if set(positions).difference(instrument_ids) or set(
            account_reserved_positions
        ).difference(instrument_ids):
            raise CheckpointError(f"account {account_id} contains an unknown instrument")
        if account_id in accounts:
            raise CheckpointError(f"duplicate account {account_id}")
        cash = _integer(item.get("cash_minor"), "account.cash_minor")
        account_reserved_cash = _integer(
            item.get("reserved_cash_minor"), "account.reserved_cash_minor", 0
        )
        if not account_id.startswith("SYSTEM:"):
            if cash < 0 or any(amount < 0 for amount in positions.values()):
                raise CheckpointError(f"participant account {account_id} has negative assets")
            if account_reserved_cash > cash or any(
                amount > positions.get(instrument_id, 0)
                for instrument_id, amount in account_reserved_positions.items()
            ):
                raise CheckpointError(f"account {account_id} over-reserves assets")
        elif account_reserved_cash or account_reserved_positions:
            raise CheckpointError("system accounts cannot hold reservations")
        if fee_policy == ACCOUNT_CARRY_FEE_POLICY:
            fee_remainder = _integer(item.get("fee_remainder"), "account.fee_remainder", 0)
            if fee_remainder >= FEE_DENOMINATOR or (account_id.startswith("SYSTEM:") and fee_remainder):
                raise CheckpointError("invalid account fee remainder")
        else:
            if "fee_remainder" in item:
                raise CheckpointError("unexpected fee carry in legacy checkpoint")
            fee_remainder = 0
        accounts[account_id] = AccountState(
            account_id, cash, positions, account_reserved_cash, account_reserved_positions,
            fee_remainder,
        )
        if consume:
            item.clear()
    if not {"SYSTEM:ISSUANCE", "SYSTEM:FEES"}.issubset(accounts):
        raise CheckpointError("ledger is missing required system accounts")

    reservations_value = (
        data.pop("reservations") if consume else data.get("reservations")
    )
    reservations_raw = _sequence(reservations_value, "ledger.reservations")
    reserved_cash: dict[str, int] = defaultdict(int)
    reserved_positions: dict[tuple[str, str], int] = defaultdict(int)
    if isinstance(ledger, CompactLedger):
        ledger._reserve_capacity(len(reservations_raw))
    for raw in _drain_records(reservations_raw, consume):
        item = _mapping(raw, "reservation")
        order_id = _text(item.get("order_id"), "reservation.order_id")
        participant_id = _text(item.get("participant_id"), "reservation.participant_id")
        instrument_id = _text(item.get("instrument_id"), "reservation.instrument_id")
        if participant_id not in accounts or participant_id.startswith("SYSTEM:"):
            raise CheckpointError(f"reservation {order_id} has an invalid owner")
        if instrument_id not in instrument_ids:
            raise CheckpointError(f"reservation {order_id} has an unknown instrument")
        try:
            side = Side(_text(item.get("side"), "reservation.side"))
        except ValueError as exc:
            raise CheckpointError(f"reservation {order_id} has an invalid side") from exc
        cash_reserved = _integer(
            item.get("cash_reserved_minor"), "reservation.cash_reserved_minor", 0
        )
        if side is Side.SELL and cash_reserved != 0:
            raise CheckpointError(f"sell reservation {order_id} cannot reserve cash")
        limit_price = _integer(item.get("limit_price_ticks"), "reservation.limit_price_ticks", 1)
        quantity = _integer(item.get("remaining_quantity"), "reservation.remaining_quantity", 1)
        if fee_policy == ACCOUNT_CARRY_FEE_POLICY and side is Side.BUY and (
            cash_reserved != unit_lot_buy_reserve(limit_price, quantity, fee_bps)
        ):
            raise CheckpointError("account-carry reservation does not cover remaining unit lots")
        if isinstance(ledger, CompactLedger):
            if not ledger._restore_reservation(
                order_id, participant_id, instrument_id, side, limit_price, quantity, cash_reserved,
            ):
                raise CheckpointError(f"duplicate reservation {order_id}")
        else:
            if order_id in ledger._reservations:
                raise CheckpointError(f"duplicate reservation {order_id}")
            ledger._reservations[order_id] = OrderReservation(
                order_id=order_id, participant_id=participant_id, side=side,
                instrument_id=instrument_id, limit_price_ticks=limit_price,
                remaining_quantity=quantity, cash_reserved_minor=cash_reserved,
            )
        if side is Side.BUY:
            reserved_cash[participant_id] += cash_reserved
        else:
            reserved_positions[(participant_id, instrument_id)] += quantity
        if consume:
            item.clear()

    journal = _CompactJournal()
    journal_balances: dict[tuple[str, str], int] = defaultdict(int)
    if data.get("journal_externalized") is True:
        if journal_source is None or "journal" in data:
            raise CheckpointError("externalized journal requires a durable reconstruction source")
        expected_journal_digest = _text(
            data.get("journal_digest"), "ledger.journal_digest"
        )
        journal_digest = _JournalDigest()
        # This measures lazy history-source iteration plus entry/posting
        # validation and compact-journal appends. Final digest acceptance and
        # account reconciliation occur after this loop and are outside the stage.
        with profile_stage("journal_source_apply"):
            for offset, entry in enumerate(journal_source):
                entry_index = offset + 1
                if not isinstance(entry, JournalEntry):
                    raise CheckpointError(
                        "journal reconstruction source returned an invalid entry"
                    )
                if entry.entry_id != f"J{entry_index:012d}":
                    raise CheckpointError("reconstructed journal sequence is not contiguous")
                if entry.reason not in {"account_opening", "trade_settlement"}:
                    raise CheckpointError("reconstructed journal contains an unknown reason")
                externalized_postings = list(entry.postings)
                if not externalized_postings:
                    raise CheckpointError("reconstructed journal entry has no postings")
                for externalized_posting in externalized_postings:
                    if externalized_posting.account_id not in accounts:
                        raise CheckpointError(
                            "journal references unknown account "
                            f"{externalized_posting.account_id}"
                        )
                    if externalized_posting.asset != "CASH" and not (
                        externalized_posting.asset.startswith("POSITION:")
                        and externalized_posting.asset.removeprefix("POSITION:")
                        in instrument_ids
                    ):
                        raise CheckpointError(
                            f"journal references unknown asset {externalized_posting.asset}"
                        )
                    journal_balances[
                        (externalized_posting.account_id, externalized_posting.asset)
                    ] += externalized_posting.delta
                try:
                    PortfolioLedger._validate_balanced(externalized_postings)
                except RuntimeError as exc:
                    raise CheckpointError("journal contains an unbalanced entry") from exc
                journal.append(entry)
                journal_digest.append(entry)
        with profile_stage("journal_source_digest_verify"):
            if journal_digest.hexdigest() != expected_journal_digest:
                raise CheckpointError(
                    "reconstructed journal fingerprint does not match checkpoint"
                )
            journal._adopt_verified_digest(journal_digest)
            if consume:
                data.pop("journal_externalized", None)
                data.pop("journal_digest", None)
    else:
        journal_value = data.pop("journal") if consume else data.get("journal")
        journal_raw = _sequence(journal_value, "ledger.journal")
        for offset, raw in enumerate(_drain_records(journal_raw, consume)):
            entry_index = offset + 1
            item = _mapping(raw, "journal entry")
            postings_value = (
                item.pop("postings") if consume else item.get("postings")
            )
            postings_raw = _sequence(postings_value, "journal postings")
            postings: list[JournalPosting] = []
            for posting_raw in _drain_records(postings_raw, consume):
                posting_data = _mapping(posting_raw, "journal posting")
                account_id = _text(posting_data.get("account_id"), "posting.account_id")
                asset = _text(posting_data.get("asset"), "posting.asset")
                delta = _integer(posting_data.get("delta"), "posting.delta")
                if account_id not in accounts:
                    raise CheckpointError(f"journal references unknown account {account_id}")
                if asset != "CASH" and not (
                    asset.startswith("POSITION:")
                    and asset.removeprefix("POSITION:") in instrument_ids
                ):
                    raise CheckpointError(f"journal references unknown asset {asset}")
                postings.append(JournalPosting(account_id, asset, delta))
                journal_balances[(account_id, asset)] += delta
                if consume:
                    posting_data.clear()
            try:
                PortfolioLedger._validate_balanced(postings)
            except RuntimeError as exc:
                raise CheckpointError("journal contains an unbalanced entry") from exc
            entry_id = _text(item.get("entry_id"), "journal entry.entry_id")
            if entry_id != f"J{entry_index:012d}":
                raise CheckpointError("journal entry sequence is not contiguous")
            journal.append(
                JournalEntry(
                    entry_id,
                    _text(item.get("reason"), "journal.reason"),
                    _text(item.get("reference_id"), "journal.reference_id"),
                    tuple(postings),
                )
            )
            if consume:
                item.clear()
    entry_sequence = _integer(data.get("entry_sequence"), "ledger.entry_sequence", 0)
    if entry_sequence != len(journal):
        raise CheckpointError("ledger journal cursor does not match its entries")

    with profile_stage("journal_balance_reconcile"):
        # Index only the positions actually present in the reconstructed journal.
        # Avoid scanning every account/asset pair once per participant.
        journal_positions: dict[str, set[str]] = defaultdict(set)
        for owner, asset in journal_balances:
            if asset.startswith("POSITION:"):
                journal_positions[owner].add(asset.removeprefix("POSITION:"))
        for account_id, account in accounts.items():
            if account.cash_minor != journal_balances.get((account_id, "CASH"), 0):
                raise CheckpointError(f"cash balance does not reconcile for {account_id}")
            for instrument_id in set(account.positions).union(
                journal_positions.get(account_id, set())
            ):
                if account.positions.get(instrument_id, 0) != journal_balances.get(
                    (account_id, f"POSITION:{instrument_id}"), 0
                ):
                    raise CheckpointError(
                        f"position balance does not reconcile for {account_id}/{instrument_id}"
                    )

    with profile_stage("account_reservation_balance_reconcile"):
        reserved_instruments: dict[str, set[str]] = defaultdict(set)
        for owner, instrument_id in reserved_positions:
            reserved_instruments[owner].add(instrument_id)
        for account_id, account in accounts.items():
            if account.reserved_cash_minor != reserved_cash[account_id]:
                raise CheckpointError(f"cash reservations do not reconcile for {account_id}")
            # Both sources were already validated against known instruments.
            for instrument_id in set(account.reserved_positions).union(
                reserved_instruments.get(account_id, set())
            ):
                if account.reserved_positions.get(instrument_id, 0) != reserved_positions.get(
                    (account_id, instrument_id), 0
                ):
                    raise CheckpointError(
                        f"position reservations do not reconcile for {account_id}/{instrument_id}"
                    )

    if fee_policy == ACCOUNT_CARRY_FEE_POLICY:
        _reconcile_carry_from_journal(accounts, journal, fee_bps)
    ledger._accounts = accounts
    ledger._journal = journal
    ledger._entry_sequence = entry_sequence
    if consume:
        data.clear()
    return ledger



def _books_record(exchange: object) -> dict[str, object]:
    """Serialise every book through its state view.

    The view is what lets a candidate book implementation be used by a run at all:
    before it existed the serializer read ``_resting`` and ``_next_sequence``
    straight off the default book.
    """
    books: dict[str, object] = {}
    for instrument_id in exchange.instrument_ids:  # type: ignore[attr-defined]
        view = exchange._books[instrument_id].state_view()  # type: ignore[attr-defined]
        books[instrument_id] = {
            "next_sequence": view.next_sequence,
            "next_trade_number": view.next_trade_number,
            "resting_orders": [
                {
                    "order": _order_record(order),
                    "remaining": remaining,
                    "sequence": sequence,
                }
                for order, remaining, sequence in view.iter_resting()
            ],
        }
    return books


def _market_record(
    market: Market, *, include_journal: bool = True
) -> dict[str, object]:
    exchange = market._exchange
    books = _books_record(exchange)
    states = {
        instrument_id: {
            "last_price_ticks": state.last_price_ticks,
            "open_price_ticks": state.open_price_ticks,
            "high_price_ticks": state.high_price_ticks,
            "low_price_ticks": state.low_price_ticks,
            "cumulative_volume": state.cumulative_volume,
            "cumulative_turnover_minor": state.cumulative_turnover_minor,
            "last_trade_tick": state.last_trade_tick,
            "trading_halted": state.trading_halted,
            "halt_reason": state.halt_reason,
        }
        for instrument_id, state in market._states.items()
    }
    return {
        "revision": market._revision,
        "instrument_states": states,
        "exchange": {
            "instrument_ids": list(exchange.instrument_ids),
            "seen_order_ids": exchange._sorted_seen_ids(),
            "live_order_instrument": dict(sorted(exchange._live_order_instrument.items())),
            "books": books,
            "ledger": _ledger_record(exchange._ledger, include_journal=include_journal),
        },
    }


def _restore_market(
    config: ExperimentConfig,
    value: object,
    current_tick: int,
    *,
    consume: bool = False,
    journal_source: Iterable[JournalEntry] | None = None,
) -> Market:
    data = _mapping(value, "market")
    revision = _integer(data.get("revision"), "market.revision", 0)
    market = Market(config.instruments, fee_bps=config.fee_bps, fee_policy=config.fee_policy)
    states_value = (
        data.pop("instrument_states") if consume else data.get("instrument_states")
    )
    states_raw = _mapping(states_value, "market.instrument_states")
    if set(states_raw) != set(market.instrument_ids):
        raise CheckpointError("checkpoint instrument-state set does not match configuration")
    restored_states: dict[str, _InstrumentState] = {}
    for spec in config.instruments:
        raw_state = (
            states_raw.pop(spec.instrument_id)
            if consume
            else states_raw[spec.instrument_id]
        )
        item = _mapping(raw_state, "instrument state")
        last_trade_tick = _optional_integer(
            item.get("last_trade_tick"), "instrument.last_trade_tick"
        )
        if last_trade_tick is not None and last_trade_tick > current_tick:
            raise CheckpointError("instrument last trade is ahead of simulation time")
        halted = item.get("trading_halted")
        if not isinstance(halted, bool):
            raise CheckpointError("instrument.trading_halted must be boolean")
        reason = item.get("halt_reason")
        if reason is not None and not isinstance(reason, str):
            raise CheckpointError("instrument.halt_reason must be a string or null")
        if halted and (not isinstance(reason, str) or not reason.strip()):
            raise CheckpointError("halted instrument is missing its halt reason")
        if not halted and reason is not None:
            raise CheckpointError("active instrument cannot retain a halt reason")
        price_values: dict[str, int | None] = {}
        for field in (
            "last_price_ticks", "open_price_ticks", "high_price_ticks", "low_price_ticks"
        ):
            price_value = _optional_integer(item.get(field), f"instrument.{field}")
            if price_value is not None and price_value <= 0:
                raise CheckpointError(f"instrument.{field} must be positive")
            price_values[field] = price_value
        volume = _integer(item.get("cumulative_volume"), "instrument.cumulative_volume", 0)
        turnover = _integer(
            item.get("cumulative_turnover_minor"),
            "instrument.cumulative_turnover_minor",
            0,
        )
        if (volume == 0) != (last_trade_tick is None):
            raise CheckpointError("instrument volume and last trade tick disagree")
        if volume == 0 and turnover != 0:
            raise CheckpointError("instrument turnover exists without trades")
        restored_states[spec.instrument_id] = _InstrumentState(
            spec=spec,
            last_price_ticks=price_values["last_price_ticks"],
            open_price_ticks=price_values["open_price_ticks"],
            high_price_ticks=price_values["high_price_ticks"],
            low_price_ticks=price_values["low_price_ticks"],
            cumulative_volume=volume,
            cumulative_turnover_minor=turnover,
            last_trade_tick=last_trade_tick,
            trading_halted=halted,
            halt_reason=reason,
        )

    if consume:
        states_raw.clear()
    exchange_value = data.pop("exchange") if consume else data.get("exchange")
    exchange_data = _mapping(exchange_value, "market.exchange")
    instrument_values = (
        exchange_data.pop("instrument_ids")
        if consume
        else exchange_data.get("instrument_ids")
    )
    instrument_ids = tuple(
        _text(item, "exchange.instrument_id")
        for item in _sequence(instrument_values, "exchange.instrument_ids")
    )
    if instrument_ids != market.instrument_ids:
        raise CheckpointError("exchange instrument ordering does not match configuration")
    seen_value = (
        exchange_data.pop("seen_order_ids")
        if consume
        else exchange_data.get("seen_order_ids")
    )
    seen_set = _unique_text_set(
        seen_value, "seen order id", consume=consume
    )
    books_value = exchange_data.pop("books") if consume else exchange_data.get("books")
    books_raw = _mapping(books_value, "exchange.books")
    if set(books_raw) != set(instrument_ids):
        raise CheckpointError("checkpoint order-book set does not match exchange")
    exchange = Exchange(instrument_ids, fee_bps=config.fee_bps, fee_policy=config.fee_policy)
    exchange._seen_order_ids = seen_set
    restored_books = exchange._books
    for instrument_id in instrument_ids:
        raw_book = (
            books_raw.pop(instrument_id)
            if consume
            else books_raw[instrument_id]
        )
        book_data = _mapping(raw_book, "order book")
        book = exchange._books[instrument_id]
        if isinstance(book, OrderBook):
            book._seen_order_ids = seen_set
        next_sequence = _integer(
            book_data.get("next_sequence"), "book.next_sequence", 0
        )
        book._next_trade_number = _integer(
            book_data.get("next_trade_number"), "book.next_trade_number", 0
        )
        sequences: set[int] = set()
        last_sequence = -1
        resting_value = (
            book_data.pop("resting_orders")
            if consume
            else book_data.get("resting_orders")
        )
        resting_orders = _sequence(resting_value, "book.resting_orders")
        if isinstance(book, CompactOrderBook):
            # Compact heaps break price ties by slot. Accept shuffled checkpoint
            # rows without changing caller-owned lists in non-consuming mode.
            book._prepare_restore(len(resting_orders))
            if not consume:
                resting_orders = resting_orders.copy()
            try:
                cast(list[Any], resting_orders).sort(key=itemgetter("sequence"))
            except (KeyError, TypeError, IndexError) as exc:
                raise CheckpointError("invalid resting sequence") from exc
        for raw in _drain_records(resting_orders, consume):
            item = _mapping(raw, "resting order")
            order_value = item.pop("order") if consume else item.get("order")
            fields = _order_fields(order_value)
            order_id, owner, instrument, side, price, quantity, submitted = fields
            remaining = _integer(item.get("remaining"), "resting.remaining", 1)
            sequence = _integer(item.get("sequence"), "resting.sequence", 0)
            if instrument != instrument_id or order_id not in seen_set:
                raise CheckpointError("resting order does not belong to this order book")
            if remaining > quantity or sequence >= next_sequence:
                raise CheckpointError("resting order has invalid remaining quantity or sequence")
            if submitted > current_tick:
                raise CheckpointError("resting order is dated after simulation time")
            if isinstance(book, CompactOrderBook):
                if sequence <= last_sequence:
                    raise CheckpointError("duplicate resting order sequence or id")
                last_sequence = sequence
                try:
                    book._restore_resting(
                        order_id, owner, side, price, quantity, submitted, remaining, sequence,
                    )
                except ValueError as exc:
                    raise CheckpointError(str(exc)) from exc
                seen_set.remove(order_id)
            else:
                order = Order(*fields)
                if sequence in sequences or order_id in book._resting:
                    raise CheckpointError("duplicate resting order sequence or id")
                sequences.add(sequence)
                resting = _RestingOrder(order, remaining, sequence)
                book._resting[order.order_id] = resting
                book._active_count[order.side] += 1
                book._push(resting)
            if consume:
                item.clear()
        if isinstance(book, CompactOrderBook):
            book._finish_restore()
        book._next_sequence = next_sequence
        if consume:
            book_data.clear()
    if consume:
        books_raw.clear()

    live_value = (
        exchange_data.pop("live_order_instrument")
        if consume
        else exchange_data.get("live_order_instrument")
    )
    live_raw = _mapping(live_value, "exchange.live_order_instrument")
    live_map: dict[str, str] = {}
    if consume:
        while live_raw:
            live_order_id, live_instrument_value = live_raw.popitem()
            live_map[
                _text(live_order_id, "live order id")
            ] = _text(live_instrument_value, "live order instrument")
    else:
        live_map = {
            _text(order_id, "live order id"): _text(
                instrument_id, "live order instrument"
            )
            for order_id, instrument_id in live_raw.items()
        }
    resting_count = sum(book.open_order_count for book in restored_books.values())
    if len(live_map) != resting_count or any(
        live_map.get(order_id) != instrument_id
        for instrument_id, book in restored_books.items()
        for order_id in (
            book.seen_ids() if isinstance(book, CompactOrderBook) else book._resting
        )
    ):
        raise CheckpointError("live-order index does not match resting orders")
    if not seen_set:
        seen_set.clear()  # Release the table when all historical IDs are live.
    exchange._live_order_instrument = live_map
    ledger_value = (
        exchange_data.pop("ledger") if consume else exchange_data.get("ledger")
    )
    ledger = _restore_ledger(
        ledger_value,
        set(instrument_ids),
        consume=consume,
        journal_source=journal_source,
        compact=isinstance(exchange._ledger, CompactLedger),
        fee_policy=config.fee_policy,
    )
    if ledger.fee_bps != config.fee_bps:
        raise CheckpointError("ledger fee rate does not match experiment configuration")
    with profile_stage("live_order_reservation_reconcile"):
        count = (
            ledger.open_reservation_count if isinstance(ledger, CompactLedger)
            else len(ledger._reservations)
        )
        if count != len(live_map):
            raise CheckpointError("ledger reservations do not match resting orders")
        for instrument_id, book in restored_books.items():
            rows = (
                book._reservation_fields()
                if isinstance(book, CompactOrderBook)
                else (
                    (key, r.order.participant_id, r.order.side, r.order.price_ticks, r.remaining)
                    for key, r in book._resting.items()
                )
            )
            for order_id, owner, side, price, remaining in rows:
                if isinstance(ledger, CompactLedger):
                    if not ledger._matches_order(
                        order_id, owner, instrument_id, side, price, remaining,
                    ):
                        raise CheckpointError(
                            f"reservation does not match resting order {order_id}"
                        )
                    continue
                reservation = ledger._reservations.get(order_id)
                if reservation is None:
                    raise CheckpointError("ledger reservations do not match resting orders")
                if (
                    reservation.participant_id != owner
                    or reservation.side is not side
                    or reservation.instrument_id != instrument_id
                    or reservation.limit_price_ticks != price
                    or reservation.remaining_quantity != remaining
                ):
                    raise CheckpointError(
                        f"reservation does not match resting order {order_id}"
                    )
    exchange._ledger = ledger

    market._states = restored_states
    market._exchange = exchange
    market._revision = revision
    if consume:
        exchange_data.clear()
        data.clear()
    return market


def _json_state(value: object) -> object:
    if isinstance(value, tuple):
        return [_json_state(item) for item in value]
    if isinstance(value, list):
        return [_json_state(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_state(item) for key, item in value.items()}
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    raise CheckpointError(f"unsupported random state value: {type(value).__name__}")


def _tuple_state(value: object) -> object:
    if isinstance(value, list):
        return tuple(_tuple_state(item) for item in value)
    return value


def export_run_state(
    run: ExperimentRun, *, include_journal: bool = True,
    equity_history_prefix: dict[str, object] | None = None,
) -> dict[str, object]:
    if run.status is RunStatus.FAILED:
        raise CheckpointError("failed or quarantined runs cannot create checkpoints")
    kernel = run._kernel
    pending: list[dict[str, object]] = []
    for scheduled in kernel.queued_events:
        event = run._scenario_events_by_sequence.get(scheduled.sequence)
        if event is None:
            raise CheckpointError(
                "checkpoint blocked by an opaque callback event; use typed scenario events"
            )
        if (
            scheduled.tick != event.tick
            or scheduled.name != f"{event.event_type}:{event.event_id}"
        ):
            raise CheckpointError("pending event metadata does not match its typed envelope")
        pending.append(
            {
                "tick": scheduled.tick,
                "sequence": scheduled.sequence,
                "name": scheduled.name,
                "event": event.to_record(),
            }
        )
    rng_streams = {
        namespace: _json_state(run._random._streams[namespace].getstate())
        for namespace in run._random.namespaces
    }
    equity_samples = None if equity_history_prefix is not None else {
        participant_id: [
            {
                "tick": sample.point.tick,
                "equity_minor": sample.point.equity_minor,
                "market_revision": sample.market_revision,
            }
            for sample in samples
        ]
        for participant_id, samples in sorted(run._equity_samples.items())
    }
    return {
        "schema_version": (ACCOUNT_CARRY_CHECKPOINT_SCHEMA_VERSION
                           if run.config.fee_policy == ACCOUNT_CARRY_FEE_POLICY else CHECKPOINT_SCHEMA_VERSION),
        "config": _config_record(run.config),
        "config_fingerprint": config_fingerprint(run.config),
        "status": run.status.value,
        "failure_reason": run.failure_reason,
        "participant_ids": sorted(run._participant_ids),
        "scenario_event_ids": sorted(run._scenario_event_ids),
        "market": _market_record(run._market, include_journal=include_journal),
        "kernel": {
            "now": kernel.now,
            "events_executed": kernel.events_executed,
            "next_sequence": kernel.next_sequence,
            "pending_events": pending,
        },
        "random": {
            "python_state_version": Random.VERSION,
            "streams": rng_streams,
        },
        **({"equity_samples": equity_samples} if equity_history_prefix is None else
           {"equity_history_prefix": equity_history_prefix}),
        "next_equity_tick": run._next_equity_tick,
    }


def restore_run_state(
    run_class: type[ExperimentRun],
    config: ExperimentConfig,
    state: dict[str, object] | Any,
    registry: ScenarioEventRegistry,
    *,
    consume_state: bool = False,
    journal_source: Iterable[JournalEntry] | None = None,
    equity_source: dict[str, list[EquitySample]] | None = None,
) -> ExperimentRun:
    """Restore a run; consume_state releases decoded JSON records in place.

    The consuming mode is reserved for freshly decoded checkpoint payloads that
    are not shared with callers. The default preserves the input mapping.
    """
    data = _mapping(state, "checkpoint")
    if _integer(data.get("schema_version"), "checkpoint.schema_version", 1) != (
        ACCOUNT_CARRY_CHECKPOINT_SCHEMA_VERSION
        if config.fee_policy == ACCOUNT_CARRY_FEE_POLICY else CHECKPOINT_SCHEMA_VERSION
    ):
        raise CheckpointError("unsupported checkpoint schema version")
    if data.get("config") != _config_record(config):
        raise CheckpointError("checkpoint configuration does not match the run")
    if data.get("config_fingerprint") != config_fingerprint(config):
        raise CheckpointError("checkpoint configuration fingerprint mismatch")
    try:
        status = RunStatus(_text(data.get("status"), "checkpoint.status"))
    except ValueError as exc:
        raise CheckpointError("checkpoint contains an unknown run status") from exc
    if status is RunStatus.FAILED:
        raise CheckpointError("failed runs cannot be restored from checkpoints")
    failure_reason = data.get("failure_reason")
    if failure_reason is not None:
        raise CheckpointError("non-failed checkpoint cannot contain a failure reason")

    kernel_value = data.pop("kernel") if consume_state else data.get("kernel")
    kernel_data = _mapping(kernel_value, "checkpoint.kernel")
    now = _integer(kernel_data.get("now"), "kernel.now", 0)
    if now > config.duration_ticks:
        raise CheckpointError("checkpoint tick exceeds experiment duration")
    events_executed = _integer(
        kernel_data.get("events_executed"), "kernel.events_executed", 0
    )
    next_sequence = _integer(kernel_data.get("next_sequence"), "kernel.next_sequence", 0)
    run = run_class(config)
    run._status = status
    market_value = data.pop("market") if consume_state else data.get("market")
    run._market = _restore_market(
        config,
        market_value,
        now,
        consume=consume_state,
        journal_source=journal_source,
    )
    participant_ids_value = (
        data.pop("participant_ids")
        if consume_state
        else data.get("participant_ids")
    )
    participant_ids = _unique_text_set(
        participant_ids_value, "checkpoint participant id", consume=consume_state
    )
    account_participants = set(run._market._exchange._ledger._accounts).difference(
        {"SYSTEM:ISSUANCE", "SYSTEM:FEES"}
    )
    if set(participant_ids) != account_participants:
        raise CheckpointError("checkpoint participants do not match ledger accounts")
    run._participant_ids = participant_ids

    scenario_ids_value = (
        data.pop("scenario_event_ids")
        if consume_state
        else data.get("scenario_event_ids")
    )
    run._scenario_event_ids = _unique_text_set(
        scenario_ids_value, "scenario event id", consume=consume_state
    )

    kernel = SimulationKernel()
    kernel.now = now
    kernel.events_executed = events_executed
    kernel._next_sequence = next_sequence
    restored_events: list[ScheduledEvent] = []
    pending_map: dict[int, ScenarioEvent] = {}
    pending_event_ids: set[str] = set()
    pending_value = (
        kernel_data.pop("pending_events")
        if consume_state
        else kernel_data.get("pending_events")
    )
    pending_events = _sequence(pending_value, "kernel.pending_events")
    for raw in _drain_records(pending_events, consume_state):
        item = _mapping(raw, "pending event")
        tick = _integer(item.get("tick"), "pending event tick", now)
        sequence = _integer(item.get("sequence"), "pending event sequence", 0)
        name = _text(item.get("name"), "pending event name")
        if sequence >= next_sequence or sequence in pending_map:
            raise CheckpointError("pending event sequence is invalid or duplicated")
        event_value = item.pop("event") if consume_state else item.get("event")
        event = ScenarioEvent.from_record(
            _mapping(event_value, "pending event envelope")
        )
        if (
            event.tick != tick
            or name != f"{event.event_type}:{event.event_id}"
            or event.event_id not in run._scenario_event_ids
            or event.event_id in pending_event_ids
        ):
            raise CheckpointError("pending event does not match its checkpoint envelope")
        try:
            registry.validate(run, event)
        except Exception as exc:
            raise CheckpointError(
                f"pending event handler is unavailable: {event.event_type} v{event.schema_version}"
            ) from exc

        def dispatch(
            _: SimulationKernel, scheduled_sequence: int = sequence,
            scheduled_event: ScenarioEvent = event,
        ) -> None:
            try:
                registry.dispatch(run, scheduled_event)
            finally:
                run._scenario_events_by_sequence.pop(scheduled_sequence, None)

        restored_events.append(ScheduledEvent(tick, sequence, name, dispatch))
        pending_map[sequence] = event
        pending_event_ids.add(event.event_id)
        if consume_state:
            item.clear()
    kernel._queue = restored_events
    if consume_state:
        kernel_data.clear()
    heapify(kernel._queue)
    run._kernel = kernel
    run._scenario_events_by_sequence = pending_map

    random_value = data.pop("random") if consume_state else data.get("random")
    random_data = _mapping(random_value, "checkpoint.random")
    if _integer(
        random_data.get("python_state_version"), "random.python_state_version", 1
    ) != Random.VERSION:
        raise CheckpointError("checkpoint Python random state version is unsupported")
    streams_value = (
        random_data.pop("streams") if consume_state else random_data.get("streams")
    )
    streams = _mapping(streams_value, "random.streams")
    run._random = SeededRandomStreams(config.seed)
    for namespace, raw_state in streams.items():
        if not namespace or namespace.strip() != namespace:
            raise CheckpointError("random stream namespace is invalid")
        generator = run._random.stream(namespace)
        try:
            generator.setstate(cast(tuple[Any, ...], _tuple_state(raw_state)))
        except (TypeError, ValueError) as exc:
            raise CheckpointError(f"invalid random state for stream {namespace}") from exc
    if consume_state:
        streams.clear()
        random_data.clear()

    interval = config.equity_sample_interval_ticks
    samples: dict[str, list[EquitySample]]
    if equity_source is not None:
        if "equity_samples" in data or "equity_history_prefix" not in data:
            raise CheckpointError("equity history source format differs")
        samples = equity_source
        if interval is None or status is RunStatus.CREATED or set(samples) != run._participant_ids:
            raise CheckpointError("external equity history roster differs")
        for source_curve in samples.values():
            if not source_curve:
                raise CheckpointError("external equity history curve is empty")
            for index, sample in enumerate(source_curve):
                if (
                    sample.point.tick != index * interval
                    or sample.point.tick > now
                    or sample.market_revision > run._market.revision
                ):
                    raise CheckpointError("external equity history sample differs")
    else:
        if "equity_history_prefix" in data:
            raise CheckpointError("external equity history requires a verified source")
        samples_value = (
            data.pop("equity_samples")
            if consume_state
            else data.get("equity_samples")
        )
        samples_raw = _mapping(samples_value, "checkpoint.equity_samples")
        samples = {}
        if interval is None and samples_raw:
            raise CheckpointError("checkpoint contains equity samples while sampling is disabled")
        for participant_id, raw_samples in _drain_mapping(samples_raw, consume_state):
            if participant_id not in run._participant_ids:
                raise CheckpointError("equity samples reference an unknown participant")
            participant_samples: list[EquitySample] = []
            previous_tick = -1
            raw_sample_values = _sequence(raw_samples, "participant equity samples")
            for raw in _drain_records(raw_sample_values, consume_state):
                item = _mapping(raw, "equity sample")
                tick = _integer(item.get("tick"), "equity sample tick", 0)
                if (
                    interval is None
                    or tick > now
                    or tick % interval != 0
                    or tick <= previous_tick
                ):
                    raise CheckpointError("equity sample ticks are invalid")
                revision = _integer(
                    item.get("market_revision"), "equity sample market revision", 0
                )
                if revision > run._market.revision:
                    raise CheckpointError("equity sample market revision is ahead of the market")
                participant_samples.append(
                    EquitySample(
                        EquityPoint(
                            tick, _integer(item.get("equity_minor"), "equity sample value")
                        ),
                        revision,
                    )
                )
                previous_tick = tick
                if consume_state:
                    item.clear()
            if participant_samples and participant_samples[0].point.tick != 0:
                raise CheckpointError("equity curve must begin at tick zero")
            samples[participant_id] = participant_samples
    if status is RunStatus.CREATED and samples:
        raise CheckpointError("created run cannot contain equity samples")
    if interval is not None and status is not RunStatus.CREATED:
        if set(samples) != run._participant_ids:
            raise CheckpointError("started run is missing participant equity curves")
    next_equity_tick = _integer(
        data.get("next_equity_tick"), "checkpoint.next_equity_tick", 0
    )
    if interval is None and next_equity_tick != 0:
        raise CheckpointError("disabled equity sampling must have a zero cursor")
    if interval is not None and status is RunStatus.CREATED and next_equity_tick != 0:
        raise CheckpointError("created run must not have an equity sampling cursor")
    if equity_source is not None and any(
        len(curve) * cast(int, interval) != next_equity_tick for curve in samples.values()
    ):
        raise CheckpointError("external equity history cursor differs")
    run._equity_samples = samples
    run._next_equity_tick = next_equity_tick
    if consume_state:
        data.clear()
    return run


def checkpoint_compression() -> str:
    """Prefer Zstandard when the optional Storage Next runtime dependency exists."""
    try:
        importlib.import_module("zstandard")
    except ImportError:
        return CHECKPOINT_COMPRESSION
    return ZSTD_CHECKPOINT_COMPRESSION


def checkpoint_compression_for_layout(layout: str) -> str:
    """Return the persisted codec identifier for an explicitly selected layout."""
    if layout == DEFAULT_CHECKPOINT_LAYOUT:
        return checkpoint_compression()
    if layout in (
        RESERVATION_HISTORY_CHECKPOINT_COMPRESSION, EQUITY_HISTORY_CHECKPOINT_COMPRESSION,
    ):
        try:
            importlib.import_module("zstandard")
        except ImportError as exc:
            raise CheckpointError(
                "reservation-history checkpoint layout requires Zstandard support"
            ) from exc
        return layout
    raise CheckpointError("unsupported checkpoint layout")


def _checkpoint_json_encoder() -> json.JSONEncoder:
    return json.JSONEncoder(
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


# The standard encoder's incremental size prepass yields many tiny fragments.
# Encode only conservatively bounded, ordinary JSON fragments through its C
# path, while preserving canonical order and the overall uncompressed cap.
_CHECKPOINT_FRAGMENT_BYTES = 64 * 1024
_CHECKPOINT_FRAGMENT_ITEMS = 128


def _checkpoint_fragment_bound(value: object, budget: int, depth: int = 4) -> int | None:
    """Conservative UTF-8/escape bound; never serialize unbounded subtrees."""
    if isinstance(value, str) and type(value) is str:
        size = 6 * len(value) + 2
    elif type(value) is int:
        size = value.bit_length() + 2
    elif type(value) is float:
        size = 32
    elif type(value) is bool or value is None:
        size = 5
    elif isinstance(value, (list, tuple, dict)) and type(value) in (list, tuple, dict):
        if depth <= 0 or len(value) > _CHECKPOINT_FRAGMENT_ITEMS:
            return None
        size = 2 + len(value)
        if type(value) is dict:
            for key, item in value.items():
                if type(key) is not str:
                    return None
                size += 6 * len(key) + 3
                if size > budget:
                    return None
                bound = _checkpoint_fragment_bound(item, budget - size, depth - 1)
                if bound is None:
                    return None
                size += bound
        else:
            for item in value:
                bound = _checkpoint_fragment_bound(item, budget - size, depth - 1)
                if bound is None:
                    return None
                size += bound
    else:
        return None
    return size if size <= budget else None


def _checkpoint_json_chunks(
    value: object, encoder: json.JSONEncoder,
) -> Iterator[bytes]:
    """Emit exactly standard canonical JSON in bounded ordinary fragments.

    Unusual Python objects use the standard encoder's own validation and
    rendering. Fragment estimates are never used to admit a checkpoint: the
    exact encoded UTF-8 byte count is still checked by the caller.
    """
    active: set[int] = set()

    def emit(item: object) -> Iterator[bytes]:
        if _checkpoint_fragment_bound(item, _CHECKPOINT_FRAGMENT_BYTES) is not None:
            yield encoder.encode(item).encode("utf-8")
            return
        if type(item) is dict and all(type(key) is str for key in item):
            if id(item) in active:
                raise ValueError("Circular reference detected")
            active.add(id(item))
            try:
                yield b"{"
                for index, key in enumerate(sorted(item)):
                    if index:
                        yield b","
                    yield encoder.encode(key).encode("utf-8")
                    yield b":"
                    yield from emit(item[key])
                yield b"}"
            finally:
                active.remove(id(item))
        elif isinstance(item, (tuple, list)) and type(item) in (tuple, list):
            if id(item) in active:
                raise ValueError("Circular reference detected")
            active.add(id(item))
            try:
                yield b"["
                for start in range(0, len(item), _CHECKPOINT_FRAGMENT_ITEMS):
                    if start:
                        yield b","
                    group = item[start:start + _CHECKPOINT_FRAGMENT_ITEMS]
                    if _checkpoint_fragment_bound(group, _CHECKPOINT_FRAGMENT_BYTES) is not None:
                        # The outer container is already delimited; this group
                        # contains complete canonical array element encodings.
                        yield encoder.encode(group)[1:-1].encode("utf-8")
                    else:
                        for index, child in enumerate(group):
                            if index:
                                yield b","
                            yield from emit(child)
                yield b"]"
            finally:
                active.remove(id(item))
        else:
            for chunk in encoder.iterencode(item):
                yield chunk.encode("utf-8")

    yield from emit(value)


# Both v1 layouts retain the entire resting row. Even empty string values
# and single-digit numbers need these bytes; no separators or envelope counted.
_MIN_RESTING_ROW_BYTES = len(
    b'{"order":{"order_id":"","participant_id":"","instrument_id":"","side":"",'
    b'"price_ticks":0,"quantity":0,"submitted_at":0},"remaining":0,"sequence":0}'
)


def check_checkpoint_capacity(run: ExperimentRun) -> None:
    """Reject only provably oversized snapshots before copying the market."""
    if run._market.open_order_count * _MIN_RESTING_ROW_BYTES > MAX_CHECKPOINT_BYTES:
        raise CheckpointSizeBudgetError("checkpoint exceeds the uncompressed size budget")


def _checkpoint_json_size(state: dict[str, object]) -> int:
    size = 0
    try:
        for chunk in _checkpoint_json_chunks(state, _checkpoint_json_encoder()):
            size += len(chunk)
            if size > MAX_CHECKPOINT_BYTES:
                raise CheckpointSizeBudgetError(
                    "checkpoint exceeds the uncompressed size budget",
                )
    except (TypeError, ValueError) as exc:
        if isinstance(exc, CheckpointError):
            raise
        raise CheckpointError("checkpoint state is not finite JSON") from exc
    return size


def checkpoint_uncompressed_size(
    blob: bytes, compression: str | None = None,
) -> int:
    """Validate a stored snapshot and count its canonical JSON payload bytes."""
    return _checkpoint_json_size(decode_checkpoint(blob, compression))


# Opt-in local host buffer: fixed-size segments allocate lazily, with a
# hard upper bound on raw payload capacity and no geometric bytearray growth.
ZSTD_BUFFERED_CHECKPOINT_MAX_BYTES = 16 * 1024 * 1024
_ZSTD_BUFFER_SEGMENT_BYTES = 1024 * 1024


def _try_checkpoint_buffers(
    state: dict[str, object], encoder: json.JSONEncoder,
) -> tuple[tuple[bytearray, ...], int] | None:
    """Serialize once into at most sixteen MiB of fixed-size raw segments.

    None selects the normal two-pass streaming path. No partial buffer is
    published, and crossing the buffer threshold never weakens the full
    checkpoint admission budget. Allocate only the segments actually used.
    """
    limit = min(ZSTD_BUFFERED_CHECKPOINT_MAX_BYTES, MAX_CHECKPOINT_BYTES)
    segments: list[bytearray] = []
    used = 0
    try:
        for chunk in _checkpoint_json_chunks(state, encoder):
            end = used + len(chunk)
            if end > MAX_CHECKPOINT_BYTES:
                raise CheckpointSizeBudgetError("checkpoint exceeds the uncompressed size budget")
            if end > limit:
                return None
            offset = 0
            source = memoryview(chunk)
            while offset < len(chunk):
                position = used % _ZSTD_BUFFER_SEGMENT_BYTES
                if position == 0:
                    try:
                        segments.append(bytearray(min(_ZSTD_BUFFER_SEGMENT_BYTES, limit - used)))
                    except MemoryError:
                        return None
                segment = segments[-1]
                count = min(len(segment) - position, len(chunk) - offset)
                segment[position:position + count] = source[offset:offset + count]
                used += count
                offset += count
    except (TypeError, ValueError) as exc:
        if isinstance(exc, CheckpointError):
            raise
        raise CheckpointError("checkpoint state is not finite JSON") from exc
    return tuple(segments), used


def encode_checkpoint(
    state: dict[str, object], compression: str = CHECKPOINT_COMPRESSION, *,
    zstd_level: int = DEFAULT_ZSTD_CHECKPOINT_LEVEL,
    zstd_buffered: bool = False,
) -> bytes:
    """Encode bounded canonical JSON; optional local buffer preserves exact Zstd bytes."""
    if (not isinstance(compression, str)
            or compression not in SUPPORTED_CHECKPOINT_COMPRESSIONS):
        raise CheckpointError("unsupported checkpoint compression")
    if type(zstd_level) is not int or not 1 <= zstd_level <= 22:
        raise CheckpointError("invalid Zstandard checkpoint level")
    if type(zstd_buffered) is not bool:
        raise CheckpointError("invalid Zstandard checkpoint buffering policy")
    if compression == EQUITY_HISTORY_CHECKPOINT_COMPRESSION:
        _check_equity_envelope(state)
        inner = encode_checkpoint(state, RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
                                  zstd_level=zstd_level)
        if len(inner) + len(EQUITY_HISTORY_CHECKPOINT_MAGIC) > MAX_CHECKPOINT_BYTES:
            raise CheckpointSizeBudgetError("equity history checkpoint exceeds size budget")
        return EQUITY_HISTORY_CHECKPOINT_MAGIC + inner
    if compression == RESERVATION_HISTORY_CHECKPOINT_COMPRESSION:
        from marketworld.runs.checkpoint_reservation_lab import (
            encode_compact_reservation_checkpoint,
        )

        return encode_compact_reservation_checkpoint(
            state, externalize_seen_order_ids=True,
        )
    encoder = _checkpoint_json_encoder()
    output = BytesIO()
    buffered: tuple[tuple[bytearray, ...], int] | None = None
    if compression == CHECKPOINT_COMPRESSION:
        compressor: Any = zlib.compressobj(level=6)
        zstd_module: Any = None
        expected_size: int | None = None
    else:
        try:
            zstd_module = importlib.import_module("zstandard")
        except ImportError as exc:
            raise CheckpointError("Zstandard support is unavailable") from exc
        compressor = None
        if zstd_buffered:
            buffered = _try_checkpoint_buffers(state, encoder)
        expected_size = _checkpoint_json_size(state) if buffered is None else buffered[1]
        output.write(_ZSTD_CHECKPOINT_HEADER.pack(_ZSTD_CHECKPOINT_MAGIC, 0))
    uncompressed_size = 0
    try:
        if compression == CHECKPOINT_COMPRESSION:
            for chunk in encoder.iterencode(state):
                raw_chunk = chunk.encode("utf-8")
                uncompressed_size += len(raw_chunk)
                if uncompressed_size > MAX_CHECKPOINT_BYTES:
                    raise CheckpointSizeBudgetError(
                        "checkpoint exceeds the uncompressed size budget"
                    )
                output.write(compressor.compress(raw_chunk))
            output.write(compressor.flush())
        else:
            with zstd_module.ZstdCompressor(
                level=zstd_level, write_checksum=True,
            ).stream_writer(
                output, size=expected_size, closefd=False,
            ) as writer:
                if buffered is not None:
                    segments, size = buffered
                    for segment in segments:
                        count = min(len(segment), size - uncompressed_size)
                        writer.write(memoryview(segment)[:count])
                        uncompressed_size += count
                else:
                    # Reuse the same bounded canonical fragments as the size
                    # prepass. Exact ordered bytes without tiny Python calls.
                    for raw_chunk in _checkpoint_json_chunks(state, encoder):
                        uncompressed_size += len(raw_chunk)
                        if uncompressed_size > MAX_CHECKPOINT_BYTES:
                            raise CheckpointSizeBudgetError(
                                "checkpoint exceeds the uncompressed size budget"
                            )
                        writer.write(raw_chunk)
            if uncompressed_size != expected_size:
                raise CheckpointError("checkpoint state changed while encoding")
            end = output.tell()
            output.seek(0)
            output.write(_ZSTD_CHECKPOINT_HEADER.pack(
                _ZSTD_CHECKPOINT_MAGIC, expected_size,
            ))
            output.seek(end)
    except (TypeError, ValueError) as exc:
        if isinstance(exc, CheckpointError):
            raise
        raise CheckpointError("checkpoint state is not finite JSON") from exc
    except Exception as exc:
        if compression == ZSTD_CHECKPOINT_COMPRESSION:
            raise CheckpointError("Zstandard checkpoint compression failed") from exc
        raise
    result = output.getvalue()
    if len(result) > MAX_CHECKPOINT_BYTES:
        raise CheckpointSizeBudgetError("compressed checkpoint exceeds the size budget")
    return result


def _check_equity_envelope(state: dict[str, object]) -> None:
    run_state = state.get("run_state")
    if (
        state.get("format") != "marketworld-run-checkpoint-equity-v1"
        or not isinstance(run_state, dict) or "equity_samples" in run_state
        or not isinstance(run_state.get("equity_history_prefix"), dict)
    ):
        raise CheckpointError("invalid external equity checkpoint envelope")


def decode_checkpoint(
    blob: bytes, compression: str | None = None,
) -> dict[str, object]:
    """Decode a checkpoint without permitting unbounded decompression."""
    if not isinstance(blob, bytes) or len(blob) > MAX_CHECKPOINT_BYTES:
        raise CheckpointError("checkpoint blob is invalid or exceeds the size budget")
    selected = compression or (
        EQUITY_HISTORY_CHECKPOINT_COMPRESSION
        if blob.startswith(EQUITY_HISTORY_CHECKPOINT_MAGIC)
        else RESERVATION_HISTORY_CHECKPOINT_COMPRESSION
        if blob.startswith(RESERVATION_HISTORY_CHECKPOINT_MAGIC)
        else ZSTD_CHECKPOINT_COMPRESSION
        if blob.startswith(_ZSTD_CHECKPOINT_MAGIC)
        else CHECKPOINT_COMPRESSION
    )
    if (not isinstance(selected, str)
            or selected not in SUPPORTED_CHECKPOINT_COMPRESSIONS):
        raise CheckpointError("unsupported checkpoint compression")
    if selected == EQUITY_HISTORY_CHECKPOINT_COMPRESSION:
        if not blob.startswith(EQUITY_HISTORY_CHECKPOINT_MAGIC):
            raise CheckpointError("external equity checkpoint header differs")
        envelope = decode_checkpoint(
            blob[len(EQUITY_HISTORY_CHECKPOINT_MAGIC):], RESERVATION_HISTORY_CHECKPOINT_COMPRESSION,
        )
        _check_equity_envelope(envelope)
        return envelope
    if selected == RESERVATION_HISTORY_CHECKPOINT_COMPRESSION:
        from marketworld.runs.checkpoint_reservation_lab import (
            decode_compact_reservation_checkpoint,
        )

        return cast(
            dict[str, object],
            decode_compact_reservation_checkpoint(blob),
        )
    if selected == ZSTD_CHECKPOINT_COMPRESSION:
        if len(blob) < _ZSTD_CHECKPOINT_HEADER.size:
            raise CheckpointError("Zstandard checkpoint header is truncated")
        magic, expected = _ZSTD_CHECKPOINT_HEADER.unpack_from(blob)
        frame = blob[_ZSTD_CHECKPOINT_HEADER.size:]
        if (
            magic != _ZSTD_CHECKPOINT_MAGIC
            or not 0 < expected <= MAX_CHECKPOINT_BYTES
        ):
            raise CheckpointError("invalid Zstandard checkpoint header")
        try:
            module = importlib.import_module("zstandard")
            frame_parameters = module.get_frame_parameters(frame)
            if frame_parameters.window_size > MAX_CHECKPOINT_BYTES:
                raise CheckpointError(
                    "Zstandard checkpoint exceeds the decompression window budget"
                )
            raw = bytes(module.ZstdDecompressor(
                max_window_size=MAX_CHECKPOINT_BYTES // 1024,
            ).decompress(
                frame, max_output_size=expected, allow_extra_data=False,
            ))
        except ImportError as exc:
            raise CheckpointError("Zstandard support is unavailable") from exc
        except CheckpointError:
            raise
        except Exception as exc:
            raise CheckpointError("Zstandard checkpoint payload is corrupt") from exc
        if len(raw) != expected:
            raise CheckpointError("Zstandard checkpoint size mismatch")
        try:
            value = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CheckpointError("Zstandard checkpoint JSON is corrupt") from exc
        return _mapping(value, "checkpoint")
    decoder = zlib.decompressobj()
    try:
        raw = decoder.decompress(blob, MAX_CHECKPOINT_BYTES + 1)
        if len(raw) > MAX_CHECKPOINT_BYTES or decoder.unconsumed_tail:
            raise CheckpointError("checkpoint expands beyond the size budget")
        raw += decoder.flush()
        if len(raw) > MAX_CHECKPOINT_BYTES:
            raise CheckpointError("checkpoint expands beyond the size budget")
        if not decoder.eof or decoder.unused_data:
            raise CheckpointError("checkpoint compressed stream is incomplete or has trailing data")
        value = json.loads(raw)
    except (zlib.error, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CheckpointError("checkpoint payload is corrupt") from exc
    return _mapping(value, "checkpoint")

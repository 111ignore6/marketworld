"""Streaming canonical JSON for experiment-run state fingerprints.

``marketworld.runs.checkpoint.export_run_state`` materialises a complete state
dictionary, and the verification stage hashes it with an incremental encoder.
The encoder is already streaming; the remaining copy is the dictionary itself,
and it dominates the verification peak. This module renders the same canonical
JSON directly from the live run structures (market, books, ledger, journal) and
yields it in bounded chunks, so a fingerprint can be computed with one live
state and no second copy.

Byte contract::

    sha256(b"".join(stream_state_chunks(run, include_journal=flag))).hexdigest()
        == _state_fingerprint(export_run_state(run, include_journal=flag))

The chunks are canonical JSON encoded with the same options the checkpoint
encoder uses (``sort_keys=True``, ``separators=(",", ":")``,
``ensure_ascii=False``, ``allow_nan=False``), in the same key order and with the
same list order. ``stream_state_fingerprint`` below is not part of the contract;
it exists so callers can hash without joining every chunk in memory.

Design notes:

* Containers are emitted as ``{``/``}``/``[``/``]`` with ``,`` separators, and
  object keys are sorted in Python before emission. Scalars are encoded by the
  same ``json.JSONEncoder`` instance the checkpoint path uses, so numeric and
  string formatting cannot drift.
* Large collections are iterated from the live structures. Nothing at state
  granularity is copied; only one item and one output chunk are alive at a time.
  The residuals are pointers, not state copies: ``seen_order_ids`` and the
  reservation list must be sorted (O(n) pointer lists), and ``_mapping`` sorts
  only the keys of a large mapping. Resting orders avoid even that through
  ``_resting_order_items``.
* A few records are bounded by their own schema rather than by the run size and
  are encoded as a single fragment: the configuration record, one RNG state per
  namespace, and one typed pending event each.
* The module never mutates the run and never holds a lock across a yield. The
  caller must not mutate the run while a stream is being consumed; the old
  path acquires the run lock for the duration of ``export_run_state`` only, and
  the hash itself is computed outside that lock as well.

Hybrid recovery and the online storage harness both use the streaming hash.
The full checkpoint export remains the independent byte-level test oracle.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Iterator
from hashlib import sha256
from random import Random

from marketworld.market.accounting import (
    AccountState,
    JournalEntry,
    JournalPosting,
    OrderReservation,
    PortfolioLedger,
)
from marketworld.market.fee_policy import ACCOUNT_CARRY_FEE_POLICY, LEGACY_FEE_POLICY
from marketworld.market.market import Market, _InstrumentState
from marketworld.market.models import Order
from marketworld.market.order_book import OrderBook
from marketworld.runs.checkpoint import (
    ACCOUNT_CARRY_CHECKPOINT_SCHEMA_VERSION,
    CHECKPOINT_SCHEMA_VERSION,
    CheckpointError,
    _config_record,
    _journal_fingerprint,
    _json_state,
    config_fingerprint,
)
from marketworld.runs.experiment import EquitySample, ExperimentRun, RunStatus
from marketworld.scenarios.randomness import SeededRandomStreams
from marketworld.simulation.kernel import ScheduledEvent

# A bare ``str`` is an already encoded JSON fragment; anything else is an
# iterable of fragments that is still being produced.
_Chunks = Iterable[str] | str

_CHUNK_TARGET_CHARS = 16 * 1024

_ENCODER = json.JSONEncoder(
    sort_keys=True,
    separators=(",", ":"),
    ensure_ascii=False,
    allow_nan=False,
)


def _scalar(value: object) -> str:
    """Encode one JSON scalar (or a small bounded record) canonically."""
    return _ENCODER.encode(value)


def _key(name: str) -> str:
    """Encode an object key exactly as ``json`` encodes keys inside iterencode."""
    return _scalar(name)


def _pieces(chunks: _Chunks) -> Iterator[str]:
    if isinstance(chunks, str):
        yield chunks
    else:
        yield from chunks


def _object(fields: Iterable[tuple[str, _Chunks]]) -> Iterator[str]:
    """Emit one JSON object with canonically sorted keys."""
    yield "{"
    separator = ""
    for name, chunks in sorted(fields, key=lambda item: item[0]):
        yield separator
        separator = ","
        yield _key(name)
        yield ":"
        yield from _pieces(chunks)
    yield "}"


def _mapping(
    keys: Iterable[str], value: Callable[[str], _Chunks]
) -> Iterator[str]:
    """Emit one JSON object for ``keys``, sorting only the key list.

    ``_object`` sorts fully built ``(key, value)`` pairs, which materialises one
    tuple and one encoded scalar per entry. A mapping whose entry count grows
    with the run (open orders) uses this form instead: only the key pointers are
    sorted, and each value is encoded and released one at a time.
    """
    yield "{"
    separator = ""
    for name in sorted(keys):
        yield separator
        separator = ","
        yield _key(name)
        yield ":"
        yield from _pieces(value(name))
    yield "}"


def _array(items: Iterable[_Chunks]) -> Iterator[str]:
    """Emit one JSON array.

    Each element of ``items`` is one array item (a fragment or a chunk stream
    for that item), and the iteration order is preserved. Callers that already
    have a flat fragment stream for the whole array must not pass it here: every
    fragment would become a separate item.
    """
    yield "["
    separator = ""
    for chunks in items:
        yield separator
        separator = ","
        yield from _pieces(chunks)
    yield "]"


def _text_array(values: Iterable[str]) -> Iterator[str]:
    return _array(_scalar(value) for value in values)


def _stream_config(run: ExperimentRun) -> Iterator[str]:
    # The configuration record is bounded (one entry per instrument), so it is
    # encoded as one fragment instead of duplicating its field order here.
    yield _scalar(_config_record(run.config))


def _stream_pending_event(run: ExperimentRun, scheduled: ScheduledEvent) -> Iterator[str]:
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
    yield from _object(
        (
            # A typed envelope is a bounded record; its payload is already
            # canonical JSON and is small enough to encode as one fragment.
            ("event", _scalar(event.to_record())),
            ("name", _scalar(scheduled.name)),
            ("sequence", _scalar(scheduled.sequence)),
            ("tick", _scalar(scheduled.tick)),
        )
    )


def _stream_pending_events(run: ExperimentRun) -> Iterator[str]:
    yield from _array(
        _stream_pending_event(run, scheduled)
        for scheduled in run._kernel.queued_events
    )


def _stream_random(random_streams: SeededRandomStreams) -> Iterator[str]:
    # A generator state is bounded by its algorithm (MT19937 carries 625 words),
    # so one fragment per namespace is still O(1) in the run size.
    yield from _object(
        (
            ("python_state_version", _scalar(Random.VERSION)),
            (
                "streams",
                _object(
                    (
                        namespace,
                        _scalar(_json_state(random_streams._streams[namespace].getstate())),
                    )
                    for namespace in random_streams.namespaces
                ),
            ),
        )
    )


def _stream_equity_sample(sample: EquitySample) -> Iterator[str]:
    yield from _object(
        (
            ("equity_minor", _scalar(sample.point.equity_minor)),
            ("market_revision", _scalar(sample.market_revision)),
            ("tick", _scalar(sample.point.tick)),
        )
    )


def _stream_equity_samples(
    samples: dict[str, list[EquitySample]],
) -> Iterator[str]:
    yield from _object(
        (
            participant_id,
            _array(
                _stream_equity_sample(sample)
                for sample in participant_samples
            ),
        )
        for participant_id, participant_samples in sorted(samples.items())
    )


def _stream_kernel(run: ExperimentRun) -> Iterator[str]:
    kernel = run._kernel
    yield from _object(
        (
            ("events_executed", _scalar(kernel.events_executed)),
            ("next_sequence", _scalar(kernel.next_sequence)),
            ("now", _scalar(kernel.now)),
            ("pending_events", _stream_pending_events(run)),
        )
    )


def _stream_order(order: Order) -> Iterator[str]:
    yield from _object(
        (
            ("instrument_id", _scalar(order.instrument_id)),
            ("order_id", _scalar(order.order_id)),
            ("participant_id", _scalar(order.participant_id)),
            ("price_ticks", _scalar(order.price_ticks)),
            ("quantity", _scalar(order.quantity)),
            ("side", _scalar(order.side.value)),
            ("submitted_at", _scalar(order.submitted_at)),
        )
    )


def _stream_resting_order(item: tuple[Order, int, int]) -> Iterator[str]:
    order, remaining, sequence = item
    yield from _object(
        (
            ("order", _stream_order(order)),
            ("remaining", _scalar(remaining)),
            ("sequence", _scalar(sequence)),
        )
    )


def _resting_order_items(book: OrderBook) -> Iterator[Iterator[str]]:
    """Yield per-order chunk streams in checkpoint order, copying nothing.

    ``export_run_state`` sorts resting orders by ``sequence``. Orders are
    appended with a strictly increasing sequence and order ids are never
    reused, so the live mapping is normally already in sequence order; a single
    pass verifies that, and only a non-monotonic mapping pays for a sort. The
    sorted fallback allocates a pointer list, not a state copy.
    """
    # The book's own view yields resting orders in sequence order; asking for it
    # keeps this path independent of whether the book is a dict or a column store.
    for item in book.state_view().iter_resting():
        yield _stream_resting_order(item)


def _stream_book(book: OrderBook) -> Iterator[str]:
    yield from _object(
        (
            ("next_sequence", _scalar(book.state_view().next_sequence)),
            ("next_trade_number", _scalar(book.state_view().next_trade_number)),
            ("resting_orders", _array(_resting_order_items(book))),
        )
    )


def _stream_account(account: AccountState, fee_policy: str = LEGACY_FEE_POLICY) -> Iterator[str]:
    yield from _object(
        (
            ("account_id", _scalar(account.account_id)),
            ("cash_minor", _scalar(account.cash_minor)),
            *((("fee_remainder", _scalar(account.fee_remainder)),)
              if fee_policy == ACCOUNT_CARRY_FEE_POLICY else ()),
            (
                "positions",
                _object(
                    (asset, _scalar(quantity))
                    for asset, quantity in account.positions.items()
                ),
            ),
            ("reserved_cash_minor", _scalar(account.reserved_cash_minor)),
            (
                "reserved_positions",
                _object(
                    (asset, _scalar(quantity))
                    for asset, quantity in account.reserved_positions.items()
                ),
            ),
        )
    )


def _stream_reservation(reservation: OrderReservation) -> Iterator[str]:
    yield from _object(
        (
            ("cash_reserved_minor", _scalar(reservation.cash_reserved_minor)),
            ("instrument_id", _scalar(reservation.instrument_id)),
            ("limit_price_ticks", _scalar(reservation.limit_price_ticks)),
            ("order_id", _scalar(reservation.order_id)),
            ("participant_id", _scalar(reservation.participant_id)),
            ("remaining_quantity", _scalar(reservation.remaining_quantity)),
            ("side", _scalar(reservation.side.value)),
        )
    )


def _stream_posting(posting: JournalPosting) -> Iterator[str]:
    yield from _object(
        (
            ("account_id", _scalar(posting.account_id)),
            ("asset", _scalar(posting.asset)),
            ("delta", _scalar(posting.delta)),
        )
    )


def _stream_journal_entry(entry: JournalEntry) -> Iterator[str]:
    yield from _object(
        (
            ("entry_id", _scalar(entry.entry_id)),
            ("postings", _array(_stream_posting(posting) for posting in entry.postings)),
            ("reason", _scalar(entry.reason)),
            ("reference_id", _scalar(entry.reference_id)),
        )
    )


def _stream_journal(entries: Iterable[JournalEntry]) -> Iterator[str]:
    return _array(_stream_journal_entry(entry) for entry in entries)


def _stream_ledger(ledger: PortfolioLedger, *, include_journal: bool) -> Iterator[str]:
    fields: list[tuple[str, _Chunks]] = [
        (
            "accounts",
            _array(
                _stream_account(ledger._accounts[account_id], ledger.fee_policy)
                for account_id in sorted(ledger._accounts)
            ),
        ),
        ("entry_sequence", _scalar(ledger._entry_sequence)),
        ("fee_bps", _scalar(ledger.fee_bps)),
        *((("fee_policy", _scalar(ledger.fee_policy)),)
          if ledger.fee_policy != LEGACY_FEE_POLICY else ()),
        (
            "reservations",
            _array(
                _stream_reservation(reservation)
                for reservation in ledger.iter_reservations()
            ),
        ),
    ]
    if include_journal:
        fields.append(("journal", _stream_journal(ledger._journal)))
    else:
        # Reuse the shared digest so both paths hash the same journal bytes.
        fields.append(("journal_digest", _scalar(_journal_fingerprint(ledger._journal))))
        fields.append(("journal_externalized", _scalar(True)))
    yield from _object(fields)


def _stream_instrument_state(state: _InstrumentState) -> Iterator[str]:
    yield from _object(
        (
            ("cumulative_turnover_minor", _scalar(state.cumulative_turnover_minor)),
            ("cumulative_volume", _scalar(state.cumulative_volume)),
            ("halt_reason", _scalar(state.halt_reason)),
            ("high_price_ticks", _scalar(state.high_price_ticks)),
            ("last_price_ticks", _scalar(state.last_price_ticks)),
            ("last_trade_tick", _scalar(state.last_trade_tick)),
            ("low_price_ticks", _scalar(state.low_price_ticks)),
            ("open_price_ticks", _scalar(state.open_price_ticks)),
            ("trading_halted", _scalar(state.trading_halted)),
        )
    )


def _stream_market(market: Market, *, include_journal: bool) -> Iterator[str]:
    exchange = market._exchange
    yield from _object(
        (
            (
                "exchange",
                _object(
                    (
                        (
                            "books",
                            _object(
                                (
                                    instrument_id,
                                    _stream_book(exchange._books[instrument_id]),
                                )
                                for instrument_id in exchange.instrument_ids
                            ),
                        ),
                        (
                            "instrument_ids",
                            _text_array(exchange.instrument_ids),
                        ),
                        (
                            "ledger",
                            _stream_ledger(
                                exchange._ledger, include_journal=include_journal
                            ),
                        ),
                        (
                            "live_order_instrument",
                            _mapping(
                                exchange._live_order_instrument,
                                lambda order_id: _scalar(
                                    exchange._live_order_instrument[order_id]
                                ),
                            ),
                        ),
                        (
                            "seen_order_ids",
                            _text_array(exchange._sorted_seen_ids()),
                        ),
                    )
                ),
            ),
            (
                "instrument_states",
                _object(
                    (instrument_id, _stream_instrument_state(state))
                    for instrument_id, state in market._states.items()
                ),
            ),
            ("revision", _scalar(market._revision)),
        )
    )


def _stream_state(run: ExperimentRun, *, include_journal: bool) -> Iterator[str]:
    status = run.status
    if status is RunStatus.FAILED:
        raise CheckpointError("failed or quarantined runs cannot create checkpoints")
    yield from _object(
        (
            ("config", _stream_config(run)),
            ("config_fingerprint", _scalar(config_fingerprint(run.config))),
            ("equity_samples", _stream_equity_samples(run._equity_samples)),
            ("failure_reason", _scalar(run.failure_reason)),
            ("kernel", _stream_kernel(run)),
            (
                "market",
                _stream_market(run._market, include_journal=include_journal),
            ),
            ("next_equity_tick", _scalar(run._next_equity_tick)),
            ("participant_ids", _text_array(sorted(run._participant_ids))),
            ("random", _stream_random(run._random)),
            ("scenario_event_ids", _text_array(sorted(run._scenario_event_ids))),
            ("schema_version", _scalar(ACCOUNT_CARRY_CHECKPOINT_SCHEMA_VERSION
                                       if run.config.fee_policy == ACCOUNT_CARRY_FEE_POLICY
                                       else CHECKPOINT_SCHEMA_VERSION)),
            ("status", _scalar(status.value)),
        )
    )


def stream_state_chunks(
    run: ExperimentRun, *, include_journal: bool = False
) -> Iterator[bytes]:
    """Yield the canonical state JSON of ``run`` as bounded UTF-8 chunks.

    Concatenating every chunk reproduces, byte for byte,
    ``json.JSONEncoder(sort_keys=True, separators=(",", ":"),
    ensure_ascii=False, allow_nan=False).encode(
    export_run_state(run, include_journal=include_journal))``.

    The generator reads the live run structures; it never builds the state
    dictionary. ``CheckpointError`` is raised for the same conditions the export
    path rejects (failed run, opaque callback event, mismatched pending event),
    but a rejected stream may already have yielded earlier chunks: callers must
    discard a partial stream.
    """
    parts: list[str] = []
    size = 0
    for piece in _stream_state(run, include_journal=include_journal):
        parts.append(piece)
        size += len(piece)
        if size >= _CHUNK_TARGET_CHARS:
            yield "".join(parts).encode("utf-8")
            parts.clear()
            size = 0
    if parts:
        yield "".join(parts).encode("utf-8")


def stream_state_fingerprint(
    run: ExperimentRun, *, include_journal: bool = False
) -> str:
    """Hash ``stream_state_chunks`` incrementally without joining the chunks.

    Takes the run lock for the whole walk, the same scope ``export_state`` uses:
    the chunks are produced from live structures, so a concurrent submit must not
    land between two of them. ``stream_state_chunks`` stays lock-free because it is
    a generator, and holding the lock across a slow consumer would block the run.
    """
    digest = sha256()
    with run._lock:
        for chunk in stream_state_chunks(run, include_journal=include_journal):
            digest.update(chunk)
    return digest.hexdigest()

"""Differential tests for the streaming state fingerprint prototype.

The old verification path is ``_state_fingerprint(run.export_state(...))``; the
prototype is ``stream_state_fingerprint(run, ...)``, which renders the same
canonical JSON from the live structures without building the state dictionary.
Every assertion below compares the two paths byte for byte, on real runs that
cover both workload shapes, both journal modes, and the bounded records that
the state dictionary also carries (equity samples, pending scenario events, RNG
streams, halted instruments).
"""

from __future__ import annotations

import json
from random import Random

import pytest

from marketworld.benchmarks.checkpoints import _state_fingerprint
from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Order, Side
from marketworld.runs.checkpoint import CheckpointError
from marketworld.runs.experiment import ExperimentConfig, ExperimentRun
from marketworld.runs.state_stream import (
    stream_state_chunks,
    stream_state_fingerprint,
)
from marketworld.scenarios.events import (
    ScenarioEvent,
    default_scenario_event_registry,
)

INSTRUMENT = "ACME"
SECOND_INSTRUMENT = "BETA"
CANONICAL = {
    "sort_keys": True,
    "separators": (",", ":"),
    "ensure_ascii": False,
    "allow_nan": False,
}

# Resting and matched workloads at 200 / 2000 / 5000 actions, each with its own
# seed. Resting accumulates open orders; matched settles every crossing pair.
CASES = (
    pytest.param("resting", 200, 101, id="resting-200"),
    pytest.param("resting", 2000, 202, id="resting-2000"),
    pytest.param("resting", 5000, 303, id="resting-5000"),
    pytest.param("matched", 200, 404, id="matched-200"),
    pytest.param("matched", 2000, 505, id="matched-2000"),
    pytest.param("matched", 5000, 606, id="matched-5000"),
)
JOURNAL_MODES = (False, True)


def _config(seed: int, *, equity: bool = False, rich: bool = False) -> ExperimentConfig:
    instruments = (InstrumentSpec(INSTRUMENT, "Acme", initial_price_ticks=100),)
    if rich:
        instruments += (InstrumentSpec(SECOND_INSTRUMENT, "Beta 测试", initial_price_ticks=50),)
    return ExperimentConfig(
        run_id="stream-state",
        seed=seed,
        instruments=instruments,
        duration_ticks=100,
        fee_bps=10,
        equity_sample_interval_ticks=25 if equity else None,
    )


def _submit(
    run: ExperimentRun,
    order_id: str,
    participant_id: str,
    side: Side,
    price: int,
    instrument_id: str = INSTRUMENT,
) -> None:
    run.submit_order(
        Order(
            order_id=order_id,
            participant_id=participant_id,
            instrument_id=instrument_id,
            side=side,
            price_ticks=price,
            quantity=1,
            submitted_at=run.current_tick,
        )
    )


def _build(workload: str, actions: int, seed: int) -> ExperimentRun:
    """Build one deterministic run; resting and matched differ only in prices."""
    run = ExperimentRun(_config(seed))
    run.register_participant("buyer", cash_minor=10**9)
    run.register_participant("seller", positions={INSTRUMENT: 10**6})
    run.start()
    for index in range(actions):
        side = Side.SELL if index % 2 == 0 else Side.BUY
        participant = "seller" if side is Side.SELL else "buyer"
        if workload == "matched":
            price = 100
        elif workload == "resting":
            price = 101 if side is Side.SELL else 99
        else:  # pragma: no cover - guards the parameter table
            raise ValueError(f"unknown workload: {workload}")
        _submit(run, f"{workload}-{index}", participant, side, price)
    return run


def _build_rich(seed: int) -> ExperimentRun:
    """A run that also carries samples, a pending event, RNG state, and halt data."""
    run = ExperimentRun(_config(seed, equity=True, rich=True))
    run.register_participant("buyer-甲", cash_minor=10**9)
    run.register_participant(
        "seller-乙", positions={INSTRUMENT: 10**6, SECOND_INSTRUMENT: 10**6}
    )
    run.schedule_scenario_event(
        ScenarioEvent(
            "halt-1",
            "market.trading_halt",
            1,
            90,
            {"instrument_id": INSTRUMENT, "halted": True, "reason": "测试停牌"},
        ),
        default_scenario_event_registry(),
    )
    run.start()
    for index in range(40):
        instrument_id = INSTRUMENT if index % 2 == 0 else SECOND_INSTRUMENT
        side = Side.SELL if index % 4 < 2 else Side.BUY
        participant = "seller-乙" if side is Side.SELL else "buyer-甲"
        _submit(
            run,
            f"rich-{index}",
            participant,
            side,
            105 if side is Side.SELL else 95,
            instrument_id,
        )
    run.cancel_order("rich-0")
    # Draw from a namespace so the exported RNG state is not an empty mapping.
    run.random_stream("test.noise").random()
    run.random_stream("test.noise").randint(0, 1000)
    # Advance with sampling enabled, stopping before the pending halt event.
    run.advance(50)
    run.set_trading_halt(INSTRUMENT, True, "测试停牌")
    return run


def _reference(run: ExperimentRun, *, include_journal: bool) -> tuple[dict[str, object], bytes]:
    state = run.export_state(include_journal=include_journal)
    encoded = json.dumps(state, **CANONICAL).encode("utf-8")
    return state, encoded


def _stream(run: ExperimentRun, *, include_journal: bool) -> bytes:
    return b"".join(stream_state_chunks(run, include_journal=include_journal))


def _old_fingerprint(run: ExperimentRun, *, include_journal: bool) -> str:
    return _state_fingerprint(run.export_state(include_journal=include_journal))


def _new_fingerprint(run: ExperimentRun, *, include_journal: bool) -> str:
    return stream_state_fingerprint(run, include_journal=include_journal)


@pytest.mark.parametrize("include_journal", JOURNAL_MODES)
@pytest.mark.parametrize(("workload", "actions", "seed"), CASES)
def test_stream_matches_export_byte_for_byte(
    workload: str, actions: int, seed: int, include_journal: bool
) -> None:
    run = _build(workload, actions, seed)
    state, expected = _reference(run, include_journal=include_journal)
    chunks = list(stream_state_chunks(run, include_journal=include_journal))

    assert chunks, "the streaming path must produce payload"
    assert all(isinstance(chunk, bytes) and chunk for chunk in chunks)
    actual = b"".join(chunks)
    assert actual == expected
    assert len(actual) == len(expected)
    assert sum(len(chunk) for chunk in chunks) == len(expected)
    # Structure equality produces a readable failure if the bytes ever diverge.
    assert json.loads(actual) == state

    assert _old_fingerprint(run, include_journal=include_journal) == _state_fingerprint(state)
    assert _new_fingerprint(run, include_journal=include_journal) == _state_fingerprint(state)


def test_journal_modes_are_structurally_distinct() -> None:
    run = _build("matched", 200, 909)
    without = _stream(run, include_journal=False)
    with_journal = _stream(run, include_journal=True)
    assert without != with_journal
    assert b'"journal_externalized":true' in without
    assert b'"journal_digest":"' in without
    assert b'"journal":[' in with_journal
    assert b'"journal_externalized"' not in with_journal
    assert _new_fingerprint(run, include_journal=False) != _new_fingerprint(
        run, include_journal=True
    )


@pytest.mark.parametrize("include_journal", JOURNAL_MODES)
@pytest.mark.parametrize(("workload", "actions", "seed"), CASES)
def test_two_independent_runs_agree_on_bytes_and_length(
    workload: str, actions: int, seed: int, include_journal: bool
) -> None:
    first = _build(workload, actions, seed)
    second = _build(workload, actions, seed)
    _, first_reference = _reference(first, include_journal=include_journal)
    _, second_reference = _reference(second, include_journal=include_journal)
    first_stream = _stream(first, include_journal=include_journal)
    second_stream = _stream(second, include_journal=include_journal)

    assert len(first_reference) == len(second_reference)
    assert len(first_stream) == len(second_stream)
    assert len(first_stream) == len(first_reference)
    assert first_reference == second_reference
    assert first_stream == second_stream
    assert _old_fingerprint(first, include_journal=include_journal) == _old_fingerprint(
        second, include_journal=include_journal
    )
    assert _new_fingerprint(first, include_journal=include_journal) == _new_fingerprint(
        second, include_journal=include_journal
    )


def test_negative_control_remaining_field() -> None:
    """Mutating one field must move both paths and keep them in agreement."""
    run = _build("resting", 400, 707)
    before_old = _old_fingerprint(run, include_journal=False)
    before_new = _new_fingerprint(run, include_journal=False)
    assert before_old == before_new

    book = run._market._exchange._books[INSTRUMENT]
    resting_id = next(iter(book._resting))
    book._resting[resting_id].remaining -= 1

    after_old = _old_fingerprint(run, include_journal=False)
    after_new = _new_fingerprint(run, include_journal=False)
    assert after_old != before_old, "the old path must observe the mutation"
    assert after_new != before_new, "the new path must observe the mutation"
    assert after_old == after_new


def test_negative_control_price_field() -> None:
    """A price change in the reservation ledger must move both paths equally."""
    run = _build("resting", 400, 808)
    ledger = run._market._exchange._ledger
    reservation_id = next(
        order_id
        for order_id, reservation in ledger._reservations.items()
        if reservation.side is Side.BUY
    )
    before_old = _old_fingerprint(run, include_journal=False)
    before_new = _new_fingerprint(run, include_journal=False)
    assert before_old == before_new
    assert ledger._reservations[reservation_id].limit_price_ticks == 99

    ledger._reservations[reservation_id].limit_price_ticks += 1

    after_old = _old_fingerprint(run, include_journal=False)
    after_new = _new_fingerprint(run, include_journal=False)
    assert after_old != before_old
    assert after_new != before_new
    assert after_old == after_new


def test_negative_control_account_balance() -> None:
    """A ledger-only change must move both paths and keep them in agreement."""
    run = _build("matched", 200, 111)
    before_old = _old_fingerprint(run, include_journal=True)
    before_new = _new_fingerprint(run, include_journal=True)
    assert before_old == before_new

    ledger = run._market._exchange._ledger
    ledger._accounts["SYSTEM:FEES"].cash_minor += 1

    after_old = _old_fingerprint(run, include_journal=True)
    after_new = _new_fingerprint(run, include_journal=True)
    assert after_old != before_old
    assert after_new != before_new
    assert after_old == after_new


def test_distinct_states_do_not_share_a_fingerprint() -> None:
    """The differential assertion is not vacuous: different states must differ."""
    small = _build("resting", 200, 121)
    larger = _build("resting", 201, 121)
    assert _new_fingerprint(small, include_journal=False) != _new_fingerprint(
        larger, include_journal=False
    )
    assert _old_fingerprint(small, include_journal=False) != _old_fingerprint(
        larger, include_journal=False
    )
    # And each state still agrees between the two paths.
    for run in (small, larger):
        assert _old_fingerprint(run, include_journal=False) == _new_fingerprint(
            run, include_journal=False
        )


def test_stream_is_chunked_at_scale() -> None:
    """The prototype streams: a large state arrives as many bounded chunks."""
    run = _build("resting", 5000, 131)
    chunks = list(stream_state_chunks(run, include_journal=False))
    assert len(chunks) > 10
    assert max(len(chunk) for chunk in chunks) < 128 * 1024
    assert sum(len(chunk) for chunk in chunks) == len(_reference(run, include_journal=False)[1])


@pytest.mark.parametrize("include_journal", JOURNAL_MODES)
def test_rich_state_matches_export_byte_for_byte(include_journal: bool) -> None:
    run = _build_rich(141)
    # Prove the rich branches are actually populated before comparing bytes.
    assert run._equity_samples
    assert run._kernel.queued_events
    assert run._random.namespaces
    assert run._market._states[INSTRUMENT].trading_halted
    assert len(run.instrument_ids) == 2

    state, expected = _reference(run, include_journal=include_journal)
    actual = _stream(run, include_journal=include_journal)
    assert actual == expected
    assert json.loads(actual) == state
    assert _old_fingerprint(run, include_journal=include_journal) == _new_fingerprint(
        run, include_journal=include_journal
    )
    # ensure_ascii=False is part of the contract: raw UTF-8, no \u escapes.
    assert "测试停牌".encode() in actual
    assert b"\\u6d4b" not in actual
    pending = json.loads(actual)["kernel"]["pending_events"]
    assert pending and pending[0]["event"]["event_type"] == "market.trading_halt"
    assert json.loads(actual)["random"]["streams"]["test.noise"][0] == Random.VERSION


def test_stream_never_calls_the_export_builder(monkeypatch: pytest.MonkeyPatch) -> None:
    """The streaming path must not be able to build the state dictionary."""
    run = _build("resting", 400, 171)
    expected = _stream(run, include_journal=False)
    expected_fingerprint = _state_fingerprint(_reference(run, include_journal=False)[0])

    def _forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("streaming must not call export_run_state")

    from marketworld.runs import checkpoint as checkpoint_module

    monkeypatch.setattr(checkpoint_module, "export_run_state", _forbidden)
    actual = _stream(run, include_journal=False)
    assert actual == expected
    assert _new_fingerprint(run, include_journal=False) == expected_fingerprint


@pytest.mark.parametrize("workload", ["resting", "matched"])
def test_restored_state_streams_identically(workload: str) -> None:
    """A restored run is a second object graph for the same state."""
    run = _build(workload, 2000, 181)
    state = run.export_state(include_journal=True)
    restored = ExperimentRun.from_state(
        run.config, state, default_scenario_event_registry()
    )
    for include_journal in JOURNAL_MODES:
        assert _stream(restored, include_journal=include_journal) == _stream(
            run, include_journal=include_journal
        )
        assert _old_fingerprint(
            restored, include_journal=include_journal
        ) == _old_fingerprint(run, include_journal=include_journal)
        assert _new_fingerprint(
            restored, include_journal=include_journal
        ) == _new_fingerprint(run, include_journal=include_journal)


def test_failed_run_is_rejected_by_both_paths() -> None:
    run = _build("resting", 20, 151)
    run.mark_failed("boom")
    with pytest.raises(CheckpointError):
        run.export_state(include_journal=False)
    with pytest.raises(CheckpointError):
        list(stream_state_chunks(run, include_journal=False))


def test_opaque_callback_event_is_rejected_by_both_paths() -> None:
    run = _build("resting", 20, 161)
    run.schedule_event(90, "opaque", lambda _: None)
    with pytest.raises(CheckpointError):
        run.export_state(include_journal=False)
    with pytest.raises(CheckpointError):
        list(stream_state_chunks(run, include_journal=False))


def test_the_fingerprint_waits_for_a_held_run_lock() -> None:
    """The stream reads live structures, so it must not run beside a submit."""
    import threading

    run = _build("resting", 40, 11)
    done = threading.Event()
    results: list[str] = []

    def hasher() -> None:
        results.append(stream_state_fingerprint(run))
        done.set()

    with run._lock:
        thread = threading.Thread(target=hasher, daemon=True)
        thread.start()
        assert not done.wait(0.3), "fingerprint ran while the run lock was held"

    thread.join(timeout=10)
    assert done.is_set()
    assert results and results[0] == _new_fingerprint(run, include_journal=False)


@pytest.mark.parametrize("workload", ["matched", "resting", "multi-cancel"])
@pytest.mark.parametrize("include_journal", [False, True])
def test_compact_stream_preserves_order_history(workload: str, include_journal: bool) -> None:
    from marketworld.market.exchange import use_compact_backends

    def build() -> ExperimentRun:
        return _build_rich(17) if workload == "multi-cancel" else _build(workload, 20, 17)

    expected = _stream(build(), include_journal=include_journal)
    use_compact_backends(True)
    try:
        run = build()
    finally:
        use_compact_backends(False)
    assert _reference(run, include_journal=include_journal)[1] == expected
    assert _stream(run, include_journal=include_journal) == expected


@pytest.mark.parametrize("consume", [True, False])
def test_compact_checkpoint_continuation(consume: bool) -> None:
    from marketworld.market.compact_book import CompactOrderBook
    from marketworld.market.exchange import use_compact_backends
    from marketworld.runs.checkpoint import restore_run_state

    reference = ExperimentRun(_config(9, rich=True))
    reference.register_participant("buyer", cash_minor=10**9)
    reference.register_participant("seller", positions={INSTRUMENT: 100})
    reference.start()
    for key in ("filled", "cancelled", "first", "second"):
        _submit(reference, key, "seller", Side.SELL, 100)
    _submit(reference, "take", "buyer", Side.BUY, 100)
    reference.cancel_order("cancelled")
    state = reference.export_state()
    rows = state["market"]["exchange"]["books"][INSTRUMENT]["resting_orders"]
    rows.reverse()
    use_compact_backends(True)
    try:
        restored = restore_run_state(
            ExperimentRun, reference.config, state, default_scenario_event_registry(),
            consume_state=consume,
        )
    finally:
        use_compact_backends(False)
    if not consume:
        assert rows[0]["order"]["order_id"] == "second"
    assert all(
        isinstance(book, CompactOrderBook)
        for book in restored._market._exchange._books.values()
    )
    assert restored.export_state() == reference.export_state()
    from marketworld.market.compact_ledger import CompactLedger

    exchange = restored._market._exchange
    assert isinstance(exchange._ledger, CompactLedger)
    assert not exchange._restore_id_history({"filled", "cancelled", "first", "take"})
    assert restored.export_state() == reference.export_state()
    for key in ("filled", "cancelled", "first", "take"):
        with pytest.raises(ValueError, match="duplicate order id"):
            _submit(restored, key, "buyer", Side.BUY, 100, SECOND_INSTRUMENT)
    for run in (reference, restored):
        _submit(run, "third", "seller", Side.SELL, 100)
        _submit(run, "next", "buyer", Side.BUY, 100)
        run.cancel_order("second")
    assert restored.export_state() == reference.export_state()
    assert _stream(restored, include_journal=True) == _stream(reference, include_journal=True)
    reopened = ExperimentRun.from_state(
        reference.config, restored.export_state(), default_scenario_event_registry()
    )
    assert reopened.export_state() == reference.export_state()


def test_compact_mixed_price_recovery_keeps_price_then_time_priority() -> None:
    from marketworld.market.exchange import use_compact_backends

    reference = ExperimentRun(_config(9))
    reference.register_participant("buyer", cash_minor=10**9)
    reference.register_participant("seller", positions={INSTRUMENT: 100})
    reference.start()
    for i, price in enumerate((106, 105, 105, 104)):
        _submit(reference, f"sell-{i}", "seller", Side.SELL, price)
        _submit(reference, f"buy-{i}", "buyer", Side.BUY, 200 - price)
    state = reference.export_state()
    state["market"]["exchange"]["books"][INSTRUMENT]["resting_orders"].reverse()
    use_compact_backends(True)
    try:
        restored = ExperimentRun.from_state(
            reference.config, state, default_scenario_event_registry()
        )
    finally:
        use_compact_backends(False)
    for i in range(4):
        for run in (reference, restored):
            _submit(run, f"take-ask-{i}", "buyer", Side.BUY, 106)
            _submit(run, f"take-bid-{i}", "seller", Side.SELL, 94)
        assert restored.export_state() == reference.export_state()


def test_recovery_rejects_non_text_extra_keys() -> None:
    from marketworld.runs.checkpoint import CheckpointError

    run = _build("resting", 2, 17)
    state = run.export_state()
    row = state["market"]["exchange"]["books"][INSTRUMENT]["resting_orders"][0]
    row[42] = "extra"
    with pytest.raises(CheckpointError, match="resting order must be an object"):
        ExperimentRun.from_state(run.config, state, default_scenario_event_registry())

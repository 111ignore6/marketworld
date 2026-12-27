import json
from copy import deepcopy
from io import BytesIO

import pytest

from marketworld.market.instruments import InstrumentSpec
from marketworld.market.models import Order, Side
from marketworld.runs.checkpoint import (
    ZSTD_CHECKPOINT_COMPRESSION,
    CheckpointError,
    checkpoint_uncompressed_size,
    decode_checkpoint,
    encode_checkpoint,
    restore_run_state,
)
from marketworld.runs.experiment import ExperimentConfig, ExperimentRun
from marketworld.scenarios.events import (
    ScenarioEvent,
    ScenarioEventRegistry,
    default_scenario_event_registry,
)
from marketworld.storage.stage_profile import StageProfiler


def make_config() -> ExperimentConfig:
    return ExperimentConfig(
        run_id="checkpoint-run",
        seed=20261201,
        instruments=(
            InstrumentSpec(
                instrument_id="ACME",
                name="Acme Corp",
                lot_size=1,
                min_price_ticks=1,
                max_price_ticks=10_000,
                initial_price_ticks=100,
            ),
        ),
        duration_ticks=20,
        fee_bps=100,
        equity_sample_interval_ticks=2,
    )


def make_running_run() -> tuple[ExperimentRun, ScenarioEventRegistry]:
    registry = default_scenario_event_registry()
    run = ExperimentRun(make_config())
    run.register_participant("buyer", cash_minor=10_000)
    run.register_participant("seller", positions={"ACME": 3})
    run.schedule_scenario_event(
        ScenarioEvent(
            event_id="halt-at-six",
            event_type="market.trading_halt",
            schema_version=1,
            tick=6,
            payload={
                "instrument_id": "ACME",
                "halted": True,
                "reason": "scheduled checkpoint test",
            },
        ),
        registry,
    )
    run.start()
    run.random_stream("scenario.price").random()
    run.random_stream("scenario.price").randrange(1, 100)
    run.random_stream("news").getrandbits(64)
    run.submit_order(Order("ask-1", "seller", "ACME", Side.SELL, 100, 2, 0))
    run.submit_order(Order("bid-1", "buyer", "ACME", Side.BUY, 100, 1, 0))
    run.advance(4)
    return run, registry


def test_checkpoint_round_trip_preserves_state_and_future_behavior() -> None:
    original, registry = make_running_run()
    state = original.export_state()
    encoded = encode_checkpoint(state)
    restored = type(original).from_state(
        original.config, decode_checkpoint(encoded), registry
    )

    assert restored.export_state() == state
    assert restored.snapshot("ACME") == original.snapshot("ACME")
    assert restored.account("buyer") == original.account("buyer")
    assert restored.account("seller") == original.account("seller")
    assert restored._market.journal == original._market.journal
    assert restored.equity_samples("buyer") == original.equity_samples("buyer")
    assert restored.equity_samples("seller") == original.equity_samples("seller")
    assert restored._market.journal == original._market.journal
    assert restored.random_stream("scenario.price").random() == (
        original.random_stream("scenario.price").random()
    )
    assert restored.random_stream("news").getrandbits(64) == (
        original.random_stream("news").getrandbits(64)
    )

    original_cancel = original.cancel_order("ask-1", participant_id="seller")
    restored_cancel = restored.cancel_order("ask-1", participant_id="seller")
    assert restored_cancel == original_cancel
    assert restored.advance(10) == original.advance(10)


def test_compact_index_lab_restores_market_and_future_behavior() -> None:
    pytest.importorskip("zstandard")
    from marketworld.runs.checkpoint_index_lab import (
        decode_compact_checkpoint,
        encode_compact_checkpoint,
    )

    original, registry = make_running_run()
    state = original.export_state()
    envelope = {"run_state": state}
    decoded = decode_compact_checkpoint(encode_compact_checkpoint(envelope))
    restored = type(original).from_state(original.config, decoded["run_state"], registry)
    assert restored.export_state() == state
    assert restored.cancel_order("ask-1", participant_id="seller") == original.cancel_order(
        "ask-1", participant_id="seller"
    )
    assert restored.advance(10) == original.advance(10)


def test_compact_reservation_lab_preserves_partial_orders_and_settlement() -> None:
    pytest.importorskip("zstandard")
    from marketworld.runs.checkpoint_reservation_lab import (
        decode_compact_reservation_checkpoint,
        encode_compact_reservation_checkpoint,
    )

    original, registry = make_running_run()
    original.submit_order(Order("bid-open", "buyer", "ACME", Side.BUY, 90, 2, 4))
    state = original.export_state()
    decoded = decode_compact_reservation_checkpoint(
        encode_compact_reservation_checkpoint({"run_state": state})
    )
    restored = type(original).from_state(original.config, decoded["run_state"], registry)
    assert restored.export_state() == state
    assert restored.cancel_order("bid-open", participant_id="buyer") == original.cancel_order(
        "bid-open", participant_id="buyer"
    )
    assert restored.cancel_order("ask-1", participant_id="seller") == original.cancel_order(
        "ask-1", participant_id="seller"
    )
    assert restored.export_state() == original.export_state()
    assert restored.snapshot("ACME") == original.snapshot("ACME")
    assert restored.account("buyer") == original.account("buyer")
    assert restored.account("seller") == original.account("seller")
    assert restored.equity_samples("buyer") == original.equity_samples("buyer")
    assert restored.equity_samples("seller") == original.equity_samples("seller")


def test_checkpoint_is_deterministic_and_rejects_opaque_pending_callbacks() -> None:
    run, _ = make_running_run()
    first = encode_checkpoint(run.export_state())
    second = encode_checkpoint(run.export_state())
    assert first == second

    run.schedule_event(12, "non-durable-test-callback", lambda _: None)
    with pytest.raises(CheckpointError, match="opaque callback"):
        run.export_state()


def test_zstandard_checkpoint_round_trip_is_deterministic_and_bounded() -> None:
    pytest.importorskip("zstandard")
    state: dict[str, object] = {
        "large_integer": 2**100,
        "unicode": "MarketWorld 市场状态",
        "nested": {"sequence": 7, "values": [None, True, "value"]},
    }

    first = encode_checkpoint(state, ZSTD_CHECKPOINT_COMPRESSION)
    second = encode_checkpoint(state, ZSTD_CHECKPOINT_COMPRESSION)

    assert first == second
    assert decode_checkpoint(first) == state
    assert decode_checkpoint(first, ZSTD_CHECKPOINT_COMPRESSION) == state
    canonical = json.dumps(
        state, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")
    assert checkpoint_uncompressed_size(first, ZSTD_CHECKPOINT_COMPRESSION) == len(
        canonical
    )
    with pytest.raises(CheckpointError, match="not finite JSON"):
        encode_checkpoint({"not_finite": float("nan")}, ZSTD_CHECKPOINT_COMPRESSION)
    with pytest.raises(CheckpointError):
        decode_checkpoint(first[:-1], ZSTD_CHECKPOINT_COMPRESSION)
    with pytest.raises(CheckpointError):
        decode_checkpoint(first + b"trailing", ZSTD_CHECKPOINT_COMPRESSION)
    corrupted = bytearray(first)
    corrupted[-1] ^= 1
    with pytest.raises(CheckpointError):
        decode_checkpoint(bytes(corrupted), ZSTD_CHECKPOINT_COMPRESSION)
    undersized = first[:8] + (1).to_bytes(4, "big") + first[12:]
    with pytest.raises(CheckpointError):
        decode_checkpoint(undersized, ZSTD_CHECKPOINT_COMPRESSION)

    zstandard = pytest.importorskip("zstandard")
    parameters = zstandard.ZstdCompressionParameters.from_level(
        3, window_log=27, write_checksum=1,
    )
    output = BytesIO()
    with zstandard.ZstdCompressor(
        compression_params=parameters,
    ).stream_writer(output, closefd=False) as writer:
        writer.write(b"{}")
    oversized_window = first[:8] + (2).to_bytes(4, "big") + output.getvalue()
    with pytest.raises(CheckpointError, match="window budget"):
        decode_checkpoint(oversized_window, ZSTD_CHECKPOINT_COMPRESSION)


def test_checkpoint_rejects_configuration_and_state_tampering() -> None:
    run, registry = make_running_run()
    state = run.export_state()

    wrong_config = ExperimentConfig(
        run_id="checkpoint-run",
        seed=20261202,
        instruments=run.config.instruments,
        duration_ticks=20,
        fee_bps=100,
        equity_sample_interval_ticks=2,
    )
    with pytest.raises(CheckpointError, match="configuration"):
        ExperimentRun.from_state(wrong_config, state, registry)

    tampered = deepcopy(state)
    market = tampered["market"]
    assert isinstance(market, dict)
    exchange = market["exchange"]
    assert isinstance(exchange, dict)
    ledger = exchange["ledger"]
    assert isinstance(ledger, dict)
    accounts = ledger["accounts"]
    assert isinstance(accounts, list)
    buyer = next(item for item in accounts if item["account_id"] == "buyer")
    buyer["cash_minor"] += 1
    with pytest.raises(CheckpointError, match="cash balance does not reconcile"):
        ExperimentRun.from_state(run.config, tampered, registry)


def test_checkpoint_rejects_unknown_schema_and_corrupt_compressed_data() -> None:
    run, registry = make_running_run()
    state = run.export_state()
    state["schema_version"] = 99
    with pytest.raises(CheckpointError, match="schema version"):
        ExperimentRun.from_state(run.config, state, registry)

    encoded = encode_checkpoint(run.export_state())
    with pytest.raises(CheckpointError):
        decode_checkpoint(encoded[:-2])


def test_checkpoint_rejects_mismatched_live_order_and_reservation() -> None:
    run, registry = make_running_run()
    state = run.export_state()
    tampered = deepcopy(state)
    market = tampered["market"]
    assert isinstance(market, dict)
    exchange = market["exchange"]
    assert isinstance(exchange, dict)
    ledger = exchange["ledger"]
    assert isinstance(ledger, dict)
    reservations = ledger["reservations"]
    assert isinstance(reservations, list)
    reservations[0]["remaining_quantity"] += 1
    with pytest.raises(
        CheckpointError,
        match="reservations do not reconcile|reservation does not match",
    ):
        ExperimentRun.from_state(run.config, tampered, registry)


def test_checkpoint_restore_consumes_decoded_records_without_changing_state() -> None:
    original, registry = make_running_run()
    expected = original.export_state()
    decoded = decode_checkpoint(encode_checkpoint(expected))

    restored = restore_run_state(
        ExperimentRun,
        original.config,
        decoded,
        registry,
        consume_state=True,
    )

    assert restored.export_state() == expected
    assert decoded == {}


def test_externalized_journal_checkpoint_rebuilds_and_verifies_from_source(
    tmp_path,
) -> None:
    original, registry = make_running_run()
    expected = original.export_state()
    externalized = original.export_state(include_journal=False)
    market = externalized["market"]
    assert isinstance(market, dict)
    exchange = market["exchange"]
    assert isinstance(exchange, dict)
    ledger = exchange["ledger"]
    assert isinstance(ledger, dict)
    assert ledger["journal_externalized"] is True
    assert "journal" not in ledger

    with pytest.raises(CheckpointError, match="reconstruction source"):
        restore_run_state(
            ExperimentRun,
            original.config,
            deepcopy(externalized),
            registry,
            consume_state=True,
        )

    profiler = StageProfiler(tmp_path, sample_interval_seconds=60)
    with profiler:
        restored = restore_run_state(
            ExperimentRun,
            original.config,
            deepcopy(externalized),
            registry,
            consume_state=True,
            journal_source=iter(original._market.journal),
        )
    assert restored.export_state() == expected
    assert restored._market.journal == original._market.journal
    report = profiler.report()
    assert report["journal_source_apply"]["calls"] == 1
    assert report["journal_source_digest_verify"]["calls"] == 1
    assert report["journal_balance_reconcile"]["calls"] == 1
    assert report["account_reservation_balance_reconcile"]["calls"] == 1
    assert report["live_order_reservation_reconcile"]["calls"] == 1

    tampered = deepcopy(externalized)
    tampered_market = tampered["market"]
    assert isinstance(tampered_market, dict)
    tampered_exchange = tampered_market["exchange"]
    assert isinstance(tampered_exchange, dict)
    tampered_ledger = tampered_exchange["ledger"]
    assert isinstance(tampered_ledger, dict)
    tampered_ledger["journal_digest"] = "0" * 64
    with pytest.raises(CheckpointError, match="fingerprint"):
        restore_run_state(
            ExperimentRun,
            original.config,
            tampered,
            registry,
            consume_state=True,
            journal_source=iter(original._market.journal),
        )


@pytest.mark.parametrize(
    ("corruption", "message"),
    [
        ("cash", "cash balance does not reconcile"),
        ("reservation", "position reservations do not reconcile"),
    ],
)
def test_externalized_journal_rejects_balance_or_reservation_mismatch_with_valid_digest(
    corruption: str, message: str,
) -> None:
    original, registry = make_running_run()
    state = original.export_state(include_journal=False)
    market = state["market"]
    assert isinstance(market, dict)
    exchange = market["exchange"]
    assert isinstance(exchange, dict)
    ledger = exchange["ledger"]
    assert isinstance(ledger, dict)
    accounts = ledger["accounts"]
    assert isinstance(accounts, list)

    if corruption == "cash":
        buyer = next(account for account in accounts if account["account_id"] == "buyer")
        buyer["cash_minor"] += 1
    else:
        seller = next(account for account in accounts if account["account_id"] == "seller")
        seller["reserved_positions"]["ACME"] += 1

    # The digest still matches the original journal source. Rejecting this state
    # therefore exercises independent account and reservation reconciliation.
    with pytest.raises(CheckpointError, match=message):
        restore_run_state(
            ExperimentRun,
            original.config,
            state,
            registry,
            consume_state=True,
            journal_source=iter(original._market.journal),
        )


def test_checkpoint_rejects_ledger_fee_policy_mismatch() -> None:
    run, registry = make_running_run()
    tampered = deepcopy(run.export_state())
    market = tampered["market"]
    assert isinstance(market, dict)
    exchange = market["exchange"]
    assert isinstance(exchange, dict)
    ledger = exchange["ledger"]
    assert isinstance(ledger, dict)
    ledger["fee_bps"] = 0

    with pytest.raises(CheckpointError, match="fee rate"):
        ExperimentRun.from_state(run.config, tampered, registry)


def test_bounded_checkpoint_size_fragments_match_standard_json_and_compressed_bytes(monkeypatch):
    import json

    import marketworld.runs.checkpoint as checkpoint

    state = {
        "unicode": "中文🐉\n\t\x00\\\"",
        "large": [
            {"t": index, "equity": index * 123456789, "nested": [True, None, -0.0, "测试"]}
            for index in range(6000)
        ],
        "large_map": {f"symbol-{i:03}": [i, i * 2] for i in range(270)},
        "large_string": "\n中" * 35000,
        "tuple": (1, 2, ("x", 3.25)),
        "non_string_keys": {1: "one", 2: "two"},
        "deep": [[[[[[[1, 2, 3]]]]]]],
    }
    encoder = checkpoint._checkpoint_json_encoder()
    expected = json.dumps(
        state, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")
    assert b"".join(checkpoint._checkpoint_json_chunks(state, encoder)) == expected
    assert checkpoint._checkpoint_json_size(state) == len(expected)
    accelerated = checkpoint.encode_checkpoint(state, checkpoint.ZSTD_CHECKPOINT_COMPRESSION)
    with monkeypatch.context() as patch:
        patch.setattr(
            checkpoint, "_checkpoint_json_size",
            lambda value: sum(len(chunk.encode("utf-8")) for chunk in encoder.iterencode(value)),
        )
        reference = checkpoint.encode_checkpoint(state, checkpoint.ZSTD_CHECKPOINT_COMPRESSION)
    assert accelerated == reference
    assert checkpoint.checkpoint_uncompressed_size(accelerated) == len(expected)


def test_checkpoint_size_prepass_preserves_exact_cap_and_invalid_json(monkeypatch):
    import marketworld.runs.checkpoint as checkpoint

    value = {"value": "中文🐉" * 128}
    original = checkpoint._checkpoint_json_size(value)
    monkeypatch.setattr(checkpoint, "MAX_CHECKPOINT_BYTES", original)
    assert checkpoint._checkpoint_json_size(value) == original
    monkeypatch.setattr(checkpoint, "MAX_CHECKPOINT_BYTES", original - 1)
    with pytest.raises(checkpoint.CheckpointSizeBudgetError):
        checkpoint._checkpoint_json_size(value)
    monkeypatch.setattr(checkpoint, "MAX_CHECKPOINT_BYTES", 64 * 1024 * 1024)
    circular = []
    circular.append(circular)
    for invalid in ({"x": circular}, {"x": float("inf")}, {"x": object()}, {"x": "\ud800"}):
        with pytest.raises(checkpoint.CheckpointError):
            checkpoint._checkpoint_json_size(invalid)


@pytest.mark.parametrize("level", [1, 3, 9, 19, 22])
def test_grouped_zstd_writes_preserve_exact_bytes_against_legacy_stream(monkeypatch, level):
    from random import Random

    import zstandard

    import marketworld.runs.checkpoint as checkpoint

    if not checkpoint._checkpoint_grouped_writes_supported(zstandard):
        pytest.skip("unknown checkpoint codec/runtime uses the legacy writer")
    rng = Random(21)
    states = (
        {},
        {"unicode": "中文\n\t\x00🐉\\\"", "finite": [-0.0, 1e-20, 1e20], "key": {1: "x"}},
        {
            "samples": [{"tick": i, "equity_minor": rng.randrange(10**9),
                         "market_revision": i * 10} for i in range(8000)],
            "entropy": rng.randbytes(131091).hex(),
            "large_unicode": "数据🐉" * 32769,
        },
    )
    for state in states:
        optimized = checkpoint.encode_checkpoint(
            state, checkpoint.ZSTD_CHECKPOINT_COMPRESSION, zstd_level=level,
        )
        with monkeypatch.context() as patch:
            patch.setattr(checkpoint, "_checkpoint_grouped_writes_supported", lambda _: False)
            legacy = checkpoint.encode_checkpoint(
                state, checkpoint.ZSTD_CHECKPOINT_COMPRESSION, zstd_level=level,
            )
        assert optimized == legacy
        assert checkpoint.checkpoint_uncompressed_size(optimized) == (
            checkpoint._checkpoint_json_size(state)
        )


def test_grouped_zstd_unknown_codec_falls_back_and_budget_is_unchanged(monkeypatch):
    from types import SimpleNamespace

    import marketworld.runs.checkpoint as checkpoint

    assert not checkpoint._checkpoint_grouped_writes_supported(SimpleNamespace(
        __version__="future", ZSTD_VERSION=(1, 6, 0), backend="cext",
    ))
    assert not checkpoint._checkpoint_grouped_writes_supported(SimpleNamespace(
        __version__="0.26.0", ZSTD_VERSION=(1, 6, 0), backend="cffi",
    ))
    value = {"samples": [{"tick": i, "equity_minor": 10} for i in range(1024)]}
    count = checkpoint._checkpoint_json_size(value)
    monkeypatch.setattr(checkpoint, "MAX_CHECKPOINT_BYTES", count)
    actual = checkpoint.encode_checkpoint(value, checkpoint.ZSTD_CHECKPOINT_COMPRESSION)
    with monkeypatch.context() as patch:
        patch.setattr(checkpoint, "_checkpoint_grouped_writes_supported", lambda _: False)
        assert checkpoint.encode_checkpoint(value, checkpoint.ZSTD_CHECKPOINT_COMPRESSION) == actual
    monkeypatch.setattr(checkpoint, "MAX_CHECKPOINT_BYTES", count - 1)
    with pytest.raises(checkpoint.CheckpointSizeBudgetError):
        checkpoint.encode_checkpoint(value, checkpoint.ZSTD_CHECKPOINT_COMPRESSION)

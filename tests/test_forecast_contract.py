"""Strict API tests and actual archived engineering trace regression (not a new run)."""

from __future__ import annotations

import gzip
import hashlib
import json
from dataclasses import replace
from fractions import Fraction
from pathlib import Path

import pytest

from marketworld.evaluation.forecast_contract import (
    ZERO_HASH,
    EditionQuestions,
    ForecastLedger,
    ForecastSubmission,
    PublicObservation,
    QuestionSpec,
    verify_and_score,
)

FIXTURES = Path(__file__).parent / "fixtures" / "forecast-contract"


def obs(round_: int, value: int) -> PublicObservation:
    return PublicObservation(round_, round_ * 10, f"{round_:064x}", (("industry", value),))


def submit(key: str = "key", prob: int = 7000) -> ForecastSubmission:
    return ForecastSubmission("q", prob, 1, 10, f"{1:064x}", key)


def spec(*, close: int = 1) -> EditionQuestions:
    return EditionQuestions("edition", (QuestionSpec("q", 1, close, 3, "industry"),))


def test_exact_retry_stale_close_and_scope() -> None:
    edition = spec()
    ledger = ForecastLedger(edition, "world1-entrant")
    assert ledger.open_questions() == ()
    ledger.publish(obs(1, 100))
    assert ledger.open_questions() == edition.questions
    with pytest.raises(ValueError, match="observation"):
        ledger.submit(replace(submit(), revision=11))
    receipt = ledger.submit(submit())
    assert ledger.open_questions() == ()
    assert ledger.head_sha256 == receipt.sha256
    assert ledger.submit(submit()) is receipt
    with pytest.raises(ValueError, match="conflict"):
        ledger.submit(submit(prob=6000))
    with pytest.raises(ValueError, match="not open"):
        ledger.submit(submit("other"))
    with pytest.raises(ValueError, match="close"):
        ledger.publish(obs(2, 101))
    ledger.close()
    ledger.publish(obs(2, 101))
    ledger.close()
    ledger.publish(obs(3, 90))
    assert ledger.submit(submit()) is receipt
    tape = [obs(1, 100), obs(2, 101), obs(3, 90)]
    score = verify_and_score(
        edition, "world1-entrant", ledger.receipts, receipt.sha256, lambda: tape
    )
    assert score.mean_brier == Fraction(9, 100)
    assert score.forecast_coverage == score.target_coverage == score.scorer_coverage == 1
    with pytest.raises(ValueError, match="scope"):
        verify_and_score(edition, "world2-entrant", ledger.receipts, receipt.sha256, lambda: tape)
    with pytest.raises(ValueError, match="head"):
        verify_and_score(edition, "world1-entrant", (), receipt.sha256, lambda: tape)
    with pytest.raises(ValueError, match="deadline"):
        late = replace(receipt, admitted_round=3, admitted_revision=30)
        verify_and_score(edition, "world1-entrant", (late,), late.sha256, lambda: tape)
    with pytest.raises(ValueError, match="tape"):
        corrupt = [replace(tape[0], revision=9), *tape[1:]]
        verify_and_score(edition, "world1-entrant", (receipt,), receipt.sha256, lambda: corrupt)


def test_missing_late_null_and_missing_target() -> None:
    edition = spec()
    ledger = ForecastLedger(edition, "run-A")
    ledger.publish(obs(1, 100))
    ledger.close()
    with pytest.raises(ValueError, match="not open"):
        ledger.submit(submit())
    ledger.publish(obs(2, 105))
    with pytest.raises(ValueError, match="not open"):
        ledger.submit(submit())
    tape = [obs(1, 100), obs(2, 105), obs(3, 100)]
    score = verify_and_score(edition, "run-A", (), ZERO_HASH, lambda: tape)
    assert score.mean_brier is score.neutral_mean_brier is None
    assert score.forecast_coverage == score.scorer_coverage == 0
    assert score.target_coverage == 1
    assert score.questions[0].target_down is False
    assert score.questions[0].status == "missing"
    other = ForecastLedger(edition, "run-B")
    other.publish(tape[0])
    other.submit(submit())
    score = verify_and_score(edition, "run-B", other.receipts, other.head_sha256, lambda: tape[:2])
    assert score.mean_brier is None and score.target_coverage == 0
    assert score.forecast_coverage == 1 and score.scorer_coverage == 0
    assert score.questions[0].status == "target_unavailable"


@pytest.mark.parametrize("value", [-1, 10001, True, 7.0, "7000", None])
def test_probability_strict(value: int) -> None:
    with pytest.raises(ValueError):
        submit(prob=value)


def test_closed_invalid_timing_and_immutable_edition() -> None:
    with pytest.raises(ValueError, match="timing"):
        QuestionSpec("q", 3, 3, 3, "industry")
    with pytest.raises(ValueError, match="duplicate"):
        q = spec().questions[0]
        EditionQuestions("edition", (q, q))
    assert spec().sha256 != spec(close=2).sha256
    ledger = ForecastLedger(spec(), "run-A")
    ledger.publish(obs(1, 100))
    ledger.close()
    with pytest.raises(ValueError, match="nonsequential"):
        ledger.publish(obs(3, 100))


@pytest.mark.parametrize(
    ("stem", "expected"),
    [
        ("42-supply_crisis-historical-rate", Fraction(284121696, 1_000_000_000)),
        ("42-supply_crisis-trend", Fraction(7, 60)),
        ("43-information_noise-historical-rate", Fraction(14152654, 1_000_000_000)),
        ("43-information_noise-trend", Fraction(9, 100)),
    ],
)
def test_actual_archived_receipt_replay(stem: str, expected: Fraction) -> None:
    # This is a compatibility regression on genuine prior operator evidence,
    # not a fresh independent sealed-world certification. Original source
    # verification occurred in evidence/forecast-slice-v1.
    file = FIXTURES / f"{stem}-forecast-receipts.jsonl.gz"
    manifest = json.loads((FIXTURES / "manifest.json").read_text())
    raw = gzip.decompress(file.read_bytes())
    assert hashlib.sha256(raw).hexdigest() == manifest[file.name]["original_jsonl_sha256"]
    rows = [json.loads(line) for line in raw.splitlines()]
    assert len(rows) == 180
    prior_hash = ZERO_HASH
    prior_time = 0
    for row in rows:
        assert row["prior_sha256"] == prior_hash
        body = {k: v for k, v in row.items() if k != "sha256"}
        digest = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        ).hexdigest()
        assert digest == row["sha256"]
        assert prior_time <= row["observation_admitted_ns"] <= row["process_response_ns"]
        assert row["process_response_ns"] <= row["trusted_receipt_ns"]
        prior_time = row["trusted_receipt_ns"]
        prior_hash = digest
    qdays = (3, 7, 11, 15, 19, 23)
    sectors = ("materials", "energy", "industrial", "technology", "consumer")
    qspecs = tuple(
        QuestionSpec(f"d{day}-{sector}", day * 6 + 1, day * 6 + 1, day * 6 + 7, sector)
        for day in qdays
        for sector in sectors
    )
    edition = EditionQuestions("expected-forecast-slice", qspecs)
    ledger = ForecastLedger(edition, stem)
    tape = []
    for row in rows:
        projection = PublicObservation(
            row["round"],
            row["revision"],
            row["public_observation_sha256"],
            tuple(tuple(pair) for pair in row["public_indices"]),
        )
        tape.append(projection)
        ledger.publish(projection)
        opened = {q.symbol: q for q in ledger.open_questions()}
        assert len(opened) == len(row["forecast_rows"])
        for answer in row["forecast_rows"]:
            q = opened[answer["sector"]]
            assert q.target_round == answer["target_round"]
            assert projection.index(q.symbol) == answer["start_index"]
            target = rows[q.target_round - 1]
            assert row["trusted_receipt_ns"] < target["observation_admitted_ns"]
            ledger.submit(
                ForecastSubmission(
                    q.question_id,
                    answer["prob_down_bps"],
                    projection.round,
                    projection.revision,
                    projection.public_projection_sha256,
                    q.question_id,
                )
            )
        ledger.close()
    score = verify_and_score(edition, stem, ledger.receipts, ledger.head_sha256, lambda: tape)
    assert score.forecast_coverage == score.scorer_coverage == score.target_coverage == 1
    assert score.mean_brier is not None
    assert abs(score.mean_brier - expected) < Fraction(1, 10**9)
    assert score.neutral_mean_brier == Fraction(1, 4)

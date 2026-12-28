"""Optional forecast exam contract, separate from trading and formal rankings.

Trusted hosts exclusively publish observation/cutoff events and persist receipts.
An independent evaluator must reconstruct the public tape from a sealed world;
this module does not certify a caller-supplied tape or replace durable storage.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from typing import Literal

CONTRACT = "public-reference-forecast-v1"
ZERO_HASH = "0" * 64
PROBABILITY_SCALE = 10_000
Predicate = Literal["reference_strictly_down"]


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def _id(value: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", value):
        raise ValueError("invalid identifier")


def _sha(value: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("invalid SHA256")


def _integer(value: int, minimum: int = 1) -> None:
    if type(value) is not int or value < minimum:
        raise ValueError("invalid integer")


@dataclass(frozen=True, slots=True)
class QuestionSpec:
    question_id: str
    observation_round: int
    close_round: int
    target_round: int
    symbol: str
    predicate: Predicate = "reference_strictly_down"

    def __post_init__(self) -> None:
        _id(self.question_id)
        _id(self.symbol)
        for value in (self.observation_round, self.close_round, self.target_round):
            _integer(value)
        if not self.observation_round <= self.close_round < self.target_round:
            raise ValueError("invalid question timing")
        if self.predicate != "reference_strictly_down":
            raise ValueError("unsupported public target predicate")


@dataclass(frozen=True, slots=True)
class EditionQuestions:
    edition_id: str
    questions: tuple[QuestionSpec, ...]
    sha256: str = field(init=False)

    def __post_init__(self) -> None:
        _id(self.edition_id)
        if type(self.questions) is not tuple:
            raise ValueError("questions must be an immutable tuple")
        ids = [q.question_id for q in self.questions]
        if not ids or len(ids) != len(set(ids)):
            raise ValueError("empty or duplicate edition questions")
        object.__setattr__(
            self,
            "sha256",
            _digest(
                {
                    "contract": CONTRACT,
                    "edition_id": self.edition_id,
                    "questions": [asdict(q) for q in self.questions],
                }
            ),
        )


@dataclass(frozen=True, slots=True)
class PublicObservation:
    round: int
    revision: int
    public_projection_sha256: str
    reference_indices: tuple[tuple[str, int], ...]

    def __post_init__(self) -> None:
        _integer(self.round)
        _integer(self.revision, 0)
        _sha(self.public_projection_sha256)
        if type(self.reference_indices) is not tuple:
            raise ValueError("reference indices must be an immutable tuple")
        symbols = []
        for pair in self.reference_indices:
            if type(pair) is not tuple or len(pair) != 2:
                raise ValueError("invalid reference pair")
            symbol, value = pair
            _id(symbol)
            _integer(value, 0)
            symbols.append(symbol)
        if len(symbols) != len(set(symbols)):
            raise ValueError("duplicate index symbols")

    def index(self, symbol: str) -> int | None:
        return dict(self.reference_indices).get(symbol)


@dataclass(frozen=True, slots=True)
class ForecastSubmission:
    question_id: str
    probability_bps: int
    observation_round: int
    revision: int
    public_projection_sha256: str
    idempotency_key: str

    def __post_init__(self) -> None:
        _id(self.question_id)
        _id(self.idempotency_key)
        _integer(self.probability_bps, 0)
        if self.probability_bps > PROBABILITY_SCALE:
            raise ValueError("probability exceeds scale")
        _integer(self.observation_round)
        _integer(self.revision, 0)
        _sha(self.public_projection_sha256)


@dataclass(frozen=True, slots=True)
class ForecastReceipt:
    edition_sha256: str
    entrant_scope: str
    submission: ForecastSubmission
    admitted_round: int
    admitted_revision: int
    prior_sha256: str
    sha256: str = field(init=False)

    def __post_init__(self) -> None:
        _sha(self.edition_sha256)
        _id(self.entrant_scope)
        _integer(self.admitted_round)
        _integer(self.admitted_revision, 0)
        _sha(self.prior_sha256)
        values = {
            name: getattr(self, name)
            for name in (
                "edition_sha256",
                "entrant_scope",
                "admitted_round",
                "admitted_revision",
                "prior_sha256",
            )
        }
        values["submission"] = asdict(self.submission)
        object.__setattr__(self, "sha256", _digest(values))


class ForecastLedger:
    """In-memory host seam for one authenticated entrant/edition.

    The host provides actual sequential clock observations and MUST close a
    decision atomically before advancing or publishing any future event. It
    must durably persist accepted receipt and head before acknowledging it.
    Serialize all methods under host's existing lock/transaction.
    """

    def __init__(self, edition: EditionQuestions, entrant_scope: str) -> None:
        _id(entrant_scope)
        self.edition = edition
        self.entrant_scope = entrant_scope
        self._questions = {q.question_id: q for q in edition.questions}
        self._observations: dict[int, PublicObservation] = {}
        self._current: PublicObservation | None = None
        self._closed = True
        self._receipts: list[ForecastReceipt] = []
        self._by_key: dict[str, ForecastReceipt] = {}
        self._answered: set[str] = set()

    @property
    def receipts(self) -> tuple[ForecastReceipt, ...]:
        return tuple(self._receipts)

    @property
    def head_sha256(self) -> str:
        return self._receipts[-1].sha256 if self._receipts else ZERO_HASH

    def publish(self, observation: PublicObservation) -> None:
        if not self._closed:
            raise ValueError("prior round must close before publication")
        previous = self._current
        if previous is not None and (
            observation.round != previous.round + 1 or observation.revision < previous.revision
        ):
            raise ValueError("nonsequential public observation")
        self._observations[observation.round] = observation
        self._current = observation
        self._closed = False

    def close(self) -> None:
        self._closed = True

    def open_questions(self) -> tuple[QuestionSpec, ...]:
        current = self._current
        if current is None or self._closed:
            return ()
        return tuple(
            q
            for q in self.edition.questions
            if (
                q.observation_round <= current.round <= q.close_round
                and q.question_id not in self._answered
                and q.observation_round in self._observations
                and self._observations[q.observation_round].index(q.symbol) is not None
            )
        )

    def submit(self, submission: ForecastSubmission) -> ForecastReceipt:
        # Exact retry returns ORIGINAL acknowledgement; never creates late receipt.
        prior = self._by_key.get(submission.idempotency_key)
        if prior is not None:
            if prior.submission != submission:
                raise ValueError("idempotency conflict")
            return prior
        current = self._current
        question = self._questions.get(submission.question_id)
        if question is None or question not in self.open_questions() or current is None:
            raise ValueError("question not open")
        observed = self._observations[question.observation_round]
        if (
            submission.observation_round,
            submission.revision,
            submission.public_projection_sha256,
        ) != (observed.round, observed.revision, observed.public_projection_sha256):
            raise ValueError("stale or unbound observation")
        receipt = ForecastReceipt(
            self.edition.sha256,
            self.entrant_scope,
            submission,
            current.round,
            current.revision,
            self.head_sha256,
        )
        self._receipts.append(receipt)
        self._by_key[submission.idempotency_key] = receipt
        self._answered.add(question.question_id)
        return receipt


@dataclass(frozen=True, slots=True)
class ForecastOutcome:
    question_id: str
    probability_bps: int | None
    target_down: bool | None
    brier: Fraction | None
    status: Literal["scored", "missing", "target_unavailable"]


@dataclass(frozen=True, slots=True)
class ForecastScore:
    questions: tuple[ForecastOutcome, ...]
    forecast_coverage: Fraction
    target_coverage: Fraction
    scorer_coverage: Fraction
    mean_brier: Fraction | None
    neutral_mean_brier: Fraction | None


def verify_and_score(
    edition: EditionQuestions,
    entrant_scope: str,
    receipts: Sequence[ForecastReceipt],
    authoritative_head_sha256: str,
    independently_verified_tape: Callable[[], Iterable[PublicObservation]],
) -> ForecastScore:
    """Score only using an independent *trusted* tape reconstruction callback.

    The caller must authenticate sealed artifact/head and verify tape against
    it (including round/revision). This function rejects malformed or
    internally inconsistent receipts rather than trusting a report summary.
    A plain hash chain is not a signature and cannot prove timely admission if
    the host is compromised. Missing/late submissions do not become guesses.
    """
    _id(entrant_scope)
    _sha(authoritative_head_sha256)
    tape: dict[int, PublicObservation] = {}
    previous = None
    for observation in independently_verified_tape():
        if previous is not None and (
            observation.round <= previous.round or observation.revision < previous.revision
        ):
            raise ValueError("invalid independent tape order")
        tape[observation.round] = observation
        previous = observation
    questions = {q.question_id: q for q in edition.questions}
    accepted: dict[str, ForecastReceipt] = {}
    keys: set[str] = set()
    head = ZERO_HASH
    prior_round = 0
    for receipt in receipts:
        s = receipt.submission
        q = questions.get(s.question_id)
        if q is None or s.question_id in accepted or s.idempotency_key in keys:
            raise ValueError("unknown or duplicate receipt")
        if receipt != ForecastReceipt(
            edition.sha256,
            entrant_scope,
            s,
            receipt.admitted_round,
            receipt.admitted_revision,
            head,
        ):
            raise ValueError("receipt chain or scope mismatch")
        if (
            not q.observation_round <= receipt.admitted_round <= q.close_round
            or receipt.admitted_round < prior_round
        ):
            raise ValueError("invalid receipt deadline or order")
        observed, admitted = tape.get(q.observation_round), tape.get(receipt.admitted_round)
        if observed is None or admitted is None or observed.index(q.symbol) is None:
            raise ValueError("receipt observation unavailable")
        if (
            s.observation_round != observed.round
            or s.revision != observed.revision
            or s.public_projection_sha256 != observed.public_projection_sha256
            or receipt.admitted_revision != admitted.revision
        ):
            raise ValueError("receipt disagrees with independently verified tape")
        accepted[q.question_id] = receipt
        keys.add(s.idempotency_key)
        head = receipt.sha256
        prior_round = receipt.admitted_round
    if head != authoritative_head_sha256:
        raise ValueError("final receipt head mismatch")
    results: list[ForecastOutcome] = []
    for q in edition.questions:
        original, future = tape.get(q.observation_round), tape.get(q.target_round)
        start = original.index(q.symbol) if original is not None else None
        end = future.index(q.symbol) if future is not None else None
        y = end < start if start is not None and end is not None else None
        r = accepted.get(q.question_id)
        p = r.submission.probability_bps if r else None
        if y is None:
            results.append(ForecastOutcome(q.question_id, p, None, None, "target_unavailable"))
        elif p is None:
            results.append(ForecastOutcome(q.question_id, None, y, None, "missing"))
        else:
            brier = (Fraction(p, PROBABILITY_SCALE) - int(y)) ** 2
            results.append(ForecastOutcome(q.question_id, p, y, brier, "scored"))
    total = len(results)
    scored = [r.brier for r in results if r.brier is not None]
    return ForecastScore(
        tuple(results),
        Fraction(len(accepted), total),
        Fraction(sum(r.target_down is not None for r in results), total),
        Fraction(len(scored), total),
        sum(scored, Fraction(0)) / len(scored) if scored else None,
        Fraction(1, 4) if scored else None,
    )

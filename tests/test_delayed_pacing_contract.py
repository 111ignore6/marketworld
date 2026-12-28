"""New acceptance fixture plus separate real native evidence verification."""

import gzip
import hashlib
import json
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest

from marketworld.evaluation.delayed_pacing_contract import (
    ACK_NS,
    DECISIONS,
    FORMAL_NS,
    MARKET_WINDOWS,
    NS,
    REPLY_NS,
    IntentReceipt,
    MarketWindowReceipt,
    TerminalReceipt,
    completed_day_tick,
    decision_coordinate,
    market_coordinate,
    ticket_sha256,
    verify_pacing,
)

E = "e" * 64
SCOPE = "world-and-entrant"
FIXTURES = Path(__file__).parent / "fixtures" / "delayed-pacing"


def fixture(latency_ns: int = 2 * NS):
    # SYNTHETIC receipt fixture; no claim of running a market.
    windows = []
    intents = []
    for w in range(1, MARKET_WINDOWS + 1):
        c = market_coordinate(w)
        is_apply = w % 4 == 0
        windows.append(
            MarketWindowReceipt(
                w,
                c.tick,
                c.start_ns,
                c.start_ns + NS // 10,
                c.start_ns + (4 * NS if is_apply else NS // 5),
                10 * w,
                10 * w + int(is_apply),
                f"{w:064x}",
                int(is_apply),
            )
        )
    for n in range(1, DECISIONS + 1):
        c = decision_coordinate(n)
        origin = windows[c.origin.market_window - 1]
        apply = windows[c.apply.market_window - 1]
        p = origin.background_completed_ns
        intents.append(
            IntentReceipt(
                n,
                origin.window,
                origin.tick,
                origin.post_background_revision,
                origin.snapshot_sha256,
                ticket_sha256(E, SCOPE, n, origin.post_background_revision, origin.snapshot_sha256),
                p,
                p + REPLY_NS,
                p + latency_ns,
                apply.window,
                apply.tick,
                c.apply_ns,
                c.apply_ns + NS // 10,
                apply.post_background_revision,
                apply.final_revision,
                "a" * 64,
                "a" * 64,
                1,
                1,
                1,
                (origin.snapshot_sha256,),
            )
        )
    terminal = TerminalReceipt(
        FORMAL_NS,
        FORMAL_NS + NS,
        FORMAL_NS + NS + NS // 10,
        720,
        180,
        840,
        841,
        windows[-1].final_revision,
        "b" * 64,
        "b" * 64,
    )
    return windows, intents, terminal


def score(w, i, t):
    return verify_pacing(
        edition_sha256=E,
        world_entrant_scope=SCOPE,
        windows=w,
        intents=i,
        terminal=t,
    )


def test_coordinates_and_calendar() -> None:
    assert completed_day_tick(5) == 264
    first = decision_coordinate(37)
    assert (first.day, first.slot, first.origin.market_window, first.origin.tick) == (
        6,
        0,
        145,
        265,
    )
    last = decision_coordinate(180)
    assert (last.day, last.slot, last.apply.market_window, last.apply.tick) == (29, 5, 720, 840)
    assert last.end_ns == FORMAL_NS


def test_fast_and_slow_have_same_actual_apply() -> None:
    fast = fixture(2 * NS)
    slow = fixture(12 * NS - 1)
    a, b = score(*fast), score(*slow)
    assert a.maximum_response_latency_ns == 2 * NS
    assert b.maximum_response_latency_ns == 12 * NS - 1
    assert a.maximum_apply_lag_ns == b.maximum_apply_lag_ns == 0
    assert all(
        x.apply_started_ns == y.apply_started_ns for x, y in zip(fast[1], slow[1], strict=True)
    )


@pytest.mark.parametrize(
    "mutation",
    [
        "180-only",
        "late",
        "forged-ticket",
        "early-application",
        "stale-reprice",
        "extra-information",
        "missing-execution-receipt",
        "early-actor",
        "wrong-actor-count",
        "bad-terminal",
        "late-terminal-ack",
        "late-market",
    ],
)
def test_negative_mutations(mutation: str) -> None:
    w, i, t = fixture()
    if mutation == "180-only":
        w = w[::4]
    elif mutation == "late":
        i[0] = replace(i[0], received_ns=i[0].deadline_ns)
    elif mutation == "forged-ticket":
        i[0] = replace(i[0], ticket_sha256="f" * 64)
    elif mutation == "early-application":
        i[0] = replace(i[0], apply_started_ns=2 * NS)
    elif mutation == "stale-reprice":
        i[0] = replace(i[0], applied_intent_sha256="c" * 64)
    elif mutation == "extra-information":
        i[0] = replace(
            i[0], delivered_snapshot_sha256s=(w[0].snapshot_sha256, w[1].snapshot_sha256)
        )
    elif mutation == "missing-execution-receipt":
        i[0] = replace(i[0], execution_receipts_count=0)
    elif mutation == "early-actor":
        w[0] = replace(w[0], durable_entrant_action_count=1)
    elif mutation == "wrong-actor-count":
        i[0] = replace(i[0], durable_actor_action_count=0)
    elif mutation == "bad-terminal":
        t = replace(t, terminal_tick=842)
    elif mutation == "late-terminal-ack":
        t = replace(t, ack_received_ns=t.terminal_delivered_ns + ACK_NS)
    elif mutation == "late-market":
        w[0] = replace(w[0], started_ns=1 * NS)
    with pytest.raises(ValueError):
        score(w, i, t)


def test_actual_pr35_native_source_is_separate_synchronous_clock() -> None:
    manifest = json.loads((FIXTURES / "manifest.json").read_text())
    result = manifest["pr35_result"]
    assert result["real_time_qualified"] and not result["ranking_eligible"]
    records = {}
    for name in ("native-decision-clock.jsonl", "public-window-evidence.jsonl"):
        raw = gzip.decompress((FIXTURES / (name + ".gz")).read_bytes())
        assert hashlib.sha256(raw).hexdigest() == result["artifacts"][name]
        records[name] = [json.loads(line) for line in raw.splitlines()]
    windows, clocks = (
        records["public-window-evidence.jsonl"],
        records["native-decision-clock.jsonl"],
    )
    assert len(windows) == 720 and len(clocks) == 180
    maximum_lag = 0
    maximum_latency = 0
    for n, p in enumerate(windows, 1):
        coord = market_coordinate(n)
        assert p["logical_tick"] == coord.tick
        pacing = p["paced_window"]
        start = round(pacing["observed_start_seconds"] * NS)
        end = round(pacing["observed_actions_completed_seconds"] * NS)
        assert coord.start_ns <= start <= coord.start_ns + 50_000_000
        assert start <= end <= coord.start_ns + 5 * NS
        maximum_lag = max(maximum_lag, start - coord.start_ns)
    for n, row in enumerate(clocks, 1):
        c = decision_coordinate(n)
        assert row["round"] == n and row["logical_tick"] == c.origin.tick
        assert row["market_window"] == c.origin.market_window
        assert row["budget_ns"] == 2 * NS
        assert (
            row["admitted_ns"]
            <= row["process_started_ns"]
            < row["process_response_ns"]
            <= row["response_ns"]
        )
        maximum_latency = max(maximum_latency, row["response_ns"] - row["admitted_ns"])
        assert row["response_ns"] <= row["admitted_ns"] + 2 * NS
        assert row["response_ns"] < c.apply_ns  # NOT delayed apply proof
    proof = result["proof_provenance"]["operator_native_clock_evidence"]
    assert maximum_lag == proof["maximum_observed_start_lag_ns"]
    assert maximum_latency == proof["maximum_observed_response_duration_ns"]


@pytest.mark.parametrize("arm", ["success", "late", "invalid"])
def test_actual_pr36_native_partial_probe(arm: str) -> None:
    manifest = json.loads((FIXTURES / "manifest.json").read_text())
    path = FIXTURES / f"pr36-{arm}.zip"
    assert hashlib.sha256(path.read_bytes()).hexdigest() == manifest[path.name]
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        r = json.loads(z.read("evidence.json"))
    assert r["platform"] == "Windows" and "QueryPerformanceCounter" in r["clock"]["implementation"]
    assert (
        r["recovered_read_only"]
        and not r["full_trial_completed"]
        and not r["official_report_exists"]
    )
    if arm != "success":
        assert not r["actor_ticks"] and not r["intents"]
        assert (
            r["failure"]
            and ("DecisionTimeout" if arm == "late" else "wrong origin") in r["failure"]["message"]
        )
        return
    assert r["schedule"]["completed_windows"] == 12
    assert r["actor_ticks"] == [4, 4, 8]
    origins = [x for x in r["trace"] if x["kind"] == "origin_frozen"]
    receipts = [x for x in r["trace"] if x["kind"] == "transport_receipt_not_execution"]
    applies = [x for x in r["trace"] if x["kind"] == "fixed_application"]
    assert [x["window"] for x in applies] == [4, 8, 12]
    for o, t, a in zip(origins, receipts, applies, strict=True):
        published = o["deadline_elapsed"] - 12
        assert published <= t["received_elapsed"] < o["deadline_elapsed"]
        assert a["origin_revision"] < a["apply_revision"]
        assert 0 <= a["lag_ms"] <= 50
        assert a["seconds"] >= o["apply_elapsed"]
    assert receipts[0]["received_elapsed"] - (origins[0]["deadline_elapsed"] - 12) > 10
    assert receipts[1]["received_elapsed"] - (origins[1]["deadline_elapsed"] - 12) < 0.2
    assert r["intents"][2]["receipts"] == []
    assert any(x.get("status") == "stale_or_closed_cancel_noop" for x in r["trace"])


def test_explicit_hold_is_not_missing_decision() -> None:
    windows, intents, terminal = fixture()
    first_apply = windows[3]
    windows[3] = replace(first_apply, durable_entrant_action_count=0)
    intents[0] = replace(
        intents[0],
        action_count=0,
        execution_receipts_count=0,
        durable_actor_action_count=0,
    )
    assert score(windows, intents, terminal).holds == 1
    with pytest.raises(ValueError, match="incomplete"):
        score(windows, intents[1:], terminal)

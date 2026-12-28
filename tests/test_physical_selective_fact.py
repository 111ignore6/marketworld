from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace

import pytest

from marketworld.scenarios.live_physical_operator import VERSION as OPERATOR_VERSION
from marketworld.scenarios.live_physical_operator import (
    LiveOperatorChannel,
    commitment,
    publish,
    signed_response,
    wait_packet,
)
from marketworld.scenarios.physical_selective_fact import (
    PhysicalFactGrant,
    bind_accepted_fact,
    verify_fact_evidence,
)
from marketworld.scenarios.physical_shock_contract import PhysicalShock

KEY = b"x" * 32
COMMAND = PhysicalShock(5, 8, 10, 0, "industry", "materials", 10, 6000, 8000, 15000)
BOUNDARY = {
    "completed_decisions": 36, "tick": 156, "revision": 42,
    "durable_head": 99, "state_sha256": "a" * 64,
}


@pytest.fixture
def acceptance(tmp_path):
    channel = LiveOperatorChannel(tmp_path, KEY, 3.0)

    def operator():
        request = wait_packet(tmp_path / "request.json", time.monotonic() + 3.0)
        publish(tmp_path / "response.json", signed_response(KEY, request, COMMAND))

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(operator)
        assert channel.receive(BOUNDARY) == COMMAND
        future.result()
    receipt = {
        "version": OPERATOR_VERSION, "command": asdict(COMMAND),
        "before": BOUNDARY, "after": BOUNDARY, "request": channel.request,
        "authenticated_response_sha256": channel.response_sha256,
        "candidate_ledger_sha256": "b" * 64,
        "prefix_truth_sha256": "c" * 64, "prefix_public_sha256": "d" * 64,
    }
    return channel, receipt


def test_scoped_exact_once_fact(acceptance):
    channel, receipt = acceptance
    grant = PhysicalFactGrant()
    session = bind_accepted_fact(grant, COMMAND, receipt, channel)
    assert session.deliver("bg-0001", 6, 0) is None
    assert session.deliver("spectator", 5, 0) is None
    with pytest.raises(ValueError, match="outside"):
        session.deliver("entrant", 5, 5)
    packet = session.deliver("entrant", 6, 0)
    assert packet is not None
    assert set(packet) == {
        "version", "issuer", "kind", "recipient_id", "release_day", "release_window",
        "action", "content_sha256",
    }
    assert set(packet["action"]) == {
        "target_kind", "target", "effective_day", "duration_days", "capacity_bps",
        "demand_bps", "service_bps", "public_release_day", "public_release_window",
    }
    assert packet["content_sha256"] == commitment(
        {k: v for k, v in packet.items() if k != "content_sha256"},
    )
    assert packet["action"]["effective_day"] == 8
    assert packet["action"]["public_release_day"] == 10
    with pytest.raises(ValueError, match="duplicate"):
        session.deliver("entrant", 6, 0)
    with pytest.raises(ValueError, match="outside"):
        session.deliver("entrant", 6, 1)
    with pytest.raises(ValueError, match="immutable"):
        session.correct()
    assert session.deliver("bg-0001", 6, 0) is None
    evidence = session.audit_evidence()
    assert verify_fact_evidence(grant, COMMAND, receipt, evidence) == packet
    with pytest.raises(ValueError, match="differs"):
        verify_fact_evidence(
            grant, COMMAND, receipt, {**evidence, "packet_sha256": "0" * 64},
        )


@pytest.mark.parametrize("grant", (
    PhysicalFactGrant("bg-0001"), PhysicalFactGrant(release_day=7),
    PhysicalFactGrant(release_day=True), PhysicalFactGrant(release_window=1),
))
def test_bad_grant(acceptance, grant):
    channel, receipt = acceptance
    with pytest.raises(ValueError, match="grant"):
        bind_accepted_fact(grant, COMMAND, receipt, channel)


def test_wrong_receipt_or_forged_command(acceptance):
    channel, receipt = acceptance
    grant = PhysicalFactGrant()
    with pytest.raises(ValueError, match="authenticated"):
        bind_accepted_fact(grant, COMMAND, {**receipt, "request": {}}, channel)
    with pytest.raises(ValueError, match="differs"):
        bind_accepted_fact(grant, replace(COMMAND, capacity_bps=1), receipt, channel)
    with pytest.raises(ValueError, match="future commitment"):
        bind_accepted_fact(grant, COMMAND, {**receipt, "after": {}}, channel)
    with pytest.raises(ValueError, match="authenticated"):
        bind_accepted_fact(grant, COMMAND, {**receipt, "authenticated_response_sha256": "a"},
                           channel)


def test_unauthenticated_operator_and_missing_delivery(tmp_path, acceptance):
    channel, receipt = acceptance
    grant = PhysicalFactGrant()
    session = bind_accepted_fact(grant, COMMAND, receipt, channel)
    with pytest.raises(ValueError, match="not delivered"):
        session.audit_evidence()
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(ValueError, match="authenticated"):
        bind_accepted_fact(grant, COMMAND, receipt, LiveOperatorChannel(other, KEY))

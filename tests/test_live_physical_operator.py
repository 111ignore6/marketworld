from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace

import pytest

from marketworld.scenarios.live_physical_operator import (
    LiveOperatorChannel,
    publish,
    signed_response,
    validate_response,
    wait_packet,
)
from marketworld.scenarios.physical_shock_contract import PhysicalShock

KEY = b"x" * 32
BOUNDARY = {"completed_decisions": 36, "tick": 156, "revision": 42, "state": "a"}
COMMAND = PhysicalShock(5, 8, 10, 0, "industry", "materials", 10, 6000, 8000, 15000)


def test_actual_channel_once(tmp_path):
    channel = LiveOperatorChannel(tmp_path, KEY, 2.0)

    def operator():
        request = wait_packet(tmp_path / "request.json", time.monotonic() + 2.0)
        publish(tmp_path / "response.json", signed_response(KEY, request, COMMAND))

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(operator)
        assert channel.receive(BOUNDARY) == COMMAND
        future.result()
    assert channel.request["boundary"] == BOUNDARY
    assert channel.response_sha256
    with pytest.raises(ValueError, match="already consumed"):
        channel.receive(BOUNDARY)
    with pytest.raises(FileExistsError):
        publish(tmp_path / "response.json", {})


@pytest.mark.parametrize("field", ("revision", "tick", "state", "completed_decisions"))
def test_wrong_boundary(field):
    request = {"nonce": "a", "boundary": BOUNDARY}
    other = {"nonce": "a", "boundary": {**BOUNDARY, field: 999}}
    with pytest.raises(ValueError, match="wrong boundary"):
        validate_response(KEY, request, signed_response(KEY, other, COMMAND))


def test_wrong_nonce_mac_and_cutoff():
    request = {"nonce": "a", "boundary": BOUNDARY}
    with pytest.raises(ValueError, match="wrong boundary"):
        validate_response(KEY, request, signed_response(KEY, {**request, "nonce": "b"}, COMMAND))
    with pytest.raises(ValueError, match="authentication"):
        validate_response(KEY, request, signed_response(b"y" * 32, request, COMMAND))
    with pytest.raises(ValueError, match="cutoff"):
        validate_response(KEY, request, signed_response(
            KEY, request, replace(COMMAND, accepted_after_day=4),
        ))
    with pytest.raises(ValueError, match="schema"):
        validate_response(KEY, request, {"untrusted": True})


def test_timeout_no_retry(tmp_path):
    channel = LiveOperatorChannel(tmp_path, KEY, 0.05)
    with pytest.raises(TimeoutError):
        channel.receive(BOUNDARY)
    with pytest.raises(ValueError, match="already consumed"):
        channel.receive(BOUNDARY)


def test_early_packet_rejected(tmp_path):
    channel = LiveOperatorChannel(tmp_path, KEY)
    publish(tmp_path / "response.json", {})
    with pytest.raises(ValueError, match="premature"):
        channel.receive(BOUNDARY)


def test_wrong_tick_rejected(tmp_path):
    channel = LiveOperatorChannel(tmp_path, KEY)
    with pytest.raises(ValueError, match="outside"):
        channel.receive({**BOUNDARY, "tick": 155})


def test_malformed_file(tmp_path):
    path = tmp_path / "packet"
    path.write_bytes(b'{"a": 1}')
    with pytest.raises(ValueError, match="noncanonical"):
        wait_packet(path, time.monotonic() + 1.0)

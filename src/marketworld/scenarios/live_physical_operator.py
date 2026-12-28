"""Trusted local, one-shot live operator channel; not a hostile-process sandbox."""
from __future__ import annotations

import hmac
import json
import os
import secrets
import time
from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
from typing import Any

from marketworld.scenarios.physical_shock_contract import PhysicalShock

VERSION = "physical-live-boundary-research-v1"
MAX_BYTES = 16384
CUTOFF = 36
TICK = 156


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def commitment(value: Any) -> str:
    return sha256(canonical(value)).hexdigest()


def _mac(key: bytes, value: Any) -> str:
    return hmac.digest(key, canonical(value), "sha256").hex()


def publish(path: Path, value: Any) -> None:
    raw = canonical(value) + b"\n"
    if len(raw) > MAX_BYTES:
        raise ValueError("operator packet oversized")
    tmp = path.with_name(path.name + ".pending")
    with tmp.open("xb") as file:
        file.write(raw)
        file.flush()
        os.fsync(file.fileno())
    try:
        os.link(tmp, path)
    finally:
        tmp.unlink()


def read_packet(path: Path) -> dict[str, Any]:
    if path.is_symlink():
        raise ValueError("operator packet link forbidden")
    with path.open("rb") as file:
        raw = file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("operator packet oversized")
    value = json.loads(raw)
    if not isinstance(value, dict) or raw != canonical(value) + b"\n":
        raise ValueError("operator packet noncanonical")
    return value


def wait_packet(path: Path, deadline: float) -> dict[str, Any]:
    while time.monotonic() < deadline:
        if path.exists() or path.is_symlink():
            packet = read_packet(path)
            if time.monotonic() >= deadline:
                break
            return packet
        time.sleep(0.025)
    raise TimeoutError("operator boundary deadline elapsed")


def signed_response(
    key: bytes, request: dict[str, Any], command: PhysicalShock,
) -> dict[str, Any]:
    body = {"request": request, "command": asdict(command)}
    return {"body": body, "mac": _mac(key, body)}


def validate_response(
    key: bytes, request: dict[str, Any], packet: dict[str, Any],
) -> PhysicalShock:
    if set(packet) != {"body", "mac"} or not isinstance(packet["body"], dict):
        raise ValueError("operator response schema")
    body = packet["body"]
    if set(body) != {"request", "command"} or canonical(body["request"]) != canonical(request):
        raise ValueError("operator response stale or wrong boundary")
    if not isinstance(packet["mac"], str) or not hmac.compare_digest(
        packet["mac"], _mac(key, body),
    ):
        raise ValueError("operator response authentication")
    try:
        command = PhysicalShock(**body["command"])
    except (TypeError, ValueError) as exc:
        raise ValueError("operator command schema") from exc
    if canonical(asdict(command)) != canonical(body["command"]) or (
        type(command.accepted_after_day) is not int or command.accepted_after_day != 5
    ):
        raise ValueError("operator command cutoff")
    return command


class LiveOperatorChannel:
    """A private trusted-host directory and secret, never passed to the entrant."""

    def __init__(self, directory: Path, key: bytes, timeout_seconds: float = 15.0):
        if (len(key) != 32 or not 0 < timeout_seconds <= 30
                or not directory.is_dir() or directory.is_symlink()
                or any(directory.iterdir())):
            raise ValueError("invalid live operator channel")
        self.directory = directory
        self.key = key
        self.timeout_seconds = timeout_seconds
        self.used = False
        self.request: dict[str, Any] | None = None
        self.response_sha256: str | None = None

    def receive(self, boundary: dict[str, Any]) -> PhysicalShock:
        if self.used:
            raise ValueError("operator boundary already consumed")
        self.used = True
        if boundary.get("completed_decisions") != CUTOFF or boundary.get("tick") != TICK:
            raise ValueError("operator boundary outside designated cutoff")
        if any(self.directory.iterdir()):
            raise ValueError("premature or duplicate operator packet")
        request = {"version": VERSION, "nonce": secrets.token_hex(16), "boundary": boundary}
        self.request = request
        deadline = time.monotonic() + self.timeout_seconds
        publish(self.directory / "request.json", request)
        packet = wait_packet(self.directory / "response.json", deadline)
        command = validate_response(self.key, request, packet)
        self.response_sha256 = commitment(packet)
        return command

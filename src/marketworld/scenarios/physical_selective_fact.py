"""Selective facts about authenticated immutable physical commitments, not future outcomes."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from marketworld.scenarios.live_physical_operator import VERSION as OPERATOR_VERSION
from marketworld.scenarios.live_physical_operator import (
    LiveOperatorChannel,
    commitment,
    read_packet,
    validate_response,
)
from marketworld.scenarios.physical_shock_contract import PhysicalShock

VERSION = "physical-selective-fact-research-v1"


@dataclass(frozen=True, slots=True)
class PhysicalFactGrant:
    recipient_id: str = "entrant"
    release_day: int = 6
    release_window: int = 0

    def validate(self) -> None:
        if (
            self.recipient_id != "entrant" or type(self.release_day) is not int
            or type(self.release_window) is not int
            or (self.release_day, self.release_window) != (6, 0)
        ):
            raise ValueError("isolated physical fact grant must be entrant D6/w0")


def _hex(value: Any) -> bool:
    return (
        isinstance(value, str) and len(value) == 64
        and all(c in "0123456789abcdef" for c in value)
    )


def _packet(grant: PhysicalFactGrant, command: PhysicalShock) -> dict[str, Any]:
    body = {
        "version": VERSION,
        "issuer": "authenticated-physical-operator",
        "kind": "committed_future_physical_action",
        "recipient_id": grant.recipient_id,
        "release_day": grant.release_day,
        "release_window": grant.release_window,
        "action": {
            "target_kind": command.target_kind,
            "target": command.target,
            "effective_day": command.effective_day,
            "duration_days": command.duration_days,
            "capacity_bps": command.capacity_bps,
            "demand_bps": command.demand_bps,
            "service_bps": command.service_bps,
            "public_release_day": command.release_day,
            "public_release_window": command.release_window,
        },
    }
    return {**body, "content_sha256": commitment(body)}


class PhysicalFactSession:
    """Single authorized delivery, bound to an already accepted live operator receipt."""

    def __init__(
        self, grant: PhysicalFactGrant, command: PhysicalShock, receipt: dict[str, Any],
    ):
        grant.validate()
        if (
            type(command) is not PhysicalShock
            or receipt.get("version") != OPERATOR_VERSION
            or receipt.get("command") != asdict(command)
            or not isinstance(receipt.get("before"), dict)
            or receipt["before"] != receipt.get("after")
            or receipt["before"].get("tick") != 156
            or receipt["before"].get("completed_decisions") != 36
            or not isinstance(receipt.get("request"), dict)
            or receipt["request"].get("boundary") != receipt["before"]
            or receipt["request"].get("version") != OPERATOR_VERSION
            or not all(_hex(receipt.get(key)) for key in (
                "authenticated_response_sha256", "candidate_ledger_sha256",
                "prefix_public_sha256", "prefix_truth_sha256",
            ))
            or not command.accepted_after_day < grant.release_day < command.effective_day
            or (grant.release_day, grant.release_window) >= (
                command.release_day, command.release_window,
            )
        ):
            raise ValueError("physical fact requires authenticated accepted future commitment")
        self.grant = grant
        self.command = command
        self._acceptance_digest = commitment(receipt)
        self._ledger_digest = receipt["candidate_ledger_sha256"]
        self._delivered = False
        self._packet_digest = commitment(_packet(grant, command))

    def deliver(self, recipient_id: str, day: int, window: int) -> dict[str, Any] | None:
        if recipient_id != self.grant.recipient_id:
            return None
        if type(day) is not int or type(window) is not int or (
            day, window
        ) != (self.grant.release_day, self.grant.release_window):
            raise ValueError("physical fact delivery outside exact release boundary")
        if self._delivered:
            raise ValueError("physical fact duplicate delivery")
        self._delivered = True
        return _packet(self.grant, self.command)

    def correct(self) -> None:
        raise ValueError("accepted physical commitment immutable; no correction admitted")

    def audit_evidence(self) -> dict[str, Any]:
        if not self._delivered:
            raise ValueError("physical fact was not delivered")
        return {
            "version": VERSION,
            "grant": asdict(self.grant),
            "acceptance_receipt_sha256": self._acceptance_digest,
            "candidate_ledger_sha256": self._ledger_digest,
            "packet_sha256": self._packet_digest,
            "delivery_count": 1,
        }


def bind_accepted_fact(
    grant: PhysicalFactGrant, command: PhysicalShock, receipt: dict[str, Any],
    channel: LiveOperatorChannel,
) -> PhysicalFactSession:
    if (
        type(grant) is not PhysicalFactGrant or type(channel) is not LiveOperatorChannel
        or not channel.used or channel.request is None or channel.response_sha256 is None
        or receipt.get("request") != channel.request
        or receipt.get("authenticated_response_sha256") != channel.response_sha256
    ):
        raise ValueError("exact typed grant and authenticated live acceptance required")
    response = read_packet(channel.directory / "response.json")
    if (
        commitment(response) != channel.response_sha256
        or validate_response(channel.key, channel.request, response) != command
    ):
        raise ValueError("accepted physical command differs from private operator packet")
    return PhysicalFactSession(grant, command, receipt)


def verify_fact_evidence(
    grant: PhysicalFactGrant, command: PhysicalShock, receipt: dict[str, Any],
    evidence: dict[str, Any],
) -> dict[str, Any]:
    """Independently reconstruct from separately verified receipt/ledger and exact grant."""
    if type(grant) is not PhysicalFactGrant:
        raise ValueError("exact typed physical fact grant required")
    session = PhysicalFactSession(grant, command, receipt)
    packet = session.deliver(grant.recipient_id, grant.release_day, grant.release_window)
    if packet is None or session.audit_evidence() != evidence:
        raise ValueError("retained selective factual disclosure evidence differs")
    return packet

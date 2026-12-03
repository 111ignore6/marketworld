"""Exact action lookup with a compact, collision-checked 64-bit locator.

The fingerprint is a search accelerator only. Original participant/action IDs
are always verified in the authoritative decoded evidence before returning a hit.
"""

from hashlib import blake2b

FINGERPRINT_VERSION = 10
SINGLE_RUN_FINGERPRINT_VERSION = 11
PACKED_SINGLE_RUN_FINGERPRINT_VERSION = 12
SEGMENTED_SINGLE_RUN_VERSION = 13


def action_fingerprint(participant_id: str, action_id: str) -> bytes:
    digest = blake2b(digest_size=8, person=b"MW-action-key-v1")
    for value in (participant_id, action_id):
        raw = value.encode("utf-8")
        digest.update(len(raw).to_bytes(8, "big"))
        digest.update(raw)
    return digest.digest()

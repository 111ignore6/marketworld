"""Exact action lookup with compact, collision-checked fingerprint locators.

The fingerprint is a search accelerator only. Original participant/action IDs
are always verified in the authoritative decoded evidence before returning a hit.
"""

from hashlib import blake2b

FINGERPRINT_VERSION = 10
SINGLE_RUN_FINGERPRINT_VERSION = 11
PACKED_SINGLE_RUN_FINGERPRINT_VERSION = 12
SEGMENTED_SINGLE_RUN_VERSION = 13
K_WAY_SINGLE_RUN_VERSION = 14
RUN_SLOT_LOCATOR_VERSION = 15
SINGLE_RUN_ROW_LOCATOR_VERSION = 16


def action_fingerprint(
    participant_id: str, action_id: str, *, digest_size: int = 8,
) -> bytes:
    if type(digest_size) is not int or digest_size not in (4, 8):
        raise ValueError("unsupported action fingerprint width")
    digest = blake2b(digest_size=digest_size, person=b"MW-action-key-v1")
    for value in (participant_id, action_id):
        raw = value.encode("utf-8")
        digest.update(len(raw).to_bytes(8, "big"))
        digest.update(raw)
    return digest.digest()

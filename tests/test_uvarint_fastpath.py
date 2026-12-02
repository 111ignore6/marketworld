"""The one-byte compact integer path preserves canonical varint behavior."""

import pytest

from marketworld.storage.sqlite import SQLiteStore


@pytest.mark.parametrize(
    "value",
    [0, 1, 2, 127, 128, 129, 16_383, 16_384, 2**32 - 1, 2**63 - 1],
)
def test_uvarint_encoding_matches_reference(value: int) -> None:
    encoded = SQLiteStore._encode_uvarint(value)
    decoded, end = SQLiteStore._decode_uvarint(memoryview(encoded), 0)
    assert decoded == value
    assert end == len(encoded)
    if value < 128:
        assert encoded == bytes((value,))


@pytest.mark.parametrize("value", [True, False, -1, 2**63, 1.0, "1"])
def test_uvarint_rejects_values_outside_storage_contract(value: object) -> None:
    with pytest.raises(ValueError, match="outside the supported range"):
        SQLiteStore._encode_uvarint(value)  # type: ignore[arg-type]


def test_integer_subclass_retains_original_comparison_behavior() -> None:
    class OddInt(int):
        def __lt__(self, other: object) -> bool:
            return True

    assert SQLiteStore._encode_uvarint(OddInt(200)) == b"\xc8\x01"

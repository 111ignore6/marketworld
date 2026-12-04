"""Bounded, versioned, single-run timeline range blocks for future hot sealing.

These are lossless candidates, not authoritative storage. No source rows are
removed and V8 readers/writers remain unchanged.
"""

from __future__ import annotations

import json
import sqlite3
from bisect import bisect_right
from dataclasses import dataclass, replace
from hashlib import sha256
from itertools import zip_longest
from typing import cast

from marketworld.storage.action_locator import K_WAY_SINGLE_RUN_VERSION
from marketworld.storage.block_kernel import native_column_kernel
from marketworld.storage.event_blocks import (
    DEFAULT_BLOCK_BYTES,
    MAX_RAW,
    MAX_ROWS,
    MAX_STORED,
    RANGE_CODECS,
    Row,
    compress,
    decode_rows,
    decompress,
    encode_rows,
    row_input_bytes,
)
from marketworld.storage.hashless_archive import rebuild_hashless_range
from marketworld.storage.sqlite import SQLiteStore, StorageError
from marketworld.storage.stage_profile import profile_stage
from marketworld.storage.wire_schema import TIMELINE, TRADES, TableSpec

VERSION = 1
HASHLESS_VERSION = 2
COMPACT_HEX_VERSION = 3
TRADE_REFERENCE_VERSION = 4
COMPACT_ACTION_HEX_VERSION = 5
RUN_ID_ELIDED_VERSION = 6
HASHLESS_VERSIONS = (
    HASHLESS_VERSION, COMPACT_HEX_VERSION, TRADE_REFERENCE_VERSION,
    COMPACT_ACTION_HEX_VERSION, RUN_ID_ELIDED_VERSION,
)
DOMAIN = b"marketworld-sealed-range-v1\x00"
HASHLESS_DOMAIN = b"marketworld-sealed-range-v2\x00"
COMPACT_HEX_DOMAIN = b"marketworld-sealed-range-v3\x00"
TRADE_REFERENCE_DOMAIN = b"marketworld-sealed-range-v4\x00"
COMPACT_ACTION_HEX_DOMAIN = b"marketworld-sealed-range-v5\x00"
RUN_ID_ELIDED_DOMAIN = b"marketworld-sealed-range-v6\x00"
_V6_TRADE_PLAIN = 0
_V6_TRADE_REFERENCES = 1
_V6_TRADE_REFERENCES_COMPACT = 2
_MAX_UVARINT_VALUE = (1 << 63) - 1
_MAX_REFERENCE_UVARINT = 2 * 16_383


class SealError(ValueError):
    """Invalid or unverified range block."""


@dataclass(frozen=True, slots=True)
class RangeBlock:
    version: int
    run_id: str
    first_sequence: int
    last_sequence: int
    previous_hash: bytes | None
    head_hash: bytes
    codec: str
    timeline_count: int
    trade_count: int
    timeline_raw_bytes: int
    trades_raw_bytes: int
    timeline: bytes
    trades: bytes
    digest: bytes


def _digest(block: RangeBlock) -> bytes:
    if block.version not in (VERSION, *HASHLESS_VERSIONS):
        raise SealError("unsupported range version")
    domain = {
        VERSION: DOMAIN,
        HASHLESS_VERSION: HASHLESS_DOMAIN,
        COMPACT_HEX_VERSION: COMPACT_HEX_DOMAIN,
        TRADE_REFERENCE_VERSION: TRADE_REFERENCE_DOMAIN,
        COMPACT_ACTION_HEX_VERSION: COMPACT_ACTION_HEX_DOMAIN,
        RUN_ID_ELIDED_VERSION: RUN_ID_ELIDED_DOMAIN,
    }[block.version]
    digest = sha256(domain)
    # Unambiguous fixed-order length-prefixed fields. None has its own tag.
    for value in (
        block.version, block.run_id, block.first_sequence, block.last_sequence,
        block.previous_hash, block.head_hash, block.codec, block.timeline_count,
        block.trade_count, block.timeline_raw_bytes, block.trades_raw_bytes,
        block.timeline, block.trades,
    ):
        if value is None:
            digest.update(b"N")
            continue
        if type(value) is int:
            raw = str(value).encode("ascii")
            digest.update(b"I")
        elif isinstance(value, str):
            raw = value.encode("utf-8")
            digest.update(b"S")
        elif isinstance(value, bytes):
            raw = value
            digest.update(b"B")
        else:
            raise SealError("unsupported range metadata")
        digest.update(len(raw).to_bytes(8, "big"))
        digest.update(raw)
    return digest.digest()


def _select_range(
    connection: sqlite3.Connection, spec: TableSpec, run_id: str, first: int, last: int,
) -> sqlite3.Cursor:
    table, fields, keys = spec
    columns = ", ".join(name for name, _ in fields)
    return connection.execute(
        f"SELECT {columns} FROM {table} WHERE run_id=? AND sequence BETWEEN ? AND ? "
        f"ORDER BY {', '.join(keys)}",
        (run_id, first, last),
    )


def _write_uvarint(output: bytearray, value: int) -> None:
    if type(value) is not int or not 0 <= value <= _MAX_UVARINT_VALUE:
        raise SealError("invalid compact range varint")
    while value >= 0x80:
        output.append((value & 0x7F) | 0x80)
        value >>= 7
    output.append(value)


def _read_uvarint(
    data: bytes, offset: int, *, max_value: int = _MAX_UVARINT_VALUE,
) -> tuple[int, int]:
    start = offset
    value = shift = 0
    while True:
        if offset >= len(data) or offset - start >= 10:
            raise SealError("invalid compact range varint")
        byte = data[offset]
        offset += 1
        if shift == 63 and byte > 1:
            raise SealError("compact range varint exceeds 64 bits")
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            break
        shift += 7
    if (
        value > max_value
        or offset - start > 1
        and value < 1 << (7 * (offset - start - 1))
    ):
        raise SealError("noncanonical compact range varint")
    return value, offset


def _zigzag(value: int) -> int:
    return 2 * value if value >= 0 else -2 * value - 1


def _unzigzag(value: int) -> int:
    return (value >> 1) ^ -(value & 1)


def _submit_order_id(event: Row) -> str | None:
    if event[3] != "submit_order":
        return None
    payload_blob, hash_version = event[8], event[13]
    if (
        type(hash_version) is int and hash_version == 4
        and isinstance(payload_blob, bytes) and len(payload_blob) >= 2
        and payload_blob[0] == 1
    ):
        flags = payload_blob[1]
        if flags & 0x80:
            raise SealError("compact submit payload has unknown flags")
        if not flags & 0x02:
            return None
        try:
            length, offset = SQLiteStore._decode_uvarint(memoryview(payload_blob), 2)
            end = offset + length
            if end > len(payload_blob):
                raise SealError("compact submit order ID exceeds payload bounds")
            order_id = bytes(payload_blob[offset:end]).decode("utf-8")
        except (StorageError, UnicodeDecodeError) as exc:
            raise SealError("invalid compact submit order ID") from exc
        if not order_id:
            raise SealError("empty compact submit order ID")
        return order_id
    try:
        payload = SQLiteStore._decode_stored_payload(
            event[3], cast(str, event[7]), payload_blob, cast(int, hash_version),
        )
    except (StorageError, TypeError, ValueError) as exc:
        raise SealError("could not decode submit order identity") from exc
    decoded_order_id = payload.get("order_id")
    if decoded_order_id is not None and (
        not isinstance(decoded_order_id, str) or not decoded_order_id
    ):
        raise SealError("invalid submit order ID")
    return decoded_order_id


def _submit_order_details(event: Row) -> tuple[str, str, str] | None:
    if event[3] != "submit_order" or not isinstance(event[4], str):
        return None
    order_id: object | None
    instrument_id: object | None
    payload_blob, hash_version = event[8], event[13]
    if (
        type(hash_version) is int and hash_version == 4
        and isinstance(payload_blob, bytes) and payload_blob[:1] == b"\x01"
    ):
        if len(payload_blob) < 2 or payload_blob[1] & 0x80:
            raise SealError("compact submit payload has unknown flags")
        flags = payload_blob[1]
        offset = 2
        decoded: dict[int, str] = {}
        for _field, flag in (("order_id", 0x02), ("instrument_id", 0x04)):
            if not flags & flag:
                continue
            try:
                length, offset = SQLiteStore._decode_uvarint(
                    memoryview(payload_blob), offset,
                )
            except StorageError as exc:
                raise SealError("invalid compact submit identity") from exc
            end = offset + length
            if end > len(payload_blob):
                raise SealError("compact submit identity exceeds payload bounds")
            try:
                decoded[flag] = bytes(payload_blob[offset:end]).decode("utf-8")
            except UnicodeDecodeError as exc:
                raise SealError("compact submit identity is not valid UTF-8") from exc
            offset = end
        order_id = decoded.get(0x02)
        instrument_id = decoded.get(0x04)
    else:
        try:
            payload = SQLiteStore._decode_stored_payload(
                event[3], cast(str, event[7]), payload_blob,
                cast(int, hash_version),
            )
        except (StorageError, TypeError, ValueError) as exc:
            raise SealError("could not decode submit identity") from exc
        order_id = payload.get("order_id")
        instrument_id = payload.get("instrument_id")
    if order_id is None or instrument_id is None:
        return None
    if (
        not isinstance(order_id, str) or not order_id
        or not isinstance(instrument_id, str) or not instrument_id
    ):
        raise SealError("invalid submit order or instrument ID")
    return event[4], order_id, instrument_id


def _trade_reference_payload(
    timeline: list[Row], trades: list[Row],
) -> tuple[
    bytes, int, list[Row], list[tuple[int | None, int | None]], dict[int, str],
]:
    """Encode order IDs as bounded references to actions in this same range."""
    local_orders: dict[tuple[str, str], list[int]] = {}
    local_order_ids: dict[int, str] = {}
    local_order_instruments: dict[int, str] = {}
    for event in timeline:
        details = _submit_order_details(event)
        if details is None:
            continue
        participant_id, order_id, _ = details
        if type(event[1]) is not int:
            raise SealError("invalid submit order sequence")
        local_orders.setdefault((participant_id, order_id), []).append(event[1])
        local_order_ids[event[1]] = order_id
        local_order_instruments[event[1]] = details[2]

    first_sequence = cast(int, timeline[0][1])

    codes: list[tuple[int, int]] = []
    deltas = bytearray()
    compacted: list[Row] = []
    targets_by_trade: list[tuple[int | None, int | None]] = []
    references = 0
    for trade in trades:
        sequence = trade[1]
        if type(sequence) is not int or not first_sequence <= sequence < (
            first_sequence + len(timeline)
        ):
            raise SealError("invalid trade sequence for local references")
        current = timeline[sequence - first_sequence]
        current_order_id = local_order_ids.get(sequence)
        encoded = list(trade)
        sides: list[int] = []
        targets: list[int | None] = []
        for participant_index, order_index in ((5, 9), (6, 10)):
            trade_participant_id, trade_order_id = (
                trade[participant_index], trade[order_index],
            )
            target = None
            if isinstance(trade_participant_id, str) and isinstance(trade_order_id, str):
                if (
                    current[3] == "submit_order" and current[4] == trade_participant_id
                    and current_order_id == trade_order_id
                ):
                    target = sequence
                else:
                    candidates = local_orders.get(
                        (trade_participant_id, trade_order_id), (),
                    )
                    position = bisect_right(candidates, sequence) - 1
                    if position >= 0:
                        target = candidates[position]
            if target is None:
                sides.append(0)
                targets.append(None)
                continue
            encoded[order_index] = None
            references += 1
            targets.append(target)
            if target == sequence:
                sides.append(2)
            else:
                sides.append(1)
                _write_uvarint(deltas, _zigzag(target - sequence))
        codes.append((sides[0], sides[1]))
        targets_by_trade.append((targets[0], targets[1]))
        compacted.append(cast(Row, tuple(encoded)))

    side_map = bytearray((len(codes) + 1) // 2)
    for index, (buy, sell) in enumerate(codes):
        if buy == 3 or sell == 3:
            raise SealError("invalid trade reference side")
        nibble = buy | (sell << 2)
        side_map[index // 2] |= nibble << (4 * (index % 2))
    return (
        bytes(side_map + deltas), references, compacted, targets_by_trade,
        local_order_instruments,
    )


def _compact_trade_fields_v5(
    timeline: list[Row], trades: list[Row], compacted: list[Row],
    targets: list[tuple[int | None, int | None]],
    local_instruments: dict[int, str],
    *, compact_redundant_fields: bool = True,
) -> list[Row]:
    if not (len(trades) == len(compacted) == len(targets)):
        raise SealError("v5 trade compaction dimensions differ")
    first_sequence = cast(int, timeline[0][1])
    output: list[Row] = []
    for trade, referenced, target_pair in zip(trades, compacted, targets, strict=True):
        sequence = trade[1]
        if type(sequence) is not int or not first_sequence <= sequence < (
            first_sequence + len(timeline)
        ):
            raise SealError("invalid trade sequence for v5 compaction")
        fields = list(referenced)
        buy_target, sell_target = target_pair
        event = timeline[sequence - first_sequence]
        if compact_redundant_fields:
            for target, participant_index in ((buy_target, 5), (sell_target, 6)):
                if target is not None:
                    fields[participant_index] = None
            if buy_target is not None and sell_target is not None:
                buy_instrument = local_instruments.get(buy_target)
                sell_instrument = local_instruments.get(sell_target)
                if (
                    isinstance(trade[4], str) and buy_instrument == trade[4]
                    and sell_instrument == trade[4]
                ):
                    fields[4] = None
            if type(trade[11]) is int and trade[11] == event[2]:
                fields[11] = None
            trade_id, instrument_id = trade[3], trade[4]
            if isinstance(trade_id, str) and isinstance(instrument_id, str):
                prefix = f"{instrument_id}-"
                suffix = trade_id[len(prefix):] if trade_id.startswith(prefix) else ""
                if (
                    len(suffix) <= 19 and suffix.isascii() and suffix.isdecimal()
                    and str(int(suffix)) == suffix
                ):
                    counter = int(suffix)
                    if 0 < counter <= _MAX_UVARINT_VALUE:
                        fields[3] = b"\x01" + SQLiteStore._encode_uvarint(counter)
        # Run, absolute sequence and per-action ordinal are recoverable from the
        # range and the ordered rows. This removes their repeated row encoding.
        fields[0] = None
        fields[1] = sequence - first_sequence
        fields[2] = None
        output.append(cast(Row, tuple(fields)))
    return output


def _compact_submit_order_hex(
    timeline: list[Row],
) -> tuple[list[Row], int, int]:
    compacted: list[Row] = []
    compacted_order_ids = 0
    compacted_request_hashes = 0
    for event in timeline:
        payload_blob = event[8]
        if (
            event[3] != "submit_order" or type(event[13]) is not int
            or event[13] != 4 or not isinstance(payload_blob, bytes)
            or len(payload_blob) < 2 or payload_blob[0] != 1
        ):
            compacted.append(event)
            continue
        flags = payload_blob[1]
        if flags & 0x80:
            raise SealError("source action payload has reserved flags")
        if not flags & 0x02:
            compacted.append(event)
            continue
        try:
            length, offset = SQLiteStore._decode_uvarint(
                memoryview(payload_blob), 2,
            )
        except StorageError as exc:
            raise SealError("invalid compact submit order ID") from exc
        end = offset + length
        if end > len(payload_blob):
            raise SealError("compact submit order ID exceeds payload bounds")
        order_id = payload_blob[offset:end]
        if (
            len(order_id) not in (32, 64, 128)
            or any(byte not in b"0123456789abcdef" for byte in order_id)
        ):
            compacted.append(event)
            continue
        packed = bytes.fromhex(order_id.decode("ascii"))
        request_hash_blob = event[6]
        if (
            isinstance(request_hash_blob, bytes)
            and request_hash_blob == _request_hash_for_compact_payload(
                event[3], cast(str, event[7]), payload_blob, event[13],
            )
        ):
            request_hash_blob = b"\x02"
            compacted_request_hashes += 1
        encoded = (
            payload_blob[:1] + bytes((flags | 0x80,))
            + SQLiteStore._encode_uvarint(len(packed)) + packed
            + payload_blob[end:]
        )
        row = list(event)
        row[6] = request_hash_blob
        row[8] = encoded
        compacted.append(cast(Row, tuple(row)))
        compacted_order_ids += 1
    return compacted, compacted_order_ids, compacted_request_hashes


def _request_hash_for_compact_payload(
    event_type: str, payload_json: str, payload_blob: bytes, hash_version: int,
) -> bytes:
    try:
        payload = SQLiteStore._decode_stored_payload(
            event_type, payload_json, payload_blob, hash_version,
        )
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    except (StorageError, TypeError, ValueError) as exc:
        raise SealError("could not reconstruct compact action request hash") from exc
    fingerprint = sha256(canonical.encode("utf-8")).hexdigest()
    return SQLiteStore._encode_request_hash(fingerprint)


def _expand_submit_order_hex(timeline: list[Row]) -> tuple[list[Row], int, int]:
    expanded: list[Row] = []
    expanded_order_ids = 0
    expanded_request_hashes = 0
    for event in timeline:
        payload_blob = event[8]
        compacted_order_id = not (
            not isinstance(payload_blob, bytes) or len(payload_blob) < 2
            or payload_blob[0] != 1 or not payload_blob[1] & 0x80
        )
        row = event
        if compacted_order_id:
            if not isinstance(payload_blob, bytes):
                raise SealError("compact hex submit payload is missing")
            flags = payload_blob[1]
            if (
                event[3] != "submit_order" or type(event[13]) is not int
                or event[13] != 4
            ):
                raise SealError("compact hex order ID is attached to a non-submit action")
            if not flags & 0x02:
                raise SealError("invalid compact hex submit flags")
            try:
                length, offset = SQLiteStore._decode_uvarint(
                    memoryview(payload_blob), 2,
                )
            except StorageError as exc:
                raise SealError("invalid compact hex submit order ID") from exc
            end = offset + length
            if length not in (16, 32, 64) or end > len(payload_blob):
                raise SealError("compact hex submit order ID has invalid bounds")
            packed = payload_blob[offset:end]
            if len(packed) != length:
                raise SealError("compact hex submit order ID is truncated")
            order_id = packed.hex().encode("ascii")
            restored = (
                payload_blob[:1] + bytes((flags & 0x7F,))
                + SQLiteStore._encode_uvarint(len(order_id)) + order_id
                + payload_blob[end:]
            )
            row = cast(Row, (*event[:8], restored, *event[9:]))
            expanded_order_ids += 1
        if row[6] == b"\x02":
            rebuilt_request_hash = _request_hash_for_compact_payload(
                cast(str, row[3]), cast(str, row[7]), cast(bytes, row[8]),
                cast(int, row[13]),
            )
            row_values = list(row)
            row_values[6] = rebuilt_request_hash
            row = cast(Row, tuple(row_values))
            expanded_request_hashes += 1
        expanded.append(row)
    return expanded, expanded_order_ids, expanded_request_hashes


def _decode_trade_references(
    raw: bytes, timeline: list[Row], count: int, first_sequence: int,
    *, v5: bool = False, run_id: str = "", omit_run_id: bool = False,
) -> list[Row]:
    map_bytes = (count + 1) // 2
    if len(raw) <= map_bytes:
        raise SealError("truncated trade reference payload")
    side_map = raw[:map_bytes]
    local_order_details = (
        [_submit_order_details(event) for event in timeline]
        if v5 else [None] * len(timeline)
    )
    local_order_ids = (
        [] if v5 else [_submit_order_id(event) for event in timeline]
    )
    cursor = map_bytes
    codes: list[tuple[int, int]] = []
    offsets: list[tuple[int | None, int | None]] = []
    for index in range(count):
        nibble = (side_map[index // 2] >> (4 * (index % 2))) & 0x0F
        buy, sell = nibble & 0x03, (nibble >> 2) & 0x03
        if buy == 3 or sell == 3:
            raise SealError("invalid trade reference code")
        row_offsets: list[int | None] = []
        for code in (buy, sell):
            if code == 1:
                packed, cursor = _read_uvarint(
                    raw, cursor, max_value=_MAX_REFERENCE_UVARINT,
                )
                decoded_delta = _unzigzag(packed)
                if decoded_delta == 0 or abs(decoded_delta) >= 16_384:
                    raise SealError("invalid same-range trade reference offset")
                row_offsets.append(decoded_delta)
            else:
                row_offsets.append(None)
        codes.append((buy, sell))
        offsets.append((row_offsets[0], row_offsets[1]))
    if count % 2 and side_map[-1] & 0xF0:
        raise SealError("nonzero trade reference padding")
    stored = decode_rows(
        raw[cursor:], count, len(TRADES) - int(omit_run_id), "column",
        compact_hex_identifiers=True,
    )
    if omit_run_id and not v5:
        stored = [(run_id, *row) for row in stored]
    restored: list[Row] = []
    prior_sequence: int | None = None
    expected_trade_index = 0
    for row, (buy_code, sell_code), (buy_delta, sell_delta) in zip(
        stored, codes, offsets, strict=True,
    ):
        fields = list(row)
        if v5:
            if omit_run_id:
                relative_sequence = fields[0]
                if (
                    fields[1] is not None or type(relative_sequence) is not int
                    or not 0 <= relative_sequence < len(timeline)
                ):
                    raise SealError("invalid v6 trade row coordinates")
                trade_sequence = first_sequence + relative_sequence
                sequence_tail = fields[2:]
            else:
                relative_sequence = fields[1]
                if (
                    fields[0] is not None or fields[2] is not None
                    or type(relative_sequence) is not int
                    or not 0 <= relative_sequence < len(timeline)
                ):
                    raise SealError("invalid v5 trade row coordinates")
                trade_sequence = first_sequence + relative_sequence
                sequence_tail = fields[3:]
            if trade_sequence == prior_sequence:
                expected_trade_index += 1
            else:
                expected_trade_index = 0
                prior_sequence = trade_sequence
            fields = [run_id, trade_sequence, expected_trade_index, *sequence_tail]
        else:
            sequence_value = fields[1]
            if type(sequence_value) is not int:
                raise SealError("invalid trade sequence for local reference")
            trade_sequence = sequence_value
        reference_details: list[tuple[str, str, str] | None] = [None, None]
        for code, ref_delta, participant_index, order_index in (
            (buy_code, buy_delta, 5, 9), (sell_code, sell_delta, 6, 10),
        ):
            order_id = fields[order_index]
            if code == 0:
                if (
                    not isinstance(order_id, str) or not order_id
                    or not isinstance(fields[participant_index], str)
                    or not fields[participant_index]
                ):
                    raise SealError("missing unreferenced trade order ID")
                continue
            if order_id is not None:
                raise SealError("referenced trade order ID was also stored")
            if not v5 and not isinstance(fields[participant_index], str):
                raise SealError("missing participant for referenced trade order")
            if code == 2:
                target_sequence = trade_sequence
            else:
                if ref_delta is None:
                    raise SealError("missing same-range trade reference offset")
                target_sequence = trade_sequence + ref_delta
            offset = target_sequence - first_sequence
            if not 0 <= offset < len(timeline):
                raise SealError("trade order reference falls outside its range")
            event = timeline[offset]
            details = (
                local_order_details[offset] if v5 else None
            )
            order_id = local_order_ids[offset] if not v5 else None
            participant_id = event[4]
            if (
                event[1] != target_sequence or event[3] != "submit_order"
                or (v5 and details is None)
                or (not v5 and (not isinstance(participant_id, str)
                                or order_id is None or not order_id))
                or target_sequence > trade_sequence
            ):
                raise SealError("trade order reference identity mismatch")
            if fields[participant_index] is not None and (
                fields[participant_index] != participant_id
            ):
                raise SealError("trade participant differs from referenced submit")
            if v5 and details is not None:
                fields[participant_index] = details[0]
                fields[order_index] = details[1]
                reference_details[0 if participant_index == 5 else 1] = details
            elif not v5 and order_id is not None:
                fields[order_index] = order_id
        if v5:
            instrument_id = fields[4]
            if instrument_id is None:
                buy_details, sell_details = reference_details
                if (
                    buy_details is None or sell_details is None
                    or buy_details[2] != sell_details[2]
                ):
                    raise SealError("v5 trade instrument cannot be reconstructed")
                instrument_id = buy_details[2]
                fields[4] = instrument_id
            if not isinstance(instrument_id, str) or not instrument_id:
                raise SealError("invalid v5 trade instrument")
            trade_id = fields[3]
            if isinstance(trade_id, bytes):
                if not trade_id.startswith(b"\x01"):
                    raise SealError("invalid compact trade ID marker")
                counter, end = _read_uvarint(trade_id, 1)
                if counter <= 0 or end != len(trade_id):
                    raise SealError("invalid compact trade ID counter")
                fields[3] = f"{instrument_id}-{counter}"
            elif not isinstance(trade_id, str) or not trade_id:
                raise SealError("missing v5 trade ID")
            if fields[11] is None:
                tick = timeline[trade_sequence - first_sequence][2]
                if type(tick) is not int:
                    raise SealError("v5 trade execution tick is invalid")
                fields[11] = tick
        restored.append(cast(Row, tuple(fields)))
    return restored


def _encode_range_rows(
    rows: list[Row], columns: int, *, compact_hex: bool, omit_run_id: bool,
) -> bytes:
    if omit_run_id:
        return encode_rows(
            [row[1:] for row in rows], "column", columns - 1,
            compact_hex_identifiers=compact_hex,
        )
    return encode_rows(
        rows, "column", columns, compact_hex_identifiers=compact_hex,
    )


def _decode_range_rows(
    data: bytes, count: int, columns: int, *, compact_hex: bool,
    omit_run_id: bool, run_id: str,
) -> list[Row]:
    rows = decode_rows(
        data, count, columns - int(omit_run_id), "column",
        compact_hex_identifiers=compact_hex,
    )
    if omit_run_id:
        return [(run_id, *row) for row in rows]
    return rows


TIMELINE_SPEC: TableSpec = ("timeline", TIMELINE, ("run_id", "sequence"))
TRADE_SPEC: TableSpec = ("action_trades", TRADES, ("run_id", "sequence", "trade_index"))


def _read_bounded(
    connection: sqlite3.Connection, spec: TableSpec,
    run_id: str, first: int, last: int, budget: int,
) -> list[Row]:
    with profile_stage("raw_row_read") as sample:
        rows: list[Row] = []
        used = 5 * len(spec[1])
        for record in _select_range(connection, spec, run_id, first, last):
            row = cast(Row, tuple(record))
            used += row_input_bytes(row)
            if len(rows) >= MAX_ROWS or used > budget:
                raise SealError("range exceeds bounded row or byte budget")
            rows.append(row)
        if sample is not None:
            sample.input_bytes = used - 5 * len(spec[1])
            sample.output_bytes = sample.input_bytes
        return rows


def _validate_rows(
    block: RangeBlock, timeline: list[Row], trades: list[Row],
) -> None:
    if len(timeline) != block.timeline_count or len(trades) != block.trade_count:
        raise SealError("range row counts differ")
    previous = block.previous_hash
    for index, row in enumerate(timeline):
        if row[0] != block.run_id or row[1] != block.first_sequence + index:
            raise SealError("noncontiguous or foreign timeline row")
        # v8 compact events may omit the stored previous hash; when present
        # it must agree with the logical predecessor. Preserve nulls exactly.
        if row[11] is not None and row[11] != previous:
            raise SealError("stored previous hash does not match predecessor")
        if not isinstance(row[12], bytes) or len(row[12]) != 32:
            raise SealError("invalid event hash")
        previous = row[12]
    if previous != block.head_hash:
        raise SealError("range head mismatch")
    prior_sequence = 0
    expected_index = 0
    for row in trades:
        sequence = row[1]
        if (
            row[0] != block.run_id or type(sequence) is not int
            or not block.first_sequence <= sequence <= block.last_sequence
        ):
            raise SealError("trade outside range")
        if sequence != prior_sequence:
            if sequence < prior_sequence:
                raise SealError("trade sequence out of order")
            expected_index = 0
            prior_sequence = sequence
        if type(row[2]) is not int or row[2] != expected_index:
            raise SealError("trade index is not contiguous")
        expected_index += 1


def decode_range(block: RangeBlock) -> tuple[list[Row], list[Row]]:
    """Validate framing and decode bounded blocks; not a full run hash-chain check."""
    if (
        block.version not in (VERSION, *HASHLESS_VERSIONS)
        or not block.run_id
        or block.codec not in RANGE_CODECS
        or not 1 <= block.first_sequence <= block.last_sequence
        or not 1 <= block.timeline_count <= MAX_ROWS
        or block.timeline_count != block.last_sequence - block.first_sequence + 1
        or not 0 <= block.trade_count <= MAX_ROWS
        or len(block.head_hash) != 32
        or (block.previous_hash is not None and len(block.previous_hash) != 32)
        or (block.first_sequence == 1) != (block.previous_hash is None)
        or not 0 < block.timeline_raw_bytes <= MAX_RAW
        or not 0 < len(block.timeline) <= MAX_STORED
        or (block.trade_count == 0 and (block.trades or block.trades_raw_bytes))
        or (block.trade_count > 0 and not 0 < block.trades_raw_bytes <= MAX_RAW)
        or len(block.trades) > MAX_STORED
        or len(block.digest) != 32
    ):
        raise SealError("invalid range metadata")
    if _digest(block) != block.digest:
        raise SealError("range digest mismatch")
    compact_hex = block.version in (
        COMPACT_HEX_VERSION, TRADE_REFERENCE_VERSION,
        COMPACT_ACTION_HEX_VERSION, RUN_ID_ELIDED_VERSION,
    )
    raw_trades: bytes | None = None
    v6_trade_mode = _V6_TRADE_PLAIN
    if block.trade_count and block.version == RUN_ID_ELIDED_VERSION:
        packed_trades = decompress(block.trades, block.codec, block.trades_raw_bytes)
        if not packed_trades or packed_trades[0] not in (
            _V6_TRADE_PLAIN, _V6_TRADE_REFERENCES, _V6_TRADE_REFERENCES_COMPACT,
        ):
            raise SealError("invalid v6 trade encoding tag")
        v6_trade_mode = packed_trades[0]
        raw_trades = packed_trades[1:]
    timeline = _decode_range_rows(
        decompress(block.timeline, block.codec, block.timeline_raw_bytes),
        block.timeline_count, len(TIMELINE), compact_hex=compact_hex,
        omit_run_id=block.version == RUN_ID_ELIDED_VERSION, run_id=block.run_id,
    )
    if block.version == COMPACT_ACTION_HEX_VERSION or (
        block.version == RUN_ID_ELIDED_VERSION
        and (
            v6_trade_mode == _V6_TRADE_REFERENCES_COMPACT
            or block.trade_count == 0
        )
    ):
        timeline, compacted_payloads, _ = _expand_submit_order_hex(timeline)
        if compacted_payloads == 0 and (
            block.version == COMPACT_ACTION_HEX_VERSION
            or v6_trade_mode == _V6_TRADE_REFERENCES_COMPACT
        ):
            raise SealError("compact range contains no compact submit order IDs")
    if block.trade_count:
        if raw_trades is None:
            raw_trades = decompress(block.trades, block.codec, block.trades_raw_bytes)
        if block.version == RUN_ID_ELIDED_VERSION:
            if v6_trade_mode == _V6_TRADE_PLAIN:
                trades = _decode_range_rows(
                    raw_trades, block.trade_count, len(TRADES), compact_hex=True,
                    omit_run_id=True, run_id=block.run_id,
                )
            else:
                trades = _decode_trade_references(
                    raw_trades, timeline, block.trade_count, block.first_sequence,
                    v5=v6_trade_mode == _V6_TRADE_REFERENCES_COMPACT,
                    run_id=block.run_id, omit_run_id=True,
                )
        elif block.version in (TRADE_REFERENCE_VERSION, COMPACT_ACTION_HEX_VERSION):
            trades = _decode_trade_references(
                raw_trades, timeline, block.trade_count, block.first_sequence,
                v5=block.version == COMPACT_ACTION_HEX_VERSION,
                run_id=block.run_id,
            )
        else:
            trades = decode_rows(
                raw_trades, block.trade_count, len(TRADES), "column",
                compact_hex_identifiers=compact_hex,
            )
    else:
        trades = []
    if block.version in HASHLESS_VERSIONS:
        try:
            timeline, rebuilt_head = rebuild_hashless_range(
                block.run_id, block.first_sequence, block.previous_hash, timeline, trades,
            )
        except StorageError as exc:
            raise SealError("could not rebuild hashless event chain") from exc
        if rebuilt_head != block.head_hash:
            raise SealError("rebuilt hashless range head differs")
    # Whole-column ABI 2 enforces the same expanded scalar budget during
    # decoding, before constructing Python rows. Do not repeat that scan.
    # The Python and bit-only paths still require the full budget check.
    if compact_hex or native_column_kernel() is None:
        for rows, columns in ((timeline, TIMELINE), (trades, TRADES)):
            if sum(map(row_input_bytes, rows)) + 5 * len(columns) > MAX_RAW:
                raise SealError("decoded scalar budget exceeded")
    _validate_rows(block, timeline, trades)
    return timeline, trades


def build_range(
    connection: sqlite3.Connection,
    run_id: str,
    first: int,
    last: int,
    *,
    codec: str = "deflate",
    byte_budget: int = DEFAULT_BLOCK_BYTES,
    identity_sink: list[tuple[str, str, str, int]] | None = None,
    omit_chain_hashes: bool = False,
    compact_hex_identifiers: bool = False,
    reference_trade_order_ids: bool = False,
    omit_run_id: bool = False,
) -> RangeBlock:
    """Encode one bounded range inside the caller's consistent V8 transaction."""
    if not connection.in_transaction:
        raise SealError("consistent source transaction required")
    if (
        not run_id or type(first) is not int or type(last) is not int
        or not 1 <= first <= last or last - first + 1 > MAX_ROWS
        or codec not in (*RANGE_CODECS, "auto") or not 1 <= byte_budget <= MAX_RAW
        or type(omit_chain_hashes) is not bool
        or type(compact_hex_identifiers) is not bool
        or type(reference_trade_order_ids) is not bool
        or type(omit_run_id) is not bool
        or (compact_hex_identifiers and not omit_chain_hashes)
        or (reference_trade_order_ids and not compact_hex_identifiers)
        or (omit_run_id and not omit_chain_hashes)
    ):
        raise SealError("invalid range settings")
    if connection.execute("PRAGMA user_version").fetchone()[0] != 8:
        raise SealError("range builder requires schema v8")
    head = connection.execute(
        "SELECT head_sequence FROM runs WHERE run_id=?", (run_id,),
    ).fetchone()
    if head is None or last > head[0]:
        raise SealError("range exceeds committed head")
    previous = None
    if first > 1:
        anchor = connection.execute(
            "SELECT event_hash FROM timeline WHERE run_id=? AND sequence=?",
            (run_id, first - 1),
        ).fetchone()
        if anchor is None or not isinstance(anchor[0], bytes):
            raise SealError("range predecessor missing")
        previous = anchor[0]
    return _encode_range(
        connection, run_id, first, last, previous, codec, byte_budget,
        identity_sink=identity_sink, omit_chain_hashes=omit_chain_hashes,
        compact_hex_identifiers=compact_hex_identifiers,
        reference_trade_order_ids=reference_trade_order_ids,
        omit_run_id=omit_run_id,
    )


def build_hot_range(
    connection: sqlite3.Connection, run_id: str, first: int, last: int,
    *, codec: str = "deflate", byte_budget: int = DEFAULT_BLOCK_BYTES,
    identity_sink: list[tuple[str, str, str, int]] | None = None,
    omit_chain_hashes: bool = False,
    compact_hex_identifiers: bool = False,
    reference_trade_order_ids: bool = False,
    omit_run_id: bool = False,
) -> RangeBlock:
    """Encode the next contiguous hybrid hot range in the caller's transaction."""
    if not connection.in_transaction:
        raise SealError("consistent source transaction required")
    if (
        not run_id or type(first) is not int or type(last) is not int
        or not 1 <= first <= last or last - first + 1 > MAX_ROWS
        or codec not in (*RANGE_CODECS, "auto") or not 1 <= byte_budget <= MAX_RAW
        or type(omit_chain_hashes) is not bool
        or type(compact_hex_identifiers) is not bool
        or type(reference_trade_order_ids) is not bool
        or type(omit_run_id) is not bool
        or (compact_hex_identifiers and not omit_chain_hashes)
        or (reference_trade_order_ids and not compact_hex_identifiers)
        or (omit_run_id and not omit_chain_hashes)
        or connection.execute("PRAGMA user_version").fetchone()[0] not in (
            9, 10, 11, 13, K_WAY_SINGLE_RUN_VERSION, 15, 16,
        )
    ):
        raise SealError("invalid hybrid range settings")
    row = connection.execute(
        "SELECT p.last_sequence,p.head_hash,r.head_sequence "
        "FROM sealed_prefix p JOIN runs r ON r.run_id=p.run_id WHERE p.run_id=?",
        (run_id,),
    ).fetchone()
    if (
        row is None or first != int(row[0]) + 1 or last > int(row[2])
        or not isinstance(row[1], bytes) or len(row[1]) != 32
    ):
        raise SealError("hybrid range does not extend the sealed anchor")
    return _encode_range(
        connection, run_id, first, last, row[1], codec, byte_budget,
        identity_sink=identity_sink, omit_chain_hashes=omit_chain_hashes,
        compact_hex_identifiers=compact_hex_identifiers,
        reference_trade_order_ids=reference_trade_order_ids,
        omit_run_id=omit_run_id,
    )


def _encode_range(
    connection: sqlite3.Connection, run_id: str, first: int, last: int,
    previous: bytes | None, codec: str, byte_budget: int,
    *, identity_sink: list[tuple[str, str, str, int]] | None = None,
    omit_chain_hashes: bool = False,
    compact_hex_identifiers: bool = False,
    reference_trade_order_ids: bool = False,
    omit_run_id: bool = False,
) -> RangeBlock:
    if (type(omit_chain_hashes) is not bool or type(compact_hex_identifiers) is not bool
            or type(reference_trade_order_ids) is not bool or type(omit_run_id) is not bool
            or (compact_hex_identifiers and not omit_chain_hashes)
            or (reference_trade_order_ids and not compact_hex_identifiers)
            or (omit_run_id and not omit_chain_hashes)):
        raise SealError("invalid range encoding settings")
    old_limit = connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, byte_budget)
    try:
        timeline = _read_bounded(connection, TIMELINE_SPEC, run_id, first, last, byte_budget)
        trades = _read_bounded(connection, TRADE_SPEC, run_id, first, last, byte_budget)
    finally:
        connection.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, old_limit)
    if len(timeline) != last - first + 1:
        raise SealError("source timeline range incomplete")
    head_hash = timeline[-1][12]
    if not isinstance(head_hash, bytes):
        raise SealError("invalid source head hash")
    if omit_chain_hashes:
        compact_timeline: list[Row] = []
        for row in timeline:
            stored_previous, event_hash = row[11], row[12]
            if stored_previous is not None and (
                not isinstance(stored_previous, bytes) or len(stored_previous) != 32
            ):
                raise SealError("invalid redundant previous hash")
            if not isinstance(event_hash, bytes) or len(event_hash) != 32:
                raise SealError("invalid event hash")
            compact_timeline.append((
                *row[:11], b"" if stored_previous is not None else None,
                None, *row[13:],
            ))
    else:
        compact_timeline = timeline
    raw_timeline = _encode_range_rows(
        compact_timeline, len(TIMELINE), compact_hex=compact_hex_identifiers,
        omit_run_id=omit_run_id,
    )
    raw_trades = _encode_range_rows(
        trades, len(TRADES), compact_hex=compact_hex_identifiers,
        omit_run_id=omit_run_id,
    ) if trades else b""
    range_version = RUN_ID_ELIDED_VERSION if omit_run_id else (
        COMPACT_HEX_VERSION if compact_hex_identifiers else
        HASHLESS_VERSION if omit_chain_hashes else VERSION
    )
    if omit_run_id and trades:
        raw_trades = bytes((_V6_TRADE_PLAIN,)) + raw_trades
    payload_candidates = [(range_version, raw_timeline, raw_trades)]
    if reference_trade_order_ids:
        compacted_timeline, compacted_payloads, _ = (
            _compact_submit_order_hex(compact_timeline)
        )
        compacted_timeline_payload = _encode_range_rows(
            compacted_timeline, len(TIMELINE), compact_hex=True,
            omit_run_id=omit_run_id,
        ) if compacted_payloads else b""
        if not trades and compacted_payloads:
            # The compact-action layout also supports hashless ranges without
            # trade rows. Keep this candidate so resting-order workloads can
            # compact submit IDs and reconstructible request hashes instead of
            # silently falling back to an earlier layout because there are no
            # trades.
            payload_candidates.append((
                RUN_ID_ELIDED_VERSION if omit_run_id else COMPACT_ACTION_HEX_VERSION,
                compacted_timeline_payload, b"",
            ))
        elif trades:
            (
                reference_prefix, reference_count, compacted_trades,
                reference_targets, local_order_instruments,
            ) = _trade_reference_payload(timeline, trades)
            # Rebuild the column payload with one or both same-range action IDs
            # omitted from the trade rows; the prefix describes their exact source.
            referenced_rows = _encode_range_rows(
                compacted_trades, len(TRADES), compact_hex=True,
                omit_run_id=omit_run_id,
            )
            referenced_payload = (
                bytes((_V6_TRADE_REFERENCES,)) if omit_run_id else b""
            ) + reference_prefix + referenced_rows
            if reference_count and len(referenced_payload) < len(raw_trades):
                payload_candidates.append((
                    RUN_ID_ELIDED_VERSION if omit_run_id else TRADE_REFERENCE_VERSION,
                    raw_timeline, referenced_payload,
                ))
            if reference_count and compacted_payloads:
                coordinate_compacted_rows = _compact_trade_fields_v5(
                    timeline, trades, compacted_trades, reference_targets,
                    local_order_instruments, compact_redundant_fields=False,
                )
                coordinate_compacted_payload = (
                    bytes((_V6_TRADE_REFERENCES_COMPACT,)) if omit_run_id else b""
                ) + reference_prefix + _encode_range_rows(
                    coordinate_compacted_rows, len(TRADES), compact_hex=True,
                    omit_run_id=omit_run_id,
                )
                payload_candidates.append((
                    RUN_ID_ELIDED_VERSION if omit_run_id else COMPACT_ACTION_HEX_VERSION,
                    compacted_timeline_payload,
                    coordinate_compacted_payload,
                ))
                compacted_trade_rows = _compact_trade_fields_v5(
                    timeline, trades, compacted_trades, reference_targets,
                    local_order_instruments,
                )
                compacted_trade_payload = (
                    bytes((_V6_TRADE_REFERENCES_COMPACT,)) if omit_run_id else b""
                ) + reference_prefix + _encode_range_rows(
                    compacted_trade_rows, len(TRADES), compact_hex=True,
                    omit_run_id=omit_run_id,
                )
                if compacted_trade_payload != coordinate_compacted_payload:
                    payload_candidates.append((
                        RUN_ID_ELIDED_VERSION if omit_run_id else COMPACT_ACTION_HEX_VERSION,
                        compacted_timeline_payload,
                        compacted_trade_payload,
                    ))
    # Adaptive compression is an opt-in construction policy, not a new
    # persisted codec. Evaluate the actual payload bytes, including framing.
    # Missing optional dependencies fail explicitly rather than silently
    # altering the candidate set. Only the best payload pair is retained.
    choices = ("zstd", "deflate", "lz4") if codec == "auto" else (codec,)
    best: tuple[int, int, str, bytes, bytes, int, int] | None = None
    for candidate_version, candidate_timeline, candidate_trades in payload_candidates:
        for choice in choices:
            encoded_timeline = compress(candidate_timeline, choice)
            encoded_trades = compress(candidate_trades, choice) if trades else b""
            size = len(encoded_timeline) + len(encoded_trades)
            if best is None or size < best[0]:
                best = (
                    size, candidate_version, choice, encoded_timeline,
                    encoded_trades, len(candidate_timeline), len(candidate_trades),
                )
    if best is None:
        raise SealError("no compression candidate")
    (
        _, range_version, selected, encoded_timeline, encoded_trades,
        raw_timeline_bytes, raw_trades_bytes,
    ) = best
    block = RangeBlock(
        range_version,
        run_id, first, last, previous, head_hash, selected,
        len(timeline), len(trades), raw_timeline_bytes, raw_trades_bytes,
        encoded_timeline, encoded_trades, b"",
    )
    block = replace(block, digest=_digest(block))
    decoded = decode_range(block)
    # Exact storage-class comparison, not just Python numeric equality.
    for source_rows, restored_rows in zip((timeline, trades), decoded, strict=True):
        for source, restored in zip_longest(source_rows, restored_rows):
            if (
                source is None or restored is None or source != restored
                or tuple(map(type, source)) != tuple(map(type, restored))
            ):
                raise SealError("range encoding changed source evidence")
    if identity_sink is not None:
        # The block has now passed the exact typed source roundtrip.
        # Reuse these same bounded source rows for the locator insertion.
        for source in timeline:
            if source[4] is not None and source[5] is not None:
                if not isinstance(source[4], str) or not isinstance(source[5], str):
                    raise SealError("invalid source action identity")
                identity_sink.append((run_id, source[4], source[5], cast(int, source[1])))
    return block


def verify_range_source(connection: sqlite3.Connection, block: RangeBlock) -> None:
    """Compare a persisted candidate against a consistent authoritative V8 snapshot."""
    if not connection.in_transaction:
        raise SealError("consistent source transaction required")
    if block.first_sequence > 1:
        predecessor = connection.execute(
            "SELECT event_hash FROM timeline WHERE run_id=? AND sequence=?",
            (block.run_id, block.first_sequence - 1),
        ).fetchone()
        if predecessor is None or predecessor[0] != block.previous_hash:
            raise SealError("source predecessor differs from sealed range")
    decoded = decode_range(block)
    for spec, rows in zip((TIMELINE_SPEC, TRADE_SPEC), decoded, strict=True):
        source = _select_range(
            connection, spec, block.run_id, block.first_sequence, block.last_sequence,
        )
        for left, right in zip_longest(source, rows):
            if (
                left is None or right is None or tuple(left) != right
                or tuple(map(type, left)) != tuple(map(type, right))
            ):
                raise SealError("sealed range differs from live evidence")

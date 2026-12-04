"""Isolated validated request decoding comparison; no production codec change."""

import argparse
import json
import statistics
import time
from pathlib import Path
from typing import Annotated

import msgspec

from marketworld.api.app import SubmitOrderBody
from marketworld.market.models import Side


class Submit(msgspec.Struct, forbid_unknown_fields=True):
    order_id: Annotated[str, msgspec.Meta(min_length=1)]
    instrument_id: Annotated[str, msgspec.Meta(min_length=1)]
    side: Side
    price_ticks: Annotated[int, msgspec.Meta(gt=0)]
    quantity: Annotated[int, msgspec.Meta(gt=0)]
    expected_revision: Annotated[int, msgspec.Meta(ge=0)] | None = None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rows", type=int, default=30000)
    args = parser.parse_args()
    if not 1 <= args.rows <= 100000:
        parser.error("rows outside bounded workload")
    records = [
        {"order_id": f"order-{i}", "instrument_id": "ACME", "side": "buy",
         "price_ticks": 100 + i % 50, "quantity": i % 7 + 1, "expected_revision": i}
        for i in range(args.rows)
    ]
    json_rows = [json.dumps(record, separators=(",", ":")).encode() for record in records]
    binary_rows = [msgspec.msgpack.encode(record) for record in records]
    json_decoder = msgspec.json.Decoder(Submit)
    binary_decoder = msgspec.msgpack.Decoder(Submit)

    def fields(value):
        return (
            value.order_id, value.instrument_id, value.side, value.price_ticks,
            value.quantity, value.expected_revision,
        )

    def pydantic_split(data):
        return SubmitOrderBody.model_validate(json.loads(data))

    for raw, binary in zip(json_rows, binary_rows, strict=True):
        expected = fields(pydantic_split(raw))
        if (fields(SubmitOrderBody.model_validate_json(raw)) != expected
                or fields(json_decoder.decode(raw)) != expected
                or fields(binary_decoder.decode(binary)) != expected):
            raise RuntimeError("typed request fields differ")
    cases = {
        "json_plus_pydantic": (pydantic_split, json_rows),
        "pydantic_json": (SubmitOrderBody.model_validate_json, json_rows),
        "msgspec_json": (json_decoder.decode, json_rows),
        "msgspec_msgpack": (binary_decoder.decode, binary_rows),
    }
    timings = {name: [] for name in cases}
    names = list(cases)
    for repeat in range(4):
        for name in names[repeat:] + names[:repeat]:
            decode, rows = cases[name]
            start = time.perf_counter()
            for row in rows:
                decode(row)
            timings[name].append(time.perf_counter() - start)
    result = {
        "rows": args.rows, "samples_seconds": timings,
        "median_decodes_per_second": {
            name: args.rows / statistics.median(values) for name, values in timings.items()
        },
        "json_bytes": sum(map(len, json_rows)),
        "msgpack_bytes": sum(map(len, binary_rows)),
        "typed_fields_equal": True,
        "notes": [
            "Valid typed requests only; not equivalent coercion/error semantics.",
            "Encoding, HTTP, queue, transaction and network excluded.",
            "msgspec is installed in this lab only, not a runtime dependency.",
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

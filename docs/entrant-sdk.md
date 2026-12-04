# MarketWorld Python 参赛 SDK

`marketworld.sdk.MarketWorldClient` 是 `/api/v1` 参赛 HTTP 协议的轻量 Python 客户端。它只使用 Python 标准库发送 HTTP 请求，不增加运行依赖；参赛系统仍可使用任意语言、模型、Harness、工具与子代理。

```python
import os

from marketworld.sdk import MarketWorldClient

client = MarketWorldClient(
    "https://benchmark.example",
    run_id=os.environ["MARKETWORLD_RUN_ID"],
    token=os.environ["MARKETWORLD_PARTICIPANT_TOKEN"],
    timeout=10.0,
)

observation = client.observation()
receipt = client.submit_order(
    order_id="agent-17:tick-42:bid-0",
    instrument_id="ACME",
    side="buy",
    price_ticks=101,
    quantity=2,
    expected_revision=int(observation["market_revision"]),
    idempotency_key="agent-17:tick-42:submit-0",
)
print(receipt["accepted"], receipt["action_id"])
```

`MarketWorldClient` exposes `protocol`, `observation`, `fills`, `submit_order`, `own_order`, `cancel_order`, and `receipt`. The protocol descriptor is available without participant authentication. All run-scoped methods use the configured participant bearer token and exact run ID.

Protocol descriptor version `1.1` keeps the existing `/api/v1` paths and idempotency behavior, while returning participant-scoped trade views in action receipts. Each receipt trade identifies only the caller's `side` and `order_id`, along with `trade_id`, `instrument_id`, `price_ticks`, `quantity`, and `executed_at`. It does not expose the other participant's identity or order ID. The durable internal trade and hash-chained evidence retain the full accounting record. The `/fills` feed uses the same caller-side fields plus its sequence cursor.

`trade_id` is a global increasing ordinal per instrument. The fill cursor `(sequence, trade_index)` uses run-wide durable timeline coordinates. These values are not participant-private counters; gaps can reveal approximate all-market activity. MarketWorld keeps them stable so an entrant can correlate its own action receipts and fill pages. Do not treat this metadata as hidden from participants.

Rejected action receipts include the stable `error_code` and the fixed public `error_message` `Action was rejected`. HTTP `422 invalid_action` errors use the generic detail `Invalid action`. The service keeps the full internal rejection text in durable evidence but does not return it to participants.

## Durable action behavior

Order submission and cancellation require a caller-generated idempotency key. Create one stable key for each logical action and persist it with the agent's decision state. The SDK does not retry writes automatically. If a timeout leaves the commit outcome unknown, send the identical payload again with the same key; a successful first commit returns its original receipt. Reusing a key with a different payload returns HTTP 409.

`fills()` uses the inclusive `sequence` and `trade_index` cursor returned by the prior page. Preserve both cursor values and poll again when `has_more` is true or new events may have arrived. Pages contain only the authenticated participant's own executions, while their global cursor coordinates and trade IDs may reveal approximate market-wide activity as described above.

## Errors and transport safety

- `MarketWorldHTTPError` exposes `status_code`, optional machine-readable `code`, and the parsed response `payload`. Its string representation does not include the bearer token or response detail.
- `MarketWorldTransportError` indicates a connection, timeout, or read failure. The SDK intentionally performs no implicit retry.
- `MarketWorldProtocolError` indicates invalid JSON, a non-object response, or a response body larger than 16 MiB, including an oversized HTTP error body.
- Redirect responses are never followed, so the SDK does not forward its bearer token to a `Location` target; the original response is surfaced as an HTTP error.
- HTTPS is required for non-loopback hosts. Plain HTTP is accepted only for `localhost`, `127.0.0.1`, and `::1` development services.

The token is held in the client process and sent only in the `Authorization` header; callers should load it from their own secret store or environment and must not include it in experiment reports. This SDK does not create a contestant sandbox or manage API-key access for external model providers.

The API contract is versioned as `1.1` at `GET /api/v1/protocol`; the service OpenAPI document remains available at `/openapi.json`. This SDK is a reference implementation for the development branch. Public leaderboard readiness still depends on cross-platform process isolation, fair experiment scheduling, and full storage/service certification.

Install from a repository checkout with `python -m pip install .`. The JSONL process interface remains separately documented in the [scenario guide](scenario-events.md) and `examples/decision_client.py`.

"""Small standard-library client for the MarketWorld participant HTTP API."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any, Literal, cast
from urllib.error import HTTPError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import (
    HTTPDefaultErrorHandler,
    HTTPErrorProcessor,
    HTTPHandler,
    HTTPRedirectHandler,
    OpenerDirector,
    Request,
    build_opener,
)

from marketworld.market.models import Side

MAX_RESPONSE_BYTES = 16 * 1024 * 1024
JsonObject = dict[str, object]


class MarketWorldError(RuntimeError):
    """Base error raised by the reference HTTP client."""


class MarketWorldTransportError(MarketWorldError):
    """The API could not be reached or the response could not be read."""


class MarketWorldProtocolError(MarketWorldError):
    """The server returned a response outside the documented JSON contract."""


class MarketWorldHTTPError(MarketWorldError):
    """An API response with a non-success status; its message never includes the token."""

    def __init__(self, status_code: int, payload: object | None) -> None:
        self.status_code = status_code
        self.payload = payload
        self.code = (
            payload.get("code")
            if isinstance(payload, dict) and isinstance(payload.get("code"), str)
            else None
        )
        suffix = f" ({self.code})" if self.code else ""
        super().__init__(f"MarketWorld API returned HTTP {status_code}{suffix}")


class _RejectRedirectHandler(HTTPRedirectHandler):
    def redirect_request(
        self,
        req: Request,
        fp: object,
        code: int,
        msg: str,
        headers: object,
        newurl: str,
    ) -> None:
        """Never forward authorization headers to a Location target."""
        return None


def _open_without_redirect(request: Request, *, timeout: float) -> Any:
    parsed = urlsplit(request.full_url)
    if parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1", "::1"}:
        # Never send loopback credentials to an environment proxy. A plain
        # HTTP transport also avoids loading system TLS roots per local call.
        opener = OpenerDirector()
        opener.add_handler(HTTPHandler())
        opener.add_handler(HTTPDefaultErrorHandler())
        opener.add_handler(HTTPErrorProcessor())
    else:
        opener = build_opener(_RejectRedirectHandler())
    return opener.open(request, timeout=timeout)


class MarketWorldClient:
    """Typed convenience wrapper over the versioned participant HTTP API.

    The client deliberately does not retry writes. If a request times out after
    the server may have committed it, retry the same payload with the same
    idempotency key to retrieve the original receipt.
    """

    def __init__(
        self,
        base_url: str,
        run_id: str,
        token: str,
        *,
        timeout: float = 10.0,
    ) -> None:
        parsed = urlsplit(base_url)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("base_url must be an HTTP(S) origin and optional path prefix")
        try:
            hostname = parsed.hostname
            port = parsed.port
        except ValueError as exc:
            raise ValueError("base_url has an invalid host or port") from exc
        if port is not None and not 1 <= port <= 65535:
            raise ValueError("base_url has an invalid port")
        if parsed.scheme == "http" and hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("HTTPS is required unless the API is on loopback")
        if not run_id or any(ord(character) < 0x21 for character in run_id):
            raise ValueError("run_id must be non-empty and contain no control or space characters")
        if (
            not 1 <= len(token) <= 4096
            or not token.isascii()
            or any(ord(character) < 0x21 or ord(character) > 0x7E for character in token)
        ):
            raise ValueError("token must be 1 to 4096 printable ASCII characters without spaces")
        if not math.isfinite(timeout) or not 0 < timeout <= 3600:
            raise ValueError("timeout must be finite and between 0 and 3600 seconds")

        self._base_url = base_url.rstrip("/")
        self._run_id = run_id
        self._token = token
        self._timeout = timeout

    def protocol(self) -> JsonObject:
        """Return the service's published participant protocol descriptor."""

        return self._request("GET", "protocol", authenticated=False)

    def observation(self) -> JsonObject:
        """Return the authenticated participant's current public observation."""

        return self._request("GET", "observation")

    def fills(
        self,
        *,
        sequence: int = 1,
        trade_index: int = 0,
        limit: int = 128,
    ) -> JsonObject:
        """Read the participant's private fill feed from an inclusive cursor."""

        if isinstance(sequence, bool) or sequence < 1:
            raise ValueError("sequence must be a positive integer")
        if isinstance(trade_index, bool) or trade_index < 0:
            raise ValueError("trade_index must be a non-negative integer")
        if isinstance(limit, bool) or not 1 <= limit <= 256:
            raise ValueError("limit must be between 1 and 256")
        return self._request(
            "GET",
            "fills",
            query={
                "sequence": str(sequence),
                "trade_index": str(trade_index),
                "limit": str(limit),
            },
        )

    def submit_order(
        self,
        *,
        order_id: str,
        instrument_id: str,
        side: Side | Literal["buy", "sell"],
        price_ticks: int,
        quantity: int,
        idempotency_key: str,
        expected_revision: int | None = None,
    ) -> JsonObject:
        """Submit an order and return its durable action receipt."""

        body: JsonObject = {
            "order_id": order_id,
            "instrument_id": instrument_id,
            "side": side.value if isinstance(side, Side) else side,
            "price_ticks": price_ticks,
            "quantity": quantity,
        }
        if expected_revision is not None:
            body["expected_revision"] = expected_revision
        return self._request(
            "POST", "orders", body=body, idempotency_key=idempotency_key,
        )

    def own_order(self, order_id: str) -> JsonObject:
        """Read the authenticated participant's live order."""

        return self._request("GET", f"orders/{quote(order_id, safe='')}")

    def cancel_order(
        self,
        order_id: str,
        *,
        idempotency_key: str,
        expected_revision: int | None = None,
    ) -> JsonObject:
        """Cancel one of the authenticated participant's orders."""

        body: JsonObject = {}
        if expected_revision is not None:
            body["expected_revision"] = expected_revision
        return self._request(
            "POST",
            f"orders/{quote(order_id, safe='')}/cancel",
            body=body,
            idempotency_key=idempotency_key,
        )

    def receipt(self, action_id: str) -> JsonObject:
        """Look up a previous action receipt owned by this participant."""

        return self._request("GET", f"receipts/{quote(action_id, safe='')}")

    def _request(
        self,
        method: Literal["GET", "POST"],
        operation: str,
        *,
        query: Mapping[str, str] | None = None,
        body: Mapping[str, object] | None = None,
        idempotency_key: str | None = None,
        authenticated: bool = True,
    ) -> JsonObject:
        if method == "GET" and body is not None:
            raise ValueError("GET requests cannot carry a body")
        if idempotency_key is not None and (
            not 1 <= len(idempotency_key) <= 128
            or any(character.isspace() for character in idempotency_key)
        ):
            raise ValueError("idempotency_key must be 1 to 128 non-whitespace characters")

        if operation == "protocol":
            path = "api/v1/protocol"
        else:
            path = f"api/v1/runs/{quote(self._run_id, safe='')}/{operation}"
        url = f"{self._base_url}/{path}"
        if query:
            url += "?" + urlencode(query)
        headers = {"Accept": "application/json"}
        if authenticated:
            headers["Authorization"] = f"Bearer {self._token}"
        data: bytes | None = None
        if body is not None:
            try:
                data = json.dumps(
                    dict(body), ensure_ascii=False, separators=(",", ":"), allow_nan=False,
                ).encode("utf-8")
            except (TypeError, ValueError) as exc:
                raise ValueError("request body must contain finite JSON values") from exc
            headers["Content-Type"] = "application/json"
        if idempotency_key is not None:
            headers["Idempotency-Key"] = idempotency_key
        request = Request(url, data=data, headers=headers, method=method)

        try:
            with _open_without_redirect(request, timeout=self._timeout) as response:
                status = response.status
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except HTTPError as exc:
            try:
                raw = exc.read(MAX_RESPONSE_BYTES + 1)
            finally:
                exc.close()
            if len(raw) > MAX_RESPONSE_BYTES:
                raise MarketWorldProtocolError(
                    "MarketWorld response exceeds the 16 MiB limit",
                ) from None
            raise MarketWorldHTTPError(
                exc.code, self._decode_error_payload(raw),
            ) from None
        except OSError:
            raise MarketWorldTransportError("MarketWorld API request failed") from None

        if len(raw) > MAX_RESPONSE_BYTES:
            raise MarketWorldProtocolError("MarketWorld response exceeds the 16 MiB limit")
        payload = self._decode_json(raw)
        if status < 200 or status >= 300:
            raise MarketWorldHTTPError(status, payload)
        if not isinstance(payload, dict):
            raise MarketWorldProtocolError("MarketWorld response must be a JSON object")
        return payload

    @staticmethod
    def _decode_json(raw: bytes) -> object:
        try:
            return cast(object, json.loads(raw))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MarketWorldProtocolError("MarketWorld response is not valid JSON") from exc

    @staticmethod
    def _decode_error_payload(raw: bytes) -> object | None:
        if len(raw) > MAX_RESPONSE_BYTES:
            return None
        try:
            return cast(object, json.loads(raw))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None

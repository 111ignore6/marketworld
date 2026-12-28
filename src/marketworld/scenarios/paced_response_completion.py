"""Server-facing successful final ASGI body dispatch, not network receipt."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_KEY = "_marketworld_paced_response_completion"


def after_successful_response(request: Request, callback: Callable[[], None]) -> None:
    """Register one trusted route callback, confined to the current request scope."""
    state: dict[str, Any] = request.scope.setdefault("state", {})
    if _KEY in state:
        raise RuntimeError("duplicate response completion callback")
    state[_KEY] = callback


class ConfirmFinalResponse:
    """Install outermost among application middleware, only for optional transport.

    An inner Starlette BackgroundTask can complete before the outer stream has
    sent any response body. This hook waits for the actual server-facing send
    coroutine to return successfully for the final body message. A disconnect,
    exception, non-200 response or stale callback cannot establish coverage.
    Successful dispatch is still not proof of delivery to a remote client.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        state: dict[str, Any] = scope.setdefault("state", {})
        state.pop(_KEY, None)
        status: int | None = None
        disconnected = False
        finished = False

        async def checked_receive() -> Message:
            nonlocal disconnected
            message = await receive()
            if message["type"] == "http.disconnect":
                disconnected = True
                state.pop(_KEY, None)
            return message

        async def checked_send(message: Message) -> None:
            nonlocal status, finished
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)
            if (
                message["type"] == "http.response.body"
                and not message.get("more_body", False)
                and not finished
            ):
                finished = True
                callback = state.pop(_KEY, None)
                if status == 200 and not disconnected and callback is not None:
                    callback()

        try:
            await self.app(scope, checked_receive, checked_send)
        finally:
            state.pop(_KEY, None)

"""Scoped loopback public information server for an active economic trial."""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from hashlib import sha256
from secrets import token_urlsafe
from typing import Any

import uvicorn

from marketworld.market.market import MarketSnapshot
from marketworld.scenarios.economic_world import PublicWindow
from marketworld.scenarios.financial_statements import (
    STATEMENT_VERSION,
    ReleasedStatement,
    statement_release_bytes,
)
from marketworld.scenarios.information_api import create_information_app
from marketworld.scenarios.public_catalog import (
    PublicCompany,
    PublicInformationCatalog,
    TradedBar,
)


class InformationHost:
    """A read-only server, bound to 127.0.0.1, never exposes the trading gateway."""

    def __init__(
        self, profiles: Sequence[PublicCompany], history: Sequence[PublicWindow],
        traded_bars: Sequence[Mapping[str, Any]] | None = None,
        *, continuous_history: bool = False, windows_per_day: int = 6,
        statement_provider: (
            Callable[[PublicWindow], Sequence[ReleasedStatement]] | None
        ) = None,
        statement_version: str = STATEMENT_VERSION,
    ) -> None:
        self.catalog = PublicInformationCatalog(
            profiles, continuous_history=continuous_history, statement_version=statement_version,
            windows_per_day=windows_per_day,
        )
        self._statement_version = statement_version
        self.token = token_urlsafe(32)
        bars: dict[int, list[TradedBar]] = {}
        for row in traded_bars or ():
            bar = TradedBar(**row)
            bars.setdefault(bar.day, []).append(bar)
        self._published = 0
        self._head = 0
        self._statement_provider = statement_provider
        self._statement_count = 0
        self._statement_digest = sha256()
        self._last_statement_sha256: str | None = None
        for public in history:
            statements = () if statement_provider is None else statement_provider(public)
            self._head = self.catalog.release(
                public, traded_bars=bars.pop(public.day, ()), statements=statements,
            )
            self._statement_count += len(statements)
            if statement_provider is not None:
                payload = statement_release_bytes(public, statements)
                self._statement_digest.update(payload)
                self._last_statement_sha256 = sha256(payload).hexdigest()
            self._published += 1
        if bars:
            raise ValueError("unreleased predecessor bars")
        self._server = uvicorn.Server(uvicorn.Config(
            create_information_app(
                self.catalog, participant_observation_token=self.token,
            ),
            host="127.0.0.1", port=0, lifespan="off", log_level="warning", access_log=False,
        ))
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self.url: str | None = None

    def __enter__(self) -> InformationHost:
        if self._thread is not None:
            raise RuntimeError("information service already entered")
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket = listener
        try:
            listener.bind(("127.0.0.1", 0))
            listener.listen(16)
            port = listener.getsockname()[1]
            self.url = f"http://127.0.0.1:{port}/api/v1/economic-information"
            self._thread = threading.Thread(
                target=self._server.run, kwargs={"sockets": [listener]},
                daemon=True, name="mw-public-information",
            )
            self._thread.start()
            deadline = time.monotonic() + 5.0
            while not self._server.started:
                if not self._thread.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError("loopback information service failed to start")
                time.sleep(0.01)
            return self
        except BaseException:
            self.close()
            raise

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._server.should_exit = True
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=5.0)
            if self._thread.is_alive():
                self._server.force_exit = True
                self._thread.join(timeout=1.0)
        if self._socket is not None:
            self._socket.close()
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("loopback information service failed to stop")
        self.url = None

    def release(
        self, public: PublicWindow, *, market_quotes: Sequence[MarketSnapshot] = (),
        market_tick: int | None = None,
    ) -> dict[str, Any]:
        if self.url is None or not self._server.started:
            raise RuntimeError("information service is not active")
        provider = self._statement_provider
        statements = () if provider is None else provider(public)
        self._head = self.catalog.release(
            public, statements=statements, market_quotes=market_quotes, market_tick=market_tick,
        )
        self._statement_count += len(statements)
        self._published += 1
        metadata: dict[str, Any] = {
            "url": self.url, "observation_token": self.token,
            "through": self._head,
        }
        if provider is not None:
            metadata["financial_statement_version"] = self._statement_version
            payload = statement_release_bytes(public, statements)
            self._statement_digest.update(payload)
            self._last_statement_sha256 = sha256(payload).hexdigest()
            metadata["financial_statement_release_sha256"] = self._last_statement_sha256
        return metadata

    def public_summary(self) -> dict[str, int | str]:
        # Never retain the token or port in a report.
        result: dict[str, int | str] = {
            "published_windows": self._published, "published_records": self._head,
        }
        if self._statement_provider is not None:
            if self._statement_version != STATEMENT_VERSION:
                result["financial_statement_version"] = self._statement_version
            result["published_financial_statements"] = self._statement_count
            result["financial_statement_release_sha256"] = self._statement_digest.hexdigest()
        return result

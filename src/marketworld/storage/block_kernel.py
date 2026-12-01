"""Explicit optional native kernel. Never silently fall back after a native error."""

from __future__ import annotations

import importlib
import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from types import ModuleType

_DEFAULT_BACKEND = os.getenv("MARKETWORLD_BLOCK_KERNEL", "python")
_BACKEND: ContextVar[str | None] = ContextVar("block_backend", default=None)


@lru_cache(maxsize=1)
def _load_rust() -> ModuleType:
    module = importlib.import_module("marketworld_block_kernel")
    if module.WIRE_VERSION != 1:
        raise RuntimeError("unsupported native block kernel ABI")
    return module


def native_kernel() -> ModuleType | None:
    backend = _BACKEND.get() or _DEFAULT_BACKEND
    if backend == "python":
        return None
    if backend == "rust":
        return _load_rust()
    raise ValueError("MARKETWORLD_BLOCK_KERNEL must be python or rust")


@contextmanager
def use_kernel(backend: str) -> Iterator[None]:
    if backend not in {"python", "rust"}:
        raise ValueError("unknown block kernel")
    token = _BACKEND.set(backend)
    try:
        native_kernel()
        yield
    finally:
        _BACKEND.reset(token)

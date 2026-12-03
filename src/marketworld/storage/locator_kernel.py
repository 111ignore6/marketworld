"""Explicit opt-in native locator kernel; Python remains dependency-free default."""

from __future__ import annotations

import importlib
import os
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
from types import ModuleType

_BACKEND: ContextVar[str | None] = ContextVar("locator_backend", default=None)


@lru_cache(maxsize=1)
def _load() -> ModuleType:
    module = importlib.import_module("marketworld_block_kernel")
    if getattr(module, "LOCATOR_API", None) != 2:
        raise RuntimeError("native locator ABI requires LOCATOR_API=2")
    return module


def native_locator_kernel() -> ModuleType | None:
    backend = _BACKEND.get() or os.getenv("MARKETWORLD_LOCATOR_KERNEL", "python")
    if backend == "python":
        return None
    if backend == "rust":
        return _load()
    raise ValueError("MARKETWORLD_LOCATOR_KERNEL must be python or rust")


@contextmanager
def use_locator_kernel(backend: str) -> Iterator[None]:
    if backend not in {"python", "rust"}:
        raise ValueError("unknown locator kernel")
    token = _BACKEND.set(backend)
    try:
        native_locator_kernel()
        yield
    finally:
        _BACKEND.reset(token)

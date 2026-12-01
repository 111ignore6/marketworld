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
    if backend in {"rust", "rust-bit"}:
        return _load_rust()
    raise ValueError("MARKETWORLD_BLOCK_KERNEL must be python, rust-bit or rust")


def native_column_kernel() -> ModuleType | None:
    if (_BACKEND.get() or _DEFAULT_BACKEND) != "rust":
        return None
    module = _load_rust()
    if getattr(module, "BLOCK_API", None) != 2:
        raise RuntimeError("native whole-block ABI requires kernel 0.2")
    return module


@contextmanager
def use_kernel(backend: str) -> Iterator[None]:
    if backend not in {"python", "rust-bit", "rust"}:
        raise ValueError("unknown block kernel")
    token = _BACKEND.set(backend)
    try:
        native_kernel()
        native_column_kernel()
        yield
    finally:
        _BACKEND.reset(token)

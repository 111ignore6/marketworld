"""Shared shape checks for opaque URL-safe authentication tokens."""

from __future__ import annotations

import re

BASE64URL_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43,128}$")


def is_base64url_token(value: object) -> bool:
    """Return whether a value has the supported opaque-token shape.

    This validates syntax and length only; callers must issue tokens using a
    cryptographically secure random generator.
    """
    return isinstance(value, str) and BASE64URL_TOKEN_PATTERN.fullmatch(value) is not None

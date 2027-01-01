"""Recursive secret redaction for structured log fields and Pydantic secrets."""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from pydantic import SecretBytes, SecretStr

MASK = "********"

DEFAULT_REDACTED_KEYS: frozenset[str] = frozenset({
    "password",
    "passwd",
    "token",
    "secret",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "private_key",
})


def _is_sensitive_key(key: Any, sensitive: frozenset[str]) -> bool:
    if not isinstance(key, str):
        return False
    lower = key.strip().lower()
    if lower in sensitive:
        return True
    return any(term in lower for term in sensitive)


def _redact_value(value: Any, sensitive: frozenset[str], seen: set[int]) -> Any:
    if isinstance(value, (SecretStr, SecretBytes)):
        return MASK

    if isinstance(value, dict):
        obj_id = id(value)
        if obj_id in seen:
            return "{...}"
        seen.add(obj_id)
        try:
            return {
                k: MASK if _is_sensitive_key(k, sensitive) else _redact_value(v, sensitive, seen)
                for k, v in value.items()
            }
        finally:
            seen.discard(obj_id)

    if isinstance(value, list):
        obj_id = id(value)
        if obj_id in seen:
            return "[...]"
        seen.add(obj_id)
        try:
            return [_redact_value(item, sensitive, seen) for item in value]
        finally:
            seen.discard(obj_id)

    if isinstance(value, tuple):
        return tuple(_redact_value(item, sensitive, seen) for item in value)

    return value


def redact_fields(
    fields: dict[str, Any],
    *,
    extra_keys: Iterable[str] = (),
) -> dict[str, Any]:
    """Return a copy of `fields` with sensitive keys and Pydantic secrets masked."""
    if not fields:
        return {}
    sensitive = DEFAULT_REDACTED_KEYS | frozenset(
        k.strip().lower() for k in extra_keys if isinstance(k, str) and k.strip()
    )
    seen: set[int] = set()
    return {
        k: MASK if _is_sensitive_key(k, sensitive) else _redact_value(v, sensitive, seen)
        for k, v in fields.items()
    }

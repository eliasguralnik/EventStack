"""Async-safe request ID and structured field context backed by contextvars."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token
from typing import Any
from uuid import uuid4

_REQUEST_ID: ContextVar[str | None] = ContextVar("eventstack_request_id", default=None)
_LOG_CONTEXT: ContextVar[dict[str, Any] | None] = ContextVar("eventstack_log_context", default=None)


class _RequestHandle(str):
    """String request ID that can also be used as a context manager to restore previous state."""

    _token: Token[str | None]

    def __new__(cls, value: str, token: Token[str | None]) -> _RequestHandle:
        obj = super().__new__(cls, value)
        obj._token = token
        return obj

    def __enter__(self) -> str:
        return str(self)

    def __exit__(self, exc_type, exc, tb) -> None:
        _REQUEST_ID.reset(self._token)


def get_request() -> str | None:
    """Return the active request ID for the current async task, or None."""
    return _REQUEST_ID.get()


def set_request(request_id: str | None = None) -> _RequestHandle:
    """Set the active request ID (auto-generated if omitted). Works directly or with `with`."""
    if request_id is None:
        value = uuid4().hex[:8]
    else:
        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("Request ID must be a non-empty string")
        value = request_id.strip()
    token = _REQUEST_ID.set(value)
    return _RequestHandle(value, token)


def clear_request() -> None:
    """Clear the active request ID for the current async task."""
    _REQUEST_ID.set(None)


def get_context() -> dict[str, Any]:
    """Return a copy of the active structured log context fields."""
    current = _LOG_CONTEXT.get()
    return dict(current) if current else {}


@contextmanager
def bind_context(**fields: Any) -> Iterator[None]:
    """Attach temporary structured fields to all logs within the `with` block."""
    previous = _LOG_CONTEXT.get()
    merged = {**(previous or {}), **fields}
    token = _LOG_CONTEXT.set(merged)
    try:
        yield
    finally:
        _LOG_CONTEXT.reset(token)

"""Protocol-agnostic rate limiting (@Throttle) for EventStack endpoints."""
from __future__ import annotations

import inspect
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from pydantic import Field

from .environment import EnvironmentSettings
from .exceptions import TooManyRequestsException

if TYPE_CHECKING:
    from .guards import RequestContext


@dataclass(frozen=True)
class ThrottleRule:
    limit: int
    window: float
    key: Callable[[RequestContext], str] | None = None
    message: str = "Too many requests"


class ThrottleConfig(EnvironmentSettings):
    """Global rate-limiting defaults for EventStackConfig(throttle=...)."""

    limit: int = Field(default=60, ge=1)
    window: float = Field(default=60.0, gt=0)
    message: str = "Too many requests"

    def to_rule(self) -> ThrottleRule:
        return ThrottleRule(limit=self.limit, window=float(self.window), message=self.message)


class ThrottleRegistry:
    """Holds optional global throttle rule for Dispatcher and schema introspection."""

    def __init__(self, default_rule: ThrottleRule | None = None) -> None:
        self.default_rule = default_rule


class ThrottleStore:
    """Base interface for rate-limit storage backends (swap via DI for Redis, etc.)."""

    async def hit(self, key: str, limit: int, window: float) -> tuple[bool, int, float]:
        """Record a hit for ``key``.

        Returns ``(allowed, remaining, retry_after_s)``.
        """
        raise NotImplementedError("ThrottleStore subclasses must implement hit(key, limit, window)")


class MemoryThrottleStore(ThrottleStore):
    """In-memory sliding-window rate-limit store with automatic stale-key cleanup."""

    def __init__(self, *, clock: Callable[[], float] | None = None) -> None:
        self._clock = clock or time.monotonic
        self._buckets: dict[str, deque[float]] = {}

    async def hit(self, key: str, limit: int, window: float) -> tuple[bool, int, float]:
        now = self._clock()
        cutoff = now - window
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = deque()
            self._buckets[key] = bucket

        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= limit:
            retry_after = max(0.0, bucket[0] + window - now)
            return False, 0, retry_after

        bucket.append(now)
        remaining = max(0, limit - len(bucket))
        return True, remaining, 0.0

    def clear(self) -> None:
        self._buckets.clear()


def _default_throttle_key(ctx: RequestContext) -> str:
    user = ctx.user
    if user is not None:
        uid = None
        if isinstance(user, Mapping):
            uid = user.get("id") or user.get("sub")
        else:
            uid = getattr(user, "id", None) or getattr(user, "sub", None)
        if uid is not None:
            return f"user:{uid}:{ctx.action}"

    forwarded = ctx.headers.get("x-forwarded-for")
    if forwarded:
        ip = forwarded.split(",")[0].strip()
        if ip:
            return f"ip:{ip}:{ctx.action}"

    remote = ctx.state.get("remote")
    if remote:
        return f"ip:{remote}:{ctx.action}"

    return f"anon:{ctx.action}"


def Throttle(
    limit: int | bool,
    window: float = 60.0,
    *,
    key: Callable[[RequestContext], str] | None = None,
    message: str = "Too many requests",
):
    """Rate-limit a ``@Controller`` or ``@Endpoint`` to ``limit`` calls per ``window`` seconds.

    Overrides any global ``EventStackConfig(throttle=...)`` setting.
    Pass ``@Throttle(False)`` to disable global or controller throttling on a specific endpoint.
    """
    if limit is False:
        def disable_decorator(target: Any) -> Any:
            target.__throttle__ = False
            return target

        return disable_decorator

    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
        raise ValueError("Throttle limit must be an integer >= 1 (or False to disable)")
    if isinstance(window, bool) or not isinstance(window, (int, float)) or window <= 0:
        raise ValueError("Throttle window must be a positive number of seconds")
    if key is not None and not callable(key):
        raise TypeError("Throttle key must be callable")

    rule = ThrottleRule(limit=limit, window=float(window), key=key, message=message)

    def decorator(target: Any) -> Any:
        target.__throttle__ = rule
        return target

    return decorator


async def enforce_throttle(
    rule: ThrottleRule,
    ctx: RequestContext,
    store: ThrottleStore,
) -> None:
    """Enforce ``rule`` against ``store`` and raise ``TooManyRequestsException`` (429) if exceeded."""
    bucket_key = rule.key(ctx) if rule.key is not None else _default_throttle_key(ctx)
    res = store.hit(bucket_key, rule.limit, rule.window)
    if inspect.isawaitable(res):
        allowed, remaining, retry_after = await res
    else:
        allowed, remaining, retry_after = res
    ctx.state["throttle_limit"] = rule.limit
    ctx.state["throttle_remaining"] = remaining
    if not allowed:
        ctx.state["throttle_retry_after"] = retry_after
        raise TooManyRequestsException(
            rule.message,
            details={
                "limit": rule.limit,
                "window_s": rule.window,
                "retry_after_s": round(retry_after, 2),
            },
        )


__all__ = [
    "MemoryThrottleStore",
    "Throttle",
    "ThrottleConfig",
    "ThrottleRegistry",
    "ThrottleRule",
    "ThrottleStore",
    "enforce_throttle",
]

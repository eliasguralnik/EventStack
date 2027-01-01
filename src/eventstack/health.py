"""Health (liveness) and readiness checks for EventStack applications."""
from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .lifecycle.manager import LifecycleManager


def HealthCheck(
    name: str | Callable[..., Any] | None = None,
    *,
    timeout: float = 5.0,
):
    """Mark a service/controller method as a readiness health check.

    Supports ``@HealthCheck("database", timeout=3.0)``, ``@HealthCheck()``,
    and bare ``@HealthCheck``.
    """
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        raise ValueError("HealthCheck timeout must be a positive number")

    def decorate(method: Callable[..., Any], check_name: str | None) -> Callable[..., Any]:
        if check_name is not None and (not isinstance(check_name, str) or not check_name.strip()):
            raise ValueError("HealthCheck name must be a non-empty string")
        resolved_name = check_name.strip() if isinstance(check_name, str) else method.__name__
        method.__health_check__ = (resolved_name, float(timeout))  # type: ignore[attr-defined]
        return method

    if callable(name):
        return decorate(name, None)

    if name is not None and (not isinstance(name, str) or not name.strip()):
        raise ValueError("HealthCheck name must be a non-empty string")

    return lambda method: decorate(method, name)


@dataclass(frozen=True)
class _RegisteredCheck:
    name: str
    fn: Callable[[], Any]
    timeout: float


class HealthRegistry:
    """Tracks application uptime and executes registered readiness checks."""

    def __init__(self, lifecycle: LifecycleManager | None = None) -> None:
        self._lifecycle = lifecycle
        self._started_at = time.monotonic()
        self._checks: dict[str, _RegisteredCheck] = {}

    def register(self, instance: object) -> None:
        for _, method in inspect.getmembers(instance, inspect.ismethod):
            meta = getattr(method, "__health_check__", None)
            if meta is None:
                continue
            name, timeout = meta
            self.add(name, method, timeout=timeout)

    def add(self, name: str, fn: Callable[[], Any], *, timeout: float = 5.0) -> None:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Health check name must be a non-empty string")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("Health check timeout must be a positive number")
        if inspect.signature(fn).parameters:
            raise TypeError(f"{getattr(fn, '__qualname__', name)} must not have parameters")
        key = name.strip()
        if key in self._checks:
            raise ValueError(f"Duplicate health check: {key}")
        self._checks[key] = _RegisteredCheck(name=key, fn=fn, timeout=float(timeout))

    def liveness(self) -> dict[str, Any]:
        return {
            "status": "ok",
            "uptime_s": round(time.monotonic() - self._started_at, 1),
        }

    async def _run_one(self, check: _RegisteredCheck) -> tuple[str, dict[str, Any]]:
        start = time.perf_counter()
        try:
            async def _invoke() -> Any:
                result = check.fn()
                if inspect.isawaitable(result):
                    return await result
                return result

            result = await asyncio.wait_for(_invoke(), timeout=check.timeout)
            latency_ms = round((time.perf_counter() - start) * 1000, 1)
            if result is False:
                return check.name, {
                    "status": "down",
                    "error": "Check returned False",
                    "latency_ms": latency_ms,
                }
            return check.name, {
                "status": "up",
                "latency_ms": latency_ms,
            }
        except TimeoutError:
            latency_ms = round((time.perf_counter() - start) * 1000, 1)
            return check.name, {
                "status": "down",
                "error": f"Health check timed out after {check.timeout}s",
                "latency_ms": latency_ms,
            }
        except Exception as exc:
            latency_ms = round((time.perf_counter() - start) * 1000, 1)
            return check.name, {
                "status": "down",
                "error": str(exc) or type(exc).__name__,
                "latency_ms": latency_ms,
            }

    async def readiness(self) -> tuple[bool, dict[str, Any]]:
        if self._lifecycle is not None and not self._lifecycle.is_ready:
            return False, {
                "status": "error",
                "reason": "Application is not ready",
                "checks": {},
            }

        if not self._checks:
            return True, {
                "status": "ok",
                "checks": {},
            }

        results = await asyncio.gather(
            *(self._run_one(check) for check in self._checks.values())
        )
        checks = dict(results)
        ok = all(item["status"] == "up" for item in checks.values())
        return ok, {
            "status": "ok" if ok else "error",
            "checks": checks,
        }


__all__ = [
    "HealthCheck",
    "HealthRegistry",
]

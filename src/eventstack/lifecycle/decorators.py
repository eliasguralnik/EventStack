import math
from collections.abc import Callable
from datetime import tzinfo
from typing import TypeVar

from .cron import CronSchedule, resolve_timezone

F = TypeVar("F", bound=Callable)


def OnStartup():
    def decorator(func: F) -> F:
        setattr(func, "__on_startup__", True)
        return func

    return decorator


def OnShutdown():
    def decorator(func: F) -> F:
        setattr(func, "__on_shutdown__", True)
        return func

    return decorator


def Interval(seconds: float, *, immediate: bool = False):
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("Interval must be finite and greater than 0")

    def decorator(func: F) -> F:
        setattr(func, "__interval__", seconds)
        setattr(func, "__interval_immediate__", immediate)
        return func

    return decorator


def Cron(expression: str, *, tz: str | tzinfo | None = None):
    """Schedule an async method on a 5-field cron expression (e.g. ``@Cron("0 3 * * *")``)."""
    schedule = CronSchedule.parse(expression)
    resolved_tz = resolve_timezone(tz)

    def decorator(func: F) -> F:
        setattr(func, "__cron__", (schedule, resolved_tz))
        return func

    return decorator

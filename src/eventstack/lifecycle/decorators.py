import math

from collections.abc import Callable
from typing import TypeVar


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
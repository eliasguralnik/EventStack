"""Custom provider definitions (use_class, use_value, use_factory) and DI scopes."""
from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Any, TypeVar

T = TypeVar("T")

_UNSET = object()


class Scope(str, Enum):
    SINGLETON = "singleton"
    REQUEST = "request"
    TRANSIENT = "transient"


@dataclass(frozen=True)
class Provider:
    token: type
    use_class: type | None = None
    use_value: Any = _UNSET
    use_factory: Callable[..., Any] | None = None
    scope: Scope = Scope.SINGLETON


def provide(
    token: type[T],
    *,
    use_class: type[T] | None = None,
    use_value: Any = _UNSET,
    use_factory: Callable[..., T] | None = None,
    scope: Scope = Scope.SINGLETON,
) -> Provider:
    """Bind a DI token to an implementation class, a prebuilt value, or a factory function."""
    if not isinstance(token, type):
        raise TypeError("Provider token must be a type")

    if not isinstance(scope, Scope):
        raise TypeError("scope must be a Scope value")

    specified = (
        (use_class is not None)
        + (use_value is not _UNSET)
        + (use_factory is not None)
    )
    if specified != 1:
        raise ValueError("Specify exactly one of use_class, use_value, or use_factory")

    if use_value is not _UNSET and scope is not Scope.SINGLETON:
        raise ValueError("use_value providers must use Scope.SINGLETON")

    if use_class is not None and not isinstance(use_class, type):
        raise TypeError("use_class must be a class")

    if use_factory is not None:
        if not callable(use_factory):
            raise TypeError("use_factory must be callable")
        if inspect.iscoroutinefunction(use_factory):
            raise TypeError("Async factories are not supported")

    return Provider(
        token=token,
        use_class=use_class,
        use_value=use_value,
        use_factory=use_factory,
        scope=scope,
    )

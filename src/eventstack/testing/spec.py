"""Declarative test decorators (@describe and @should) for EventStack."""
from collections.abc import Callable
from itertools import count
from typing import TypeVar

F = TypeVar("F", bound=Callable)
C = TypeVar("C", bound=type)

_ORDER = count()


def describe(name: str):
    """Group related @should tests in a specification class."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError("describe requires a non-empty name")

    def decorator(cls: C) -> C:
        if not isinstance(cls, type):
            raise TypeError("@describe can only be applied to classes")
        cls.__eventstack_describe__ = name.strip()
        cls.__eventstack_order__ = next(_ORDER)
        return cls

    return decorator


def should(description: str):
    """Mark a sync or async function/method as an EventStack test case."""
    if not isinstance(description, str) or not description.strip():
        raise ValueError("should requires a non-empty description")

    def decorator(func: F) -> F:
        if not callable(func):
            raise TypeError("@should can only be applied to functions or methods")
        func.__eventstack_should__ = description.strip()
        func.__eventstack_order__ = next(_ORDER)
        return func

    return decorator

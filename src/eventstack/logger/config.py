"""Logging configuration model and level/color registry."""
from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Literal

from pydantic import Field, field_validator

from ..environment import EnvironmentSettings

_BUILTIN_LEVELS: dict[str, int] = {
    "DEBUG": logging.DEBUG,
    "INFO": logging.INFO,
    "SUCCESS": 25,
    "WARNING": logging.WARNING,
    "ERROR": logging.ERROR,
    "CRITICAL": logging.CRITICAL,
}

DEFAULT_COLORS: dict[str, str] = {
    "DEBUG": "magenta",
    "INFO": "blue",
    "SUCCESS": "green",
    "WARNING": "yellow",
    "ERROR": "red",
    "CRITICAL": "dark_red",
}

VALID_COLORS: frozenset[str] = frozenset({
    "gray",
    "blue",
    "cyan",
    "green",
    "yellow",
    "magenta",
    "red",
    "dark_red",
    "white",
})

_CUSTOM_LEVELS: dict[str, int] = {}
_LEVEL_COLORS: dict[str, str] = dict(DEFAULT_COLORS)


def resolve_level_number(value: int | str) -> int:
    if isinstance(value, bool):
        raise TypeError("Log level cannot be a bool")
    if isinstance(value, int):
        if value <= 0:
            raise ValueError("Log level number must be greater than 0")
        return value
    if not isinstance(value, str) or not value.strip():
        raise TypeError("Log level must be a level name or positive integer")

    upper = value.strip().upper()
    if upper in _BUILTIN_LEVELS:
        return _BUILTIN_LEVELS[upper]
    if upper in _CUSTOM_LEVELS:
        return _CUSTOM_LEVELS[upper]
    numeric = logging.getLevelName(upper)
    if isinstance(numeric, int):
        return numeric
    allowed = ", ".join([*_BUILTIN_LEVELS, *_CUSTOM_LEVELS])
    raise ValueError(f"Unknown log level {value!r}. Expected one of: {allowed}")


def validate_color(color: str) -> str:
    if not isinstance(color, str) or color.strip().lower() not in VALID_COLORS:
        allowed = ", ".join(sorted(VALID_COLORS))
        raise ValueError(f"Unknown color {color!r}. Expected one of: {allowed}")
    return color.strip().lower()


def compute_relative_level(base: int, *, direction: str) -> int:
    known = sorted({*_BUILTIN_LEVELS.values(), *_CUSTOM_LEVELS.values()})
    if direction == "above":
        higher = [n for n in known if n > base]
        if not higher:
            return base + 5
        gap = higher[0] - base
        return base + max(1, gap // 2)
    # direction == "below"
    if base <= 1:
        raise ValueError("Cannot create a log level below 1")
    lower = [n for n in known if n < base]
    if not lower:
        return max(1, base // 2)
    gap = base - lower[-1]
    return max(1, base - max(1, gap // 2))


def register_custom_level(label: str, numeric: int, color: str) -> None:
    _CUSTOM_LEVELS[label] = numeric
    _LEVEL_COLORS[label] = validate_color(color)


def set_level_color(level_name: str, color: str) -> None:
    upper = level_name.strip().upper()
    if upper not in _BUILTIN_LEVELS and upper not in _CUSTOM_LEVELS:
        raise ValueError(f"Unknown log level {level_name!r}")
    _LEVEL_COLORS[upper] = validate_color(color)


def get_level_color(level_name: str) -> str:
    return _LEVEL_COLORS.get(level_name.upper(), "white")


def clear_custom_levels() -> None:
    _CUSTOM_LEVELS.clear()
    _LEVEL_COLORS.clear()
    _LEVEL_COLORS.update(DEFAULT_COLORS)


class Logging(EnvironmentSettings):
    """Global logging settings for EventStackConfig."""

    level: str | None = None
    format: Literal["pretty", "json"] = "pretty"
    colors: bool | None = None
    hide: list[str] = Field(default_factory=list)
    levels: dict[str, str] = Field(default_factory=dict)
    redact: list[str] = Field(default_factory=list)
    on_error: Callable[[dict[str, Any]], Any] | None = Field(default=None, exclude=True, repr=False)

    @field_validator("colors", mode="before")
    @classmethod
    def coerce_colors(cls, value: Any) -> bool | None:
        if value is None or isinstance(value, bool):
            return value
        if isinstance(value, str):
            lower = value.strip().lower()
            if lower in ("true", "1"):
                return True
            if lower in ("false", "0"):
                return False
        return value

    @field_validator("format", mode="before")
    @classmethod
    def normalize_format(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("level")
    @classmethod
    def validate_level(cls, value: str | None) -> str | None:
        if value is None:
            return None
        resolve_level_number(value)
        return value.strip().upper()

    @field_validator("levels")
    @classmethod
    def validate_levels(cls, value: dict[str, str]) -> dict[str, str]:
        normalized: dict[str, str] = {}
        for name, level in value.items():
            resolve_level_number(level)
            normalized[name] = level.strip().upper()
        return normalized

"""Core EventStack Logger with zero-config output, stage filtering, custom levels, and DI."""
from __future__ import annotations

import keyword
import logging
import sys
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

from ..environment import stage as runtime_stage
from .config import (
    Logging,
    _BUILTIN_LEVELS,
    clear_custom_levels,
    compute_relative_level,
    get_level_color,
    register_custom_level,
    resolve_level_number,
    set_level_color,
    validate_color,
)
from .context import bind_context, clear_request, get_context, get_request, set_request
from .formatters import JsonFormatter, PrettyFormatter, should_use_colors, supports_unicode
from .redact import redact_fields

SUCCESS_LEVEL = 25
logging.addLevelName(SUCCESS_LEVEL, "SUCCESS")

_ROOT_LOGGER_NAME = "eventstack.app"
_DEFAULT_HANDLER_TAG = "_eventstack_default_handler"
_ACTIVE_CONFIG: Logging | None = None
_ADDED_ATTRS: set[str] = set()
_CONFIGURED_SUBLOGGERS: set[str] = set()

_RESERVED_METHODS: frozenset[str] = frozenset({
    "debug",
    "info",
    "success",
    "warning",
    "error",
    "critical",
    "exception",
    "configure",
    "reset_config",
    "add_level",
    "set_color",
    "get_color",
    "reset_levels",
    "get_request",
    "set_request",
    "clear_request",
    "context",
    "timer",
    "name",
})


def _default_level() -> int:
    active = runtime_stage.get()
    if runtime_stage.DEV in active:
        return logging.DEBUG
    if runtime_stage.TEST in active:
        return logging.WARNING
    return logging.INFO


def _build_formatter(config: Logging | None, stream: Any) -> logging.Formatter:
    if config is not None and config.format == "json":
        return JsonFormatter()
    color_setting = config.colors if config is not None else None
    return PrettyFormatter(
        use_colors=should_use_colors(color_setting, stream),
        unicode_box=supports_unicode(stream),
    )


def _ensure_default_handler() -> logging.Logger:
    root = logging.getLogger(_ROOT_LOGGER_NAME)
    if not any(getattr(h, _DEFAULT_HANDLER_TAG, False) for h in root.handlers) and not root.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(_build_formatter(_ACTIVE_CONFIG, sys.stdout))
        setattr(handler, _DEFAULT_HANDLER_TAG, True)
        root.addHandler(handler)
        root.propagate = False
    return root


def _infer_caller_name() -> str:
    try:
        frame = sys._getframe(2)
        module_name = frame.f_globals.get("__name__")
        if isinstance(module_name, str) and module_name:
            return module_name
    except ValueError:
        pass
    return "EventStack"


def _normalize_stage_filter(required: str | Iterable[str] | None) -> tuple[str, ...] | None:
    if required is None:
        return None
    names = (required,) if isinstance(required, str) else tuple(required)
    if not names:
        return None
    runtime_stage.has(*names)
    return names


def _stage_matches(required: str | Iterable[str] | None) -> bool:
    names = _normalize_stage_filter(required)
    if names is None:
        return True
    return runtime_stage.has(*names)


class Logger:
    """Zero-config structured logger supporting standalone use, custom levels, config, and DI."""

    DEBUG = logging.DEBUG
    INFO = logging.INFO
    SUCCESS = SUCCESS_LEVEL
    WARNING = logging.WARNING
    ERROR = logging.ERROR
    CRITICAL = logging.CRITICAL

    def __init__(
        self,
        name: str | None = None,
        *,
        stage: str | Iterable[str] | None = None,
    ) -> None:
        self.name = name if name is not None else _infer_caller_name()
        self._default_stage = _normalize_stage_filter(stage)
        root = _ensure_default_handler()
        if root.level == logging.NOTSET:
            root.setLevel(self._target_level())
        self._logger = logging.getLogger(f"{_ROOT_LOGGER_NAME}.{self.name}")

    @staticmethod
    def _target_level() -> int:
        if _ACTIVE_CONFIG is not None and _ACTIVE_CONFIG.level is not None:
            return resolve_level_number(_ACTIVE_CONFIG.level)
        return _default_level()

    @classmethod
    def configure(cls, config: Logging | None = None) -> None:
        """Apply global Logging settings across all EventStack loggers."""
        global _ACTIVE_CONFIG
        for logger_name in list(_CONFIGURED_SUBLOGGERS):
            logging.getLogger(logger_name).setLevel(logging.NOTSET)
        _CONFIGURED_SUBLOGGERS.clear()

        _ACTIVE_CONFIG = config
        root = _ensure_default_handler()
        root.setLevel(cls._target_level())

        for handler in root.handlers:
            if getattr(handler, _DEFAULT_HANDLER_TAG, False):
                stream = getattr(handler, "stream", sys.stdout)
                handler.setFormatter(_build_formatter(config, stream))

        if config is not None:
            for name, lvl in config.levels.items():
                numeric = resolve_level_number(lvl)
                app_sub = f"{_ROOT_LOGGER_NAME}.{name}"
                logging.getLogger(app_sub).setLevel(numeric)
                _CONFIGURED_SUBLOGGERS.add(app_sub)
                logging.getLogger(name).setLevel(numeric)
                _CONFIGURED_SUBLOGGERS.add(name)

    @classmethod
    def reset_config(cls) -> None:
        """Reset global logging settings back to automatic stage defaults."""
        cls.configure(None)

    @classmethod
    def add_level(
        cls,
        name: str,
        *,
        level: int | str | None = None,
        above: int | str | None = None,
        below: int | str | None = None,
        color: str = "white",
    ) -> int:
        """Register a custom log level and attach `logger.<name>(...)` to all Loggers."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Level name must be a non-empty string")
        clean = name.strip().lower()
        if not clean.isidentifier() or keyword.iskeyword(clean) or clean.startswith("_"):
            raise ValueError(f"Invalid log level method name: {name!r}")
        if clean in _RESERVED_METHODS:
            raise ValueError(f"Cannot overwrite built-in Logger attribute: {clean!r}")

        specified = (level is not None) + (above is not None) + (below is not None)
        if specified > 1:
            raise ValueError("Specify at most one of level, above, or below")

        if level is not None:
            numeric = resolve_level_number(level)
        elif above is not None:
            numeric = compute_relative_level(resolve_level_number(above), direction="above")
        elif below is not None:
            numeric = compute_relative_level(resolve_level_number(below), direction="below")
        else:
            numeric = logging.INFO

        validated_color = validate_color(color)
        label = clean.upper()

        register_custom_level(label, numeric, validated_color)
        if numeric not in _BUILTIN_LEVELS.values():
            logging.addLevelName(numeric, label)

        def _custom_log(
            self: Logger,
            message: str,
            *,
            stage: str | Iterable[str] | None = None,
            **fields: Any,
        ) -> None:
            self._emit(numeric, message, stage=stage, level_name=label, fields=fields)

        _custom_log.__name__ = clean
        setattr(cls, clean, _custom_log)
        setattr(cls, label, numeric)
        _ADDED_ATTRS.add(clean)
        _ADDED_ATTRS.add(label)
        return numeric

    @classmethod
    def set_color(cls, level_name: str, color: str) -> None:
        """Change the display color of a built-in or custom log level."""
        set_level_color(level_name, color)

    @classmethod
    def get_color(cls, level_name: str) -> str:
        """Return the configured display color for a log level."""
        return get_level_color(level_name)

    @staticmethod
    def get_request() -> str | None:
        """Return the active request ID for the current async task, or None."""
        return get_request()

    @staticmethod
    def set_request(request_id: str | None = None):
        """Set a request ID (auto-generated if omitted). Works directly or as a `with` block."""
        return set_request(request_id)

    @staticmethod
    def clear_request() -> None:
        """Clear the active request ID for the current async task."""
        clear_request()

    @staticmethod
    def context(**fields: Any):
        """Temporarily attach structured fields to all logs within a `with` block."""
        return bind_context(**fields)

    @contextmanager
    def timer(
        self,
        label: str,
        *,
        level: int | str = SUCCESS_LEVEL,
        stage: str | Iterable[str] | None = None,
        **fields: Any,
    ) -> Iterator[None]:
        """Measure block execution time in milliseconds and log completion or failure."""
        numeric = resolve_level_number(level)
        level_label = level.strip().upper() if isinstance(level, str) else logging.getLevelName(numeric)
        start = time.perf_counter()
        try:
            yield
        except Exception:
            duration_ms = round((time.perf_counter() - start) * 1000, 1)
            self._emit(
                logging.ERROR,
                f"{label} failed after {duration_ms:.0f}ms",
                stage=stage,
                level_name="ERROR",
                exc_info=True,
                fields={**fields, "duration_ms": duration_ms},
            )
            raise
        duration_ms = round((time.perf_counter() - start) * 1000, 1)
        self._emit(
            numeric,
            f"{label} completed in {duration_ms:.0f}ms",
            stage=stage,
            level_name=level_label,
            fields={**fields, "duration_ms": duration_ms},
        )

    @classmethod
    def reset_levels(cls) -> None:
        """Remove all custom levels and restore default colors."""
        for attr in list(_ADDED_ATTRS):
            if hasattr(cls, attr):
                delattr(cls, attr)
        _ADDED_ATTRS.clear()
        clear_custom_levels()

    def _emit(
        self,
        level: int,
        message: str,
        *,
        stage: str | Iterable[str] | None = None,
        level_name: str | None = None,
        exc_info: bool = False,
        fields: dict[str, Any],
    ) -> None:
        if _ACTIVE_CONFIG is not None and self.name in _ACTIVE_CONFIG.hide:
            return

        effective_stage = self._default_stage if stage is None else stage
        if not _stage_matches(effective_stage):
            return

        root = _ensure_default_handler()
        if self._logger.level == logging.NOTSET:
            if _ACTIVE_CONFIG is not None and _ACTIVE_CONFIG.level is not None:
                root.setLevel(resolve_level_number(_ACTIVE_CONFIG.level))
            elif any(getattr(h, _DEFAULT_HANDLER_TAG, False) for h in root.handlers):
                root.setLevel(_default_level())

        if not self._logger.isEnabledFor(level):
            return

        extra_redact = _ACTIVE_CONFIG.redact if _ACTIVE_CONFIG is not None else ()
        merged_fields = redact_fields(
            {**get_context(), **fields},
            extra_keys=extra_redact,
        )
        rendered = message
        if merged_fields:
            suffix = " ".join(
                f"{k}={v!r}" if isinstance(v, str) and " " in v else f"{k}={v}"
                for k, v in merged_fields.items()
            )
            rendered = f"{message}  {suffix}"

        resolved_name = level_name or logging.getLevelName(level)
        req_id = get_request()
        req_prefix = f"[{req_id}] " if req_id else ""
        self._logger.log(
            level,
            f"{req_prefix}{rendered}",
            exc_info=exc_info,
            extra={
                "eventstack_context": self.name,
                "eventstack_level_name": resolved_name,
                "eventstack_request_id": req_id,
                "eventstack_message": message,
                "eventstack_fields": merged_fields,
            },
        )

        if level >= logging.ERROR and _ACTIVE_CONFIG is not None and _ACTIVE_CONFIG.on_error is not None:
            exc = sys.exc_info()[1] if exc_info else None
            entry: dict[str, Any] = {
                "level": resolved_name,
                "context": self.name,
                "message": message,
                "request_id": req_id,
                "fields": merged_fields,
                "error": exc,
            }
            try:
                _ACTIVE_CONFIG.on_error(entry)
            except Exception:
                pass

    def debug(self, message: str, *, stage: str | Iterable[str] | None = None, **fields: Any) -> None:
        self._emit(logging.DEBUG, message, stage=stage, level_name="DEBUG", fields=fields)

    def info(self, message: str, *, stage: str | Iterable[str] | None = None, **fields: Any) -> None:
        self._emit(logging.INFO, message, stage=stage, level_name="INFO", fields=fields)

    def success(self, message: str, *, stage: str | Iterable[str] | None = None, **fields: Any) -> None:
        self._emit(SUCCESS_LEVEL, message, stage=stage, level_name="SUCCESS", fields=fields)

    def warning(self, message: str, *, stage: str | Iterable[str] | None = None, **fields: Any) -> None:
        self._emit(logging.WARNING, message, stage=stage, level_name="WARNING", fields=fields)

    def error(self, message: str, *, stage: str | Iterable[str] | None = None, **fields: Any) -> None:
        self._emit(logging.ERROR, message, stage=stage, level_name="ERROR", fields=fields)

    def critical(self, message: str, *, stage: str | Iterable[str] | None = None, **fields: Any) -> None:
        self._emit(logging.CRITICAL, message, stage=stage, level_name="CRITICAL", fields=fields)

    def exception(self, message: str, *, stage: str | Iterable[str] | None = None, **fields: Any) -> None:
        self._emit(logging.ERROR, message, stage=stage, level_name="ERROR", exc_info=True, fields=fields)

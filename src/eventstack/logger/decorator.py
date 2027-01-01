"""@Log decorator for automatic method/class logging, call-tree indentation, and dev flow tracing."""
from __future__ import annotations

import inspect
import linecache
import logging
import sys
import time
from collections.abc import Callable, Iterable
from contextvars import ContextVar
from functools import wraps
from typing import Any, TypeVar, overload

from ..environment import stage as runtime_stage
from .config import resolve_level_number
from .logger import Logger, _ACTIVE_CONFIG, _stage_matches
from .redact import redact_fields

F = TypeVar("F", bound=Callable[..., Any])
C = TypeVar("C", bound=type)

_CALL_DEPTH: ContextVar[int] = ContextVar("eventstack_log_depth", default=0)
_MAX_VALUE_LEN = 200
_MAX_FLOW_STEPS = 50


def _truncate(value: Any) -> str:
    text = repr(value)
    if len(text) > _MAX_VALUE_LEN:
        return text[: _MAX_VALUE_LEN - 3] + "..."
    return text


def _bind_args(func: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any], is_method: bool) -> dict[str, Any]:
    try:
        sig = inspect.signature(func)
        bound = sig.bind_partial(*args, **kwargs)
        bound.apply_defaults()
        items = dict(bound.arguments)
        if is_method and items:
            first_key = next(iter(items))
            if first_key in ("self", "cls"):
                items.pop(first_key, None)
        return items
    except Exception:
        return dict(kwargs)


def _resolve_logger(target_self: Any, fallback_name: str) -> Logger:
    if target_self is not None:
        candidate = getattr(target_self, "logger", None)
        if isinstance(candidate, Logger) or hasattr(candidate, "_emit"):
            return candidate
        return Logger(type(target_self).__name__)
    return Logger(fallback_name)


def _indent(depth: int, branch: str) -> str:
    if depth <= 0:
        return ""
    return "  " * (depth - 1) + f"{branch} "


def _format_summary(
    status: str,
    func_name: str,
    duration_ms: float,
    depth: int,
    *,
    inputs: dict[str, Any] | None,
    output: Any = None,
    show_output: bool = False,
    error: BaseException | None = None,
) -> str:
    prefix = _indent(depth, "└─")
    lines = [f"{prefix}{status} {func_name} ({duration_ms:.0f}ms)"]
    pad = "  " * depth + "   "
    if inputs:
        in_str = " ".join(f"{k}={_truncate(v)}" for k, v in inputs.items())
        lines.append(f"{pad}in:  {in_str}")
    if error is not None:
        lines.append(f"{pad}err: {type(error).__name__}({error!r})")
    elif show_output:
        lines.append(f"{pad}out: {_truncate(output)}")
    return "\n".join(lines)


def _make_line_tracer(
    target_code: Any,
    logger: Logger,
    depth: int,
    level_num: int,
    level_label: str,
    stage_filter: str | Iterable[str] | None,
) -> Callable[..., Any]:
    steps = 0
    truncated_notified = False
    pad = _indent(depth + 1, "│")

    def tracer(frame: Any, event: str, arg: Any) -> Any:
        nonlocal steps, truncated_notified
        if frame.f_code is not target_code:
            return None
        if event == "line":
            if steps >= _MAX_FLOW_STEPS:
                if not truncated_notified:
                    truncated_notified = True
                    logger._emit(
                        level_num,
                        f"{pad}... flow truncated after {_MAX_FLOW_STEPS} lines",
                        stage=stage_filter,
                        level_name=level_label,
                        fields={},
                    )
                return None
            steps += 1
            source = linecache.getline(frame.f_code.co_filename, frame.f_lineno).strip()
            if source:
                logger._emit(
                    level_num,
                    f"{pad}L{frame.f_lineno}: {source}",
                    stage=stage_filter,
                    level_name=level_label,
                    fields={},
                )
        return tracer

    return tracer


def _wrap_function(
    func: F,
    *,
    owner_name: str,
    is_method: bool,
    level: int | str,
    stage: str | Iterable[str] | None,
    args: bool,
    result: bool,
    flow: bool,
) -> F:
    level_num = resolve_level_number(level)
    level_label = level.strip().upper() if isinstance(level, str) else logging.getLevelName(level_num)

    def _prepare(call_args: tuple[Any, ...], call_kwargs: dict[str, Any]):
        target_self = call_args[0] if is_method and call_args else None
        log = _resolve_logger(target_self, owner_name)
        extra_redact = _ACTIVE_CONFIG.redact if _ACTIVE_CONFIG is not None else ()
        raw_inputs = _bind_args(func, call_args, call_kwargs, is_method) if args else None
        safe_inputs = redact_fields(raw_inputs, extra_keys=extra_redact) if raw_inputs is not None else None
        return log, safe_inputs, extra_redact

    def _redact_output(value: Any, extra_redact: Iterable[str]) -> Any:
        return redact_fields({"_out": value}, extra_keys=extra_redact)["_out"]

    if inspect.iscoroutinefunction(func):
        @wraps(func)
        async def async_wrapper(*call_args: Any, **call_kwargs: Any) -> Any:
            if not _stage_matches(stage):
                return await func(*call_args, **call_kwargs)

            log, safe_inputs, extra_redact = _prepare(call_args, call_kwargs)
            depth = _CALL_DEPTH.get()
            token = _CALL_DEPTH.set(depth + 1)
            start = time.perf_counter()

            use_flow = flow and runtime_stage.has(runtime_stage.DEV)
            old_trace = sys.gettrace() if use_flow else None
            if use_flow:
                sys.settrace(
                    _make_line_tracer(func.__code__, log, depth, level_num, level_label, stage)
                )
            try:
                output = await func(*call_args, **call_kwargs)
            except Exception as exc:
                duration_ms = round((time.perf_counter() - start) * 1000, 1)
                msg = _format_summary(
                    "✗",
                    func.__name__,
                    duration_ms,
                    depth,
                    inputs=safe_inputs,
                    error=exc,
                )
                log._emit(
                    logging.ERROR,
                    msg,
                    stage=stage,
                    level_name="ERROR",
                    exc_info=True,
                    fields={"duration_ms": duration_ms},
                )
                raise
            finally:
                if use_flow:
                    sys.settrace(old_trace)
                _CALL_DEPTH.reset(token)

            duration_ms = round((time.perf_counter() - start) * 1000, 1)
            safe_out = _redact_output(output, extra_redact) if result else None
            msg = _format_summary(
                "✓",
                func.__name__,
                duration_ms,
                depth,
                inputs=safe_inputs,
                output=safe_out,
                show_output=result,
            )
            log._emit(
                level_num,
                msg,
                stage=stage,
                level_name=level_label,
                fields={"duration_ms": duration_ms},
            )
            return output

        return async_wrapper  # type: ignore[return-value]

    @wraps(func)
    def sync_wrapper(*call_args: Any, **call_kwargs: Any) -> Any:
        if not _stage_matches(stage):
            return func(*call_args, **call_kwargs)

        log, safe_inputs, extra_redact = _prepare(call_args, call_kwargs)
        depth = _CALL_DEPTH.get()
        token = _CALL_DEPTH.set(depth + 1)
        start = time.perf_counter()

        use_flow = flow and runtime_stage.has(runtime_stage.DEV)
        old_trace = sys.gettrace() if use_flow else None
        if use_flow:
            sys.settrace(
                _make_line_tracer(func.__code__, log, depth, level_num, level_label, stage)
            )
        try:
            output = func(*call_args, **call_kwargs)
        except Exception as exc:
            duration_ms = round((time.perf_counter() - start) * 1000, 1)
            msg = _format_summary(
                "✗",
                func.__name__,
                duration_ms,
                depth,
                inputs=safe_inputs,
                error=exc,
            )
            log._emit(
                logging.ERROR,
                msg,
                stage=stage,
                level_name="ERROR",
                exc_info=True,
                fields={"duration_ms": duration_ms},
            )
            raise
        finally:
            if use_flow:
                sys.settrace(old_trace)
            _CALL_DEPTH.reset(token)

        duration_ms = round((time.perf_counter() - start) * 1000, 1)
        safe_out = _redact_output(output, extra_redact) if result else None
        msg = _format_summary(
            "✓",
            func.__name__,
            duration_ms,
            depth,
            inputs=safe_inputs,
            output=safe_out,
            show_output=result,
        )
        log._emit(
            level_num,
            msg,
            stage=stage,
            level_name=level_label,
            fields={"duration_ms": duration_ms},
        )
        return output

    return sync_wrapper  # type: ignore[return-value]


@overload
def Log(target: C) -> C: ...


@overload
def Log(target: F) -> F: ...


@overload
def Log(
    target: None = None,
    *,
    level: int | str = Logger.DEBUG,
    stage: str | Iterable[str] | None = None,
    args: bool = True,
    result: bool = True,
    flow: bool = False,
) -> Callable[[Any], Any]: ...


def Log(
    target: Any = None,
    *,
    level: int | str = Logger.DEBUG,
    stage: str | Iterable[str] | None = None,
    args: bool = True,
    result: bool = True,
    flow: bool = False,
) -> Any:
    """Automatically log calls, masked inputs/outputs, duration, call tree, and optional dev line flow."""

    def decorate(obj: Any) -> Any:
        if isinstance(obj, type):
            for attr_name, value in list(obj.__dict__.items()):
                if attr_name.startswith("_"):
                    continue
                if inspect.isfunction(value):
                    wrapped = _wrap_function(
                        value,
                        owner_name=obj.__name__,
                        is_method=True,
                        level=level,
                        stage=stage,
                        args=args,
                        result=result,
                        flow=flow,
                    )
                    setattr(obj, attr_name, wrapped)
            return obj

        if callable(obj):
            qualname = getattr(obj, "__qualname__", "")
            is_method = "." in qualname and "<locals>" not in qualname.split(".")[-2]
            if not is_method:
                params = list(inspect.signature(obj).parameters)
                is_method = bool(params and params[0] in ("self", "cls"))
            owner = qualname.split(".")[-2] if "." in qualname else getattr(obj, "__module__", "EventStack")
            return _wrap_function(
                obj,
                owner_name=owner,
                is_method=is_method,
                level=level,
                stage=stage,
                args=args,
                result=result,
                flow=flow,
            )

        raise TypeError("@Log can only be applied to functions, methods, or classes")

    if target is not None:
        return decorate(target)
    return decorate

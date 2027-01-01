"""Zero-dependency Pretty (ANSI + code tracebacks) and JSON formatters for EventStack."""
from __future__ import annotations

import json
import linecache
import logging
import os
import traceback
from datetime import datetime, timezone
from typing import Any

from ..environment import stage as runtime_stage
from .config import get_level_color

_ANSI: dict[str, str] = {
    "gray": "\033[90m",
    "blue": "\033[34m",
    "cyan": "\033[36m",
    "green": "\033[32m",
    "yellow": "\033[33m",
    "magenta": "\033[35m",
    "red": "\033[31m",
    "dark_red": "\033[1;31m",
    "white": "\033[37m",
    "dim": "\033[2m",
    "bold": "\033[1m",
    "reset": "\033[0m",
}


def should_use_colors(setting: bool | None, stream: Any) -> bool:
    if setting is not None:
        return setting
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    isatty = getattr(stream, "isatty", None)
    return bool(isatty()) if callable(isatty) else False


def supports_unicode(stream: Any) -> bool:
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        "✓✗▶─│".encode(encoding)
        return True
    except UnicodeEncodeError:
        return False


def _format_field_value(value: Any) -> str:
    if isinstance(value, str) and (" " in value or value == ""):
        return repr(value)
    return str(value)


def _format_code_traceback(
    exc_info: tuple[Any, Any, Any],
    *,
    use_colors: bool,
    unicode_box: bool,
) -> str:
    exc_type, exc_value, exc_tb = exc_info
    type_name = exc_type.__name__ if exc_type is not None else "Exception"
    msg = str(exc_value) if exc_value is not None else ""

    red = _ANSI["red"] if use_colors else ""
    dim = _ANSI["dim"] if use_colors else ""
    bold = _ANSI["bold"] if use_colors else ""
    reset = _ANSI["reset"] if use_colors else ""

    bar = "─" * 37 if unicode_box else "-" * 37
    pipe = "│" if unicode_box else "|"
    arrow = "▶" if unicode_box else ">"

    lines = ["", f"  {bold}{red}{type_name}{reset}"]
    if msg:
        lines.append(f"  {red}{msg}{reset}")

    frames = traceback.extract_tb(exc_tb) if exc_tb is not None else []
    if frames:
        frame = frames[-1]
        lines.append("")
        lines.append(f"  {dim}{frame.filename}:{frame.lineno}{reset}")
        lines.append(f"  {dim}{bar}{reset}")
        start = max(1, frame.lineno - 2)
        end = frame.lineno + 1
        for lineno in range(start, end + 1):
            src = linecache.getline(frame.filename, lineno).rstrip("\r\n")
            if not src and lineno != frame.lineno:
                continue
            if lineno == frame.lineno:
                lines.append(f"  {red}{lineno:>4} {pipe} {arrow} {src}{reset}")
            else:
                lines.append(f"  {dim}{lineno:>4} {pipe}   {src}{reset}")
    return "\n".join(lines)


class PrettyFormatter(logging.Formatter):
    """Human-friendly aligned console formatter with ANSI colors and clean code tracebacks."""

    def __init__(
        self,
        *,
        use_colors: bool = True,
        unicode_box: bool = True,
        show_tracebacks: bool | None = None,
    ) -> None:
        super().__init__()
        self.use_colors = use_colors
        self.unicode_box = unicode_box
        self.show_tracebacks = show_tracebacks

    def _paint(self, text: str, color: str) -> str:
        if not self.use_colors:
            return text
        code = _ANSI.get(color, "")
        return f"{code}{text}{_ANSI['reset']}" if code else text

    def format(self, record: logging.LogRecord) -> str:
        dt = datetime.fromtimestamp(record.created)
        timestamp = f"{dt:%H:%M:%S}.{int(record.msecs):03d}"

        level_name = getattr(record, "eventstack_level_name", record.levelname)
        context = getattr(record, "eventstack_context", record.name)
        req_id = getattr(record, "eventstack_request_id", None)
        message = getattr(record, "eventstack_message", record.getMessage())
        fields: dict[str, Any] = getattr(record, "eventstack_fields", {}) or {}

        level_color = get_level_color(level_name)
        ts_part = self._paint(timestamp, "dim")
        lvl_part = self._paint(f"{level_name:<8}", level_color)
        req_part = f"{self._paint(f'[{req_id}]', 'cyan')} " if req_id else ""
        ctx_part = self._paint(f"{context:<16}", "bold")

        # Align continuation lines & structured fields cleanly under the message column
        plain_prefix_len = len(timestamp) + 2 + 8 + 1 + (len(req_id) + 3 if req_id else 0) + max(16, len(context)) + 2
        pad = " " * plain_prefix_len

        msg_lines = str(message).splitlines() or [""]
        first_line = f"{ts_part}  {lvl_part} {req_part}{ctx_part}  {msg_lines[0]}"
        out_lines = [first_line]
        for extra_line in msg_lines[1:]:
            out_lines.append(f"{pad}{extra_line}")

        if fields:
            kv = " ".join(f"{k}={_format_field_value(v)}" for k, v in fields.items())
            out_lines.append(f"{pad}{self._paint(kv, 'dim')}")

        if record.exc_info and record.exc_info[0] is not None:
            detailed = (
                self.show_tracebacks
                if self.show_tracebacks is not None
                else runtime_stage.has(runtime_stage.DEV, runtime_stage.TEST)
            )
            if detailed:
                out_lines.append(
                    _format_code_traceback(
                        record.exc_info,
                        use_colors=self.use_colors,
                        unicode_box=self.unicode_box,
                    )
                )
            else:
                exc_type, exc_val, _ = record.exc_info
                out_lines.append(f"{pad}{self._paint(f'{exc_type.__name__}: {exc_val}', 'red')}")

        return "\n".join(out_lines)


class JsonFormatter(logging.Formatter):
    """Structured single-line JSON formatter for production log aggregators."""

    def format(self, record: logging.LogRecord) -> str:
        ts = datetime.fromtimestamp(record.created, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        level_name = getattr(record, "eventstack_level_name", record.levelname)
        context = getattr(record, "eventstack_context", record.name)
        req_id = getattr(record, "eventstack_request_id", None)
        message = getattr(record, "eventstack_message", record.getMessage())
        fields: dict[str, Any] = getattr(record, "eventstack_fields", {}) or {}

        payload: dict[str, Any] = {
            "timestamp": ts,
            "level": level_name,
            "context": context,
            "message": message,
        }
        if req_id is not None:
            payload["request_id"] = req_id

        for key, value in fields.items():
            if key not in payload:
                payload[key] = value

        if record.exc_info and record.exc_info[0] is not None:
            exc_type, exc_val, _ = record.exc_info
            payload["error"] = {
                "type": exc_type.__name__,
                "message": str(exc_val),
                "traceback": self.formatException(record.exc_info),
            }

        return json.dumps(payload, default=str, ensure_ascii=False)

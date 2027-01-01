"""Zero-dependency Prometheus-compatible metrics registry for EventStack."""
from __future__ import annotations

import re
import threading
from collections.abc import Callable
from typing import Any

_METRIC_NAME_RE = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")
_LABEL_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def _validate_metric_name(name: str) -> str:
    if not isinstance(name, str) or not _METRIC_NAME_RE.match(name):
        raise ValueError(f"Invalid Prometheus metric name: {name!r}")
    return name


def _normalize_labels(labels: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    items: list[tuple[str, str]] = []
    for key in sorted(labels):
        if not _LABEL_NAME_RE.match(key):
            raise ValueError(f"Invalid Prometheus label name: {key!r}")
        items.append((key, str(labels[key])))
    return tuple(items)


def _format_labels(labels: tuple[tuple[str, str], ...]) -> str:
    if not labels:
        return ""
    parts = []
    for k, v in labels:
        escaped = v.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')
        parts.append(f'{k}="{escaped}"')
    return "{" + ",".join(parts) + "}"


def _format_number(value: float) -> str:
    if value == int(value):
        return str(int(value))
    return f"{value:.6f}".rstrip("0").rstrip(".")


class Metrics:
    """Thread-safe metrics registry exporting Prometheus text format (0.0.4)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counters: dict[str, dict[tuple[tuple[str, str], ...], float]] = {}
        self._gauges: dict[str, dict[tuple[tuple[str, str], ...], float]] = {}
        self._summaries: dict[str, dict[tuple[tuple[str, str], ...], tuple[float, int]]] = {}
        self._dynamic_gauges: dict[str, Callable[[], float]] = {}

    def inc(self, name: str, value: float = 1.0, **labels: Any) -> None:
        """Increment a counter by ``value`` (must be >= 0)."""
        _validate_metric_name(name)
        if value < 0:
            raise ValueError("Counter increment must be >= 0")
        key = _normalize_labels(labels)
        with self._lock:
            series = self._counters.setdefault(name, {})
            series[key] = series.get(key, 0.0) + float(value)

    def set(self, name: str, value: float, **labels: Any) -> None:
        """Set a gauge to ``value``."""
        _validate_metric_name(name)
        key = _normalize_labels(labels)
        with self._lock:
            series = self._gauges.setdefault(name, {})
            series[key] = float(value)

    def add_gauge(self, name: str, delta: float, **labels: Any) -> None:
        """Adjust a gauge by ``delta`` (positive or negative)."""
        _validate_metric_name(name)
        key = _normalize_labels(labels)
        with self._lock:
            series = self._gauges.setdefault(name, {})
            series[key] = series.get(key, 0.0) + float(delta)

    def observe(self, name: str, value: float, **labels: Any) -> None:
        """Record an observation (emits ``<name>_sum`` and ``<name>_count``)."""
        _validate_metric_name(name)
        key = _normalize_labels(labels)
        with self._lock:
            series = self._summaries.setdefault(name, {})
            total, count = series.get(key, (0.0, 0))
            series[key] = (total + float(value), count + 1)

    def register_gauge(self, name: str, provider: Callable[[], float]) -> None:
        """Register a dynamic gauge evaluated at scrape time."""
        _validate_metric_name(name)
        with self._lock:
            self._dynamic_gauges[name] = provider

    def render_prometheus(self) -> str:
        """Render all recorded metrics in Prometheus 0.0.4 text exposition format."""
        lines: list[str] = []
        with self._lock:
            counters = {k: dict(v) for k, v in self._counters.items()}
            gauges = {k: dict(v) for k, v in self._gauges.items()}
            summaries = {k: dict(v) for k, v in self._summaries.items()}
            dyn_gauges = dict(self._dynamic_gauges)

        for name in sorted(counters):
            lines.append(f"# TYPE {name} counter")
            for labels, value in sorted(counters[name].items()):
                lines.append(f"{name}{_format_labels(labels)} {_format_number(value)}")

        for name in sorted(gauges):
            lines.append(f"# TYPE {name} gauge")
            for labels, value in sorted(gauges[name].items()):
                lines.append(f"{name}{_format_labels(labels)} {_format_number(value)}")

        for name in sorted(dyn_gauges):
            try:
                value = float(dyn_gauges[name]())
            except Exception:
                continue
            lines.append(f"# TYPE {name} gauge")
            lines.append(f"{name} {_format_number(value)}")

        for name in sorted(summaries):
            lines.append(f"# TYPE {name} summary")
            for labels, (total, count) in sorted(summaries[name].items()):
                lbl = _format_labels(labels)
                lines.append(f"{name}_sum{lbl} {_format_number(total)}")
                lines.append(f"{name}_count{lbl} {count}")

        return ("\n".join(lines) + "\n") if lines else ""


__all__ = ["Metrics"]

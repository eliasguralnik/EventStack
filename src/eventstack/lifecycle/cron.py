"""Zero-dependency 5-field cron expression parser and next-run calculator."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

_PRESETS: dict[str, str] = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}


def _parse_field(field: str, min_val: int, max_val: int, *, sunday_seven: bool = False) -> frozenset[int]:
    values: set[int] = set()
    for part in field.split(","):
        part = part.strip()
        if not part:
            raise ValueError(f"Empty cron segment in '{field}'")

        step = 1
        if "/" in part:
            base, step_str = part.split("/", 1)
            if not step_str.isdigit() or int(step_str) <= 0:
                raise ValueError(f"Invalid cron step '{step_str}' in '{field}'")
            step = int(step_str)
        else:
            base = part

        if base == "*":
            start, end = min_val, max_val
        elif "-" in base:
            lo_s, hi_s = base.split("-", 1)
            if not lo_s.isdigit() or not hi_s.isdigit():
                raise ValueError(f"Invalid cron range '{base}' in '{field}'")
            start, end = int(lo_s), int(hi_s)
            if start > end:
                raise ValueError(f"Cron range start > end in '{base}'")
        else:
            if not base.isdigit():
                raise ValueError(f"Invalid cron value '{base}' in '{field}'")
            start = end = int(base)

        upper = 7 if sunday_seven else max_val
        if start < min_val or end > upper:
            raise ValueError(
                f"Cron value out of range [{min_val}, {upper}] in '{part}'"
            )

        for v in range(start, end + 1, step):
            values.add(0 if (sunday_seven and v == 7) else v)

    if not values:
        raise ValueError(f"Cron field '{field}' matched no values")
    return frozenset(values)


def resolve_timezone(tz: str | tzinfo | None) -> tzinfo | None:
    if tz is None or isinstance(tz, tzinfo):
        return tz
    if isinstance(tz, str):
        if tz.upper() == "UTC":
            return timezone.utc
        return ZoneInfo(tz)
    raise TypeError("Cron tz must be a timezone name string, tzinfo, or None")


@dataclass(frozen=True)
class CronSchedule:
    expression: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    day_wildcard: bool
    weekday_wildcard: bool

    @classmethod
    def parse(cls, expression: str) -> CronSchedule:
        if not isinstance(expression, str) or not expression.strip():
            raise ValueError("Cron expression must be a non-empty string")
        raw = expression.strip()
        expanded = _PRESETS.get(raw.lower(), raw)
        parts = expanded.split()
        if len(parts) != 5:
            raise ValueError(
                f"Cron expression must have 5 fields (min hour dom mon dow), got: '{expression}'"
            )
        min_f, hour_f, dom_f, mon_f, dow_f = parts
        return cls(
            expression=raw,
            minutes=_parse_field(min_f, 0, 59),
            hours=_parse_field(hour_f, 0, 23),
            days=_parse_field(dom_f, 1, 31),
            months=_parse_field(mon_f, 1, 12),
            weekdays=_parse_field(dow_f, 0, 6, sunday_seven=True),
            day_wildcard=dom_f == "*",
            weekday_wildcard=dow_f == "*",
        )

    def _day_matches(self, dt: datetime) -> bool:
        # Convert Python weekday (Mon=0..Sun=6) to cron weekday (Sun=0, Mon=1..Sat=6)
        cron_dow = (dt.weekday() + 1) % 7
        dom_ok = dt.day in self.days
        dow_ok = cron_dow in self.weekdays
        if self.day_wildcard and self.weekday_wildcard:
            return True
        if self.day_wildcard:
            return dow_ok
        if self.weekday_wildcard:
            return dom_ok
        # Standard Vixie cron: if both dom and dow are restricted, either match triggers
        return dom_ok or dow_ok

    def next_run(self, after: datetime) -> datetime:
        """Compute the next datetime strictly after ``after`` matching this schedule."""
        candidate = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
        limit_year = after.year + 8

        while candidate.year <= limit_year:
            if candidate.month not in self.months:
                next_month = candidate.month + 1
                next_year = candidate.year
                if next_month > 12:
                    next_month = 1
                    next_year += 1
                candidate = candidate.replace(year=next_year, month=next_month, day=1, hour=0, minute=0)
                continue

            if not self._day_matches(candidate):
                candidate = (candidate + timedelta(days=1)).replace(hour=0, minute=0)
                continue

            if candidate.hour not in self.hours:
                candidate = (candidate + timedelta(hours=1)).replace(minute=0)
                continue

            if candidate.minute not in self.minutes:
                candidate = candidate + timedelta(minutes=1)
                continue

            return candidate

        raise ValueError(f"Cron expression '{self.expression}' has no matching run within 8 years")


__all__ = ["CronSchedule", "resolve_timezone"]

"""Environment bindings and runtime stage management."""
import json
import os
import re
import sys
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Union, get_args, get_origin

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator


_MISSING = object()
_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_DEFAULT_STAGES = frozenset({"dev", "staging", "prod", "test"})


class StageManager:
    """Manage registered and active runtime stages (dev, staging, prod, test, plus custom)."""

    DEV = "dev"
    STAGING = "staging"
    PROD = "prod"
    TEST = "test"

    def __init__(self) -> None:
        self._known: set[str] = set(_DEFAULT_STAGES)
        self._active: set[str] | None = None

    @staticmethod
    def _normalize(name: str) -> str:
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Stage name must be a non-empty string")
        return name.strip().lower()

    def _require_known(self, name: str) -> str:
        normalized = self._normalize(name)
        if normalized not in self._known:
            known = ", ".join(sorted(self._known))
            raise ValueError(
                f"Unknown stage {normalized!r}. Register it with stage.create({normalized!r}) first. "
                f"Known stages: {known}"
            )
        return normalized

    def _resolve_default(self) -> set[str]:
        raw = os.environ.get("EVENTSTACK_STAGE") or os.environ.get("STAGE")
        if raw is None:
            file_values = dotenv_values(_env_file(), encoding="utf-8-sig", interpolate=False)
            raw = file_values.get("EVENTSTACK_STAGE") or file_values.get("STAGE")
        if raw is not None and raw.strip():
            names = [part.strip() for part in raw.split(",") if part.strip()]
            return {self._require_known(name) for name in names}
        if os.environ.get("_EVENTSTACK_TEST") == "1":
            return {"test"}
        if os.environ.get("_EVENTSTACK_DEV") == "1":
            return {"dev"}
        return {"prod"}

    @property
    def known(self) -> frozenset[str]:
        """Return all registered stage names."""
        return frozenset(self._known)

    def create(self, *names: str) -> str | tuple[str, ...]:
        """Register one or more custom stages without activating them."""
        if not names:
            raise ValueError("Provide at least one stage name")
        created = tuple(self._normalize(name) for name in names)
        self._known.update(created)
        return created[0] if len(created) == 1 else created

    def __getattr__(self, name: str) -> str:
        if name.isupper() and name.lower() in self._known:
            return name.lower()
        raise AttributeError(f"Unknown stage attribute: stage.{name}")

    def set(self, *names: str) -> None:
        """Activate one or more registered stages."""
        if not names:
            raise ValueError("Provide at least one stage name")
        validated = [self._require_known(name) for name in names]
        if self._active is None:
            self._active = set(validated)
        else:
            self._active.update(validated)

    def unset(self, *names: str) -> None:
        """Deactivate one or more registered stages."""
        if not names:
            raise ValueError("Provide at least one stage name")
        validated = [self._require_known(name) for name in names]
        if self._active is None:
            self._active = self._resolve_default()
        for name in validated:
            self._active.discard(name)

    def unset_all(self) -> None:
        """Deactivate all stages."""
        self._active = set()

    def get(self) -> frozenset[str]:
        """Return all currently active stages."""
        if self._active is None:
            return frozenset(self._resolve_default())
        return frozenset(self._active)

    def has(self, *names: str) -> bool:
        """Return True if at least one of the given registered stages is active."""
        if not names:
            raise ValueError("Provide at least one stage name")
        validated = [self._require_known(name) for name in names]
        active = self.get()
        return any(name in active for name in validated)

    def __contains__(self, name: object) -> bool:
        if not isinstance(name, str):
            return False
        return self.has(name)

    def reset(self) -> None:
        """Reset custom stages and active overrides back to defaults."""
        self._known = set(_DEFAULT_STAGES)
        self._active = None


stage = StageManager()


@dataclass(frozen=True)
class _Binding:
    name: str
    default: Any = field(default=_MISSING, repr=False)


def env(name: str, *, default: Any = _MISSING) -> Any:
    """Bind a transport field to a required variable or an explicit fallback."""
    if not isinstance(name, str) or not _KEY.fullmatch(name):
        raise ValueError("Invalid environment variable name")
    return _Binding(name, default)


def _env_file():
    script = getattr(sys.modules.get("__main__"), "__file__", None)
    if script and Path(script).name == "main.py":
        return Path(script).resolve().with_name(".env")
    return Path.cwd() / ".env"


def _convert(value, annotation):
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        non_none = [arg for arg in get_args(annotation) if arg is not type(None)]
        if len(non_none) == 1:
            annotation = non_none[0]
            origin = get_origin(annotation)
    if annotation is bool:
        return {"true": True, "1": True, "false": False, "0": False}[value.lower()]
    if annotation is int:
        if not re.fullmatch(r"[+-]?[0-9]+", value):
            raise ValueError
        return int(value)
    if origin is list:
        return json.loads(value)
    return value


class EnvironmentSettings(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, hide_input_in_errors=True)
    env_prefix: str | None = Field(default=None, exclude=True, repr=False)

    @model_validator(mode="before")
    @classmethod
    def resolve_variables(cls, inputs):
        if not isinstance(inputs, dict):
            return inputs
        prefix = inputs.get("env_prefix")
        if prefix is not None:
            if not isinstance(prefix, str) or not _KEY.fullmatch(prefix) or not prefix.strip("_"):
                raise ValueError("Invalid env_prefix")
            prefix = prefix.rstrip("_").upper()
        if prefix is None and not any(isinstance(v, _Binding) for v in inputs.values()):
            return inputs

        values = inputs.copy()
        file_values = dotenv_values(_env_file(), encoding="utf-8-sig", interpolate=False)
        errors = []
        for key, info in cls.model_fields.items():
            if key == "env_prefix":
                continue
            binding = inputs.get(key)
            if not isinstance(binding, _Binding):
                if not prefix or key in inputs:
                    continue
                binding = _Binding(f"{prefix}_{key.upper()}")
            name = binding.name
            raw = os.environ.get(name, file_values.get(name, _MISSING))
            if raw is _MISSING:
                if binding.default is not _MISSING:
                    values[key] = binding.default
                    continue
                if key not in inputs and not info.is_required():
                    continue
                errors.append(f"{name} ({key}) is required")
                continue
            if raw is None or not raw.strip():
                errors.append(f"{name} ({key}) is empty")
                continue
            try:
                value = _convert(raw, info.annotation)
                values[key] = TypeAdapter(info.rebuild_annotation()).validate_python(value, strict=True)
            except (ValidationError, KeyError, ValueError):
                expected = {bool: "true/false or 1/0", int: "an integer"}.get(info.annotation, "a valid value")
                if key == "port":
                    expected = "an integer from 1 to 65535"
                if get_origin(info.annotation) is list:
                    expected = "a JSON array of strings"
                errors.append(f"{name} ({key}) requires {expected}")
        if errors:
            raise ValueError("Environment errors:\n  " + "\n  ".join(errors))
        return values

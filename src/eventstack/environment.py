"""Environment bindings resolved during transport configuration."""
import json
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, get_origin

from dotenv import dotenv_values
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator


_MISSING = object()
_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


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
    if annotation is bool:
        return {"true": True, "1": True, "false": False, "0": False}[value.lower()]
    if annotation is int:
        if not re.fullmatch(r"[+-]?[0-9]+", value):
            raise ValueError
        return int(value)
    if get_origin(annotation) is list:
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

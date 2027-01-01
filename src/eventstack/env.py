"""Public `eventstack.env` module exporting `stage` and `env()`."""
import sys
import types
from typing import Any

from .environment import EnvironmentSettings, StageManager, _MISSING, env, stage

__all__ = [
    "EnvironmentSettings",
    "StageManager",
    "env",
    "stage",
]


class _CallableEnvModule(types.ModuleType):
    def __call__(self, name: str, *, default: Any = _MISSING) -> Any:
        return env(name, default=default)


sys.modules[__name__].__class__ = _CallableEnvModule

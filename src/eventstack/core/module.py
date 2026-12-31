from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .provider import Provider


def Module(
    *,
    imports: list[type] | None = None,
    providers: list[type | Provider] | None = None,
    controllers: list[type] | None = None,
    exports: list[type | Provider] | None = None,
    global_: bool = False,
):
    def decorator(cls: type) -> type:
        cls.__module_imports__ = tuple(imports or ())
        cls.__module_providers__ = tuple(providers or ())
        cls.__module_controllers__ = tuple(controllers or ())
        cls.__module_exports__ = None if exports is None else tuple(exports)
        cls.__module_global__ = bool(global_)
        return cls

    return decorator

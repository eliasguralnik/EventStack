"""Protocol-agnostic Request Middleware for EventStack endpoints."""
from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, get_type_hints

if TYPE_CHECKING:
    from .core.container import Container
    from .guards import RequestContext

NextFn = Callable[[], Awaitable[Any]]


class Middleware:
    """Base class for endpoint middleware wrapping request execution.

    Subclasses implement ``async def handle(self, ctx, next)`` and call
    ``await next()`` to continue down the pipeline (next middleware ->
    guards -> DTO validation -> endpoint handler).
    """

    async def handle(self, ctx: RequestContext, next: NextFn) -> Any:
        raise NotImplementedError("Middleware subclasses must implement handle(ctx, next)")


def _is_valid_middleware(entry: Any) -> bool:
    if isinstance(entry, Middleware):
        return True
    if isinstance(entry, type) and issubclass(entry, Middleware):
        return True
    return False


def UseMiddleware(*middleware: type[Middleware] | Middleware):
    """Attach one or more Middleware classes/instances to a ``@Controller`` or ``@Endpoint``."""
    if not middleware:
        raise ValueError("@UseMiddleware requires at least one Middleware")
    for entry in middleware:
        if not _is_valid_middleware(entry):
            raise TypeError(f"Expected a Middleware subclass or instance, got {entry!r}")

    def decorator(target: Any) -> Any:
        existing = tuple(getattr(target, "__middleware__", ()))
        target.__middleware__ = (*middleware, *existing)
        return target

    return decorator


class MiddlewareRegistry:
    """Holds global middleware and executes middleware chains with DI support."""

    def __init__(self, global_middleware: list[type[Middleware] | Middleware] | None = None) -> None:
        self._global_middleware: tuple[type[Middleware] | Middleware, ...] = tuple(
            global_middleware or ()
        )

    @property
    def global_middleware(self) -> tuple[type[Middleware] | Middleware, ...]:
        return self._global_middleware

    def _resolve_middleware(
        self,
        entry: type[Middleware] | Middleware,
        container: Container | None,
    ) -> Middleware:
        if isinstance(entry, Middleware):
            return entry
        if container is None:
            return entry()
        if container.has(entry):
            return container.resolve(entry)
        sig = inspect.signature(entry.__init__)
        try:
            hints = get_type_hints(entry.__init__)
        except Exception:
            hints = {}
        kwargs: dict[str, Any] = {}
        for name, param in list(sig.parameters.items())[1:]:
            if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
                continue
            ann = hints.get(name, param.annotation)
            if isinstance(ann, type) and container.has(ann):
                kwargs[name] = container.resolve(ann)
            elif param.default is inspect.Parameter.empty:
                kwargs[name] = container.resolve(ann)
        return entry(**kwargs)

    async def execute(
        self,
        route_middleware: tuple[type[Middleware] | Middleware, ...],
        ctx: RequestContext,
        final: NextFn,
        *,
        container: Container | None = None,
    ) -> Any:
        chain = (*self._global_middleware, *route_middleware)
        if not chain:
            return await final()

        async def call_at(index: int) -> Any:
            if index >= len(chain):
                return await final()
            instance = self._resolve_middleware(chain[index], container)
            result = instance.handle(ctx, lambda: call_at(index + 1))
            if inspect.isawaitable(result):
                return await result
            return result

        return await call_at(0)


__all__ = [
    "Middleware",
    "MiddlewareRegistry",
    "NextFn",
    "UseMiddleware",
]

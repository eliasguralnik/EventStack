"""Protocol-agnostic Guards and RequestContext for EventStack endpoints."""
from __future__ import annotations

import inspect
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any, get_type_hints

from .exceptions import ForbiddenException, UnauthorizedException

if TYPE_CHECKING:
    from .core.container import Container


class Headers(Mapping[str, str]):
    """Case-insensitive read-only mapping for request headers/metadata."""

    def __init__(self, data: Mapping[str, Any] | None = None) -> None:
        self._data: dict[str, str] = {}
        if data:
            for key, value in data.items():
                self._data[str(key).lower()] = str(value)

    def __getitem__(self, key: str) -> str:
        return self._data[key.lower()]

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def __contains__(self, key: object) -> bool:
        if not isinstance(key, str):
            return False
        return key.lower() in self._data

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key.lower(), default)

    def to_dict(self) -> dict[str, str]:
        return dict(self._data)

    def __repr__(self) -> str:
        return f"Headers({self._data!r})"


@dataclass
class RequestContext:
    """Protocol-agnostic context available to Guards and Endpoints."""

    action: str
    request_id: str
    transport: str = "internal"
    headers: Headers = field(default_factory=Headers)
    data: dict[str, Any] = field(default_factory=dict)
    user: Any = None
    roles: tuple[str, ...] = ()
    state: dict[str, Any] = field(default_factory=dict)


_current_request_context: ContextVar[RequestContext | None] = ContextVar(
    "eventstack_request_context",
    default=None,
)


def get_request_context() -> RequestContext | None:
    """Return the active ``RequestContext`` for the current async task, if any."""
    return _current_request_context.get()


@contextmanager
def set_request_context(ctx: RequestContext) -> Iterator[RequestContext]:
    token = _current_request_context.set(ctx)
    try:
        yield ctx
    finally:
        _current_request_context.reset(token)


class Guard:
    """Base class for endpoint authorization and pre-execution guards."""

    async def can_activate(self, ctx: RequestContext) -> bool:
        raise NotImplementedError("Guard subclasses must implement can_activate(ctx)")


def _is_valid_guard(guard: Any) -> bool:
    if isinstance(guard, Guard):
        return True
    if isinstance(guard, type) and issubclass(guard, Guard):
        return True
    return False


def UseGuards(*guards: type[Guard] | Guard):
    """Attach one or more Guards to a ``@Controller`` class or ``@Endpoint`` method."""
    if not guards:
        raise ValueError("@UseGuards requires at least one Guard")
    for guard in guards:
        if not _is_valid_guard(guard):
            raise TypeError(f"Expected a Guard subclass or instance, got {guard!r}")

    def decorator(target: Any) -> Any:
        existing = tuple(getattr(target, "__guards__", ()))
        target.__guards__ = (*guards, *existing)
        return target

    return decorator


def _normalize_role(role: str | Enum) -> str:
    if isinstance(role, Enum):
        value = role.value
        if isinstance(value, str) and value.strip():
            return value
        return str(value)
    if isinstance(role, str) and role.strip():
        return role.strip()
    raise ValueError(f"Role must be a non-empty string or Enum, got {role!r}")


def _extract_user_roles(user: Any) -> set[str]:
    found: set[str] = set()
    sources: list[Any] = []
    if isinstance(user, Mapping):
        if "role" in user:
            sources.append(user.get("role"))
        if "roles" in user:
            sources.append(user.get("roles"))
    else:
        if hasattr(user, "role"):
            sources.append(getattr(user, "role"))
        if hasattr(user, "roles"):
            sources.append(getattr(user, "roles"))

    for source in sources:
        if source is None:
            continue
        if isinstance(source, (str, Enum)):
            found.add(source.value if isinstance(source, Enum) else source.strip())
        elif isinstance(source, Iterable):
            for item in source:
                if isinstance(item, Enum):
                    found.add(str(item.value))
                elif isinstance(item, str) and item.strip():
                    found.add(item.strip())
    return found


class RolesGuard(Guard):
    """Built-in guard enforcing ``@Roles(...)`` metadata against ``ctx.user``.

    Supports ``dict`` users (``user["role"]`` / ``user["roles"]``) and object
    users (``user.role`` / ``user.roles``), with single or multiple roles (OR).
    """

    def can_activate(self, ctx: RequestContext) -> bool:
        if not ctx.roles:
            return True
        if ctx.user is None:
            raise UnauthorizedException("Authentication required")
        user_roles = _extract_user_roles(ctx.user)
        if not any(role in user_roles for role in ctx.roles):
            raise ForbiddenException("Insufficient role")
        return True


def Roles(*roles: str | Enum):
    """Restrict a ``@Controller`` or ``@Endpoint`` to users holding at least one role.

    An endpoint-level ``@Roles(...)`` overrides a controller-level ``@Roles(...)``.
    Enforced automatically after guards, or explicitly via ``RolesGuard``.
    """
    if not roles:
        raise ValueError("@Roles requires at least one role")
    normalized = tuple(_normalize_role(role) for role in roles)

    def decorator(target: Any) -> Any:
        target.__roles__ = normalized
        return target

    return decorator


def Public():
    """Mark a ``@Controller`` or ``@Endpoint`` as public, skipping global and controller guards."""

    def decorator(target: Any) -> Any:
        target.__is_public__ = True
        return target

    return decorator


class GuardRegistry:
    """Holds global guards and resolves/executes guard chains with DI support."""

    def __init__(self, global_guards: list[type[Guard] | Guard] | None = None) -> None:
        self._global_guards: tuple[type[Guard] | Guard, ...] = tuple(global_guards or ())

    @property
    def global_guards(self) -> tuple[type[Guard] | Guard, ...]:
        return self._global_guards

    def _resolve_guard(
        self,
        guard: type[Guard] | Guard,
        container: Container | None,
    ) -> Guard:
        if isinstance(guard, Guard):
            return guard
        if container is None:
            return guard()
        if container.has(guard):
            return container.resolve(guard)
        # Auto-instantiate guard with dependencies resolved from container
        sig = inspect.signature(guard.__init__)
        try:
            hints = get_type_hints(guard.__init__)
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
        return guard(**kwargs)

    async def execute(
        self,
        guards: tuple[type[Guard] | Guard, ...],
        ctx: RequestContext,
        *,
        container: Container | None = None,
        is_public: bool = False,
        roles_only: bool = False,
    ) -> None:
        chain = guards if is_public else (*self._global_guards, *guards)
        roles_checked = False
        for entry in chain:
            instance = self._resolve_guard(entry, container)
            if roles_only and not isinstance(instance, RolesGuard):
                continue
            if isinstance(instance, RolesGuard):
                roles_checked = True
            allowed = instance.can_activate(ctx)
            if inspect.isawaitable(allowed):
                allowed = await allowed
            if not allowed:
                raise ForbiddenException()

        if ctx.roles and not is_public and not roles_checked:
            roles_guard = self._resolve_guard(RolesGuard, container)
            allowed = roles_guard.can_activate(ctx)
            if inspect.isawaitable(allowed):
                allowed = await allowed
            if not allowed:
                raise ForbiddenException()


__all__ = [
    "Guard",
    "GuardRegistry",
    "Headers",
    "Public",
    "RequestContext",
    "Roles",
    "RolesGuard",
    "UseGuards",
    "get_request_context",
    "set_request_context",
]

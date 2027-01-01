import inspect
from collections.abc import Callable
from functools import wraps
from typing import Any

from ..logger import Logger

_router_logger = Logger("Router")


class ApiRouter:
    def __init__(self) -> None:
        self._routes: dict[str, Callable] = {}
        self._transports: dict[str, str | type | None] = {}
        self._guards: dict[str, tuple] = {}
        self._public: dict[str, bool] = {}
        self._roles: dict[str, tuple[str, ...]] = {}
        self._middleware: dict[str, tuple] = {}
        self._throttle: dict[str, Any] = {}

    def register_controller(self, controller: object) -> None:
        prefix = getattr(controller, "__controller_prefix__", None)

        if not prefix:
            raise ValueError(
                f"{type(controller).__name__} is missing @Controller"
            )

        controller_cls = type(controller)
        controller_guards = tuple(getattr(controller_cls, "__guards__", ()))
        controller_public = bool(getattr(controller_cls, "__is_public__", False))
        controller_roles = tuple(getattr(controller_cls, "__roles__", ()))
        controller_middleware = tuple(getattr(controller_cls, "__middleware__", ()))
        controller_throttle = getattr(controller_cls, "__throttle__", None)

        for _, method in inspect.getmembers(controller, inspect.ismethod):
            endpoint = getattr(method, "__endpoint_name__", None)

            if endpoint is None:
                continue

            action = f"{prefix}.{endpoint}"

            if action in self._routes:
                raise ValueError(f"Duplicate endpoint: {action}")

            endpoint_public = bool(getattr(method, "__is_public__", False))
            endpoint_guards = tuple(getattr(method, "__guards__", ()))
            is_public = endpoint_public or controller_public
            effective_guards = (
                endpoint_guards
                if endpoint_public
                else (*controller_guards, *endpoint_guards)
            )
            if is_public:
                effective_roles: tuple[str, ...] = ()
            elif hasattr(method, "__roles__"):
                effective_roles = tuple(getattr(method, "__roles__", ()))
            else:
                effective_roles = controller_roles

            self._routes[action] = method
            self._transports[action] = getattr(method, "__endpoint_transport__", None)
            self._guards[action] = effective_guards
            self._public[action] = is_public
            self._roles[action] = effective_roles
            self._middleware[action] = (
                *controller_middleware,
                *tuple(getattr(method, "__middleware__", ())),
            )
            self._throttle[action] = getattr(method, "__throttle__", controller_throttle)
            _router_logger.debug(f"{action} registered")

    def register_scoped_controller(
        self,
        controller_cls: type,
        container,
        *,
        on_instance=None,
    ) -> None:
        prefix = getattr(controller_cls, "__controller_prefix__", None)

        if not prefix:
            raise ValueError(
                f"{controller_cls.__name__} is missing @Controller"
            )

        controller_guards = tuple(getattr(controller_cls, "__guards__", ()))
        controller_public = bool(getattr(controller_cls, "__is_public__", False))
        controller_roles = tuple(getattr(controller_cls, "__roles__", ()))
        controller_middleware = tuple(getattr(controller_cls, "__middleware__", ()))
        controller_throttle = getattr(controller_cls, "__throttle__", None)

        for method_name, func in inspect.getmembers(controller_cls, inspect.isfunction):
            endpoint = getattr(func, "__endpoint_name__", None)

            if endpoint is None:
                continue

            action = f"{prefix}.{endpoint}"

            if action in self._routes:
                raise ValueError(f"Duplicate endpoint: {action}")

            def _make_handler(name: str, raw_func: Callable) -> Callable:
                @wraps(raw_func)
                async def handler(**kwargs):
                    instance = container.resolve(controller_cls)
                    if on_instance is not None:
                        on_instance(instance)
                    return await getattr(instance, name)(**kwargs)

                handler.__func__ = raw_func  # type: ignore[attr-defined]
                return handler

            endpoint_public = bool(getattr(func, "__is_public__", False))
            endpoint_guards = tuple(getattr(func, "__guards__", ()))
            is_public = endpoint_public or controller_public
            effective_guards = (
                endpoint_guards
                if endpoint_public
                else (*controller_guards, *endpoint_guards)
            )
            if is_public:
                effective_roles: tuple[str, ...] = ()
            elif hasattr(func, "__roles__"):
                effective_roles = tuple(getattr(func, "__roles__", ()))
            else:
                effective_roles = controller_roles

            self._routes[action] = _make_handler(method_name, func)
            self._transports[action] = getattr(func, "__endpoint_transport__", None)
            self._guards[action] = effective_guards
            self._public[action] = is_public
            self._roles[action] = effective_roles
            self._middleware[action] = (
                *controller_middleware,
                *tuple(getattr(func, "__middleware__", ())),
            )
            self._throttle[action] = getattr(func, "__throttle__", controller_throttle)
            _router_logger.debug(f"{action} registered")

    def resolve(
        self,
        action: str,
        *,
        transport_name: str | None = None,
        transport_type: type | None = None,
    ) -> Callable | None:
        handler = self._routes.get(action)
        if handler is None:
            return None

        allowed = self._transports.get(action)
        if allowed is None or (transport_name is None and transport_type is None):
            return handler

        if isinstance(allowed, str):
            return handler if allowed == transport_name else None

        if isinstance(allowed, type):
            return handler if transport_type is allowed else None

        return None

    def guards_for(self, action: str) -> tuple[bool, tuple]:
        return self._public.get(action, False), self._guards.get(action, ())

    def roles_for(self, action: str) -> tuple[str, ...]:
        return self._roles.get(action, ())

    def middleware_for(self, action: str) -> tuple:
        return self._middleware.get(action, ())

    def throttle_for(self, action: str) -> Any:
        return self._throttle.get(action)

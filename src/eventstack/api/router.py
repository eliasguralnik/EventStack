import inspect
from collections.abc import Callable
from functools import wraps

from ..logger import Logger

_router_logger = Logger("Router")


class ApiRouter:
    def __init__(self) -> None:
        self._routes: dict[str, Callable] = {}
        self._transports: dict[str, str | type | None] = {}

    def register_controller(self, controller: object) -> None:
        prefix = getattr(controller, "__controller_prefix__", None)

        if not prefix:
            raise ValueError(
                f"{type(controller).__name__} is missing @Controller"
            )

        for _, method in inspect.getmembers(controller, inspect.ismethod):
            endpoint = getattr(method, "__endpoint_name__", None)

            if endpoint is None:
                continue

            action = f"{prefix}.{endpoint}"

            if action in self._routes:
                raise ValueError(f"Duplicate endpoint: {action}")

            self._routes[action] = method
            self._transports[action] = getattr(method, "__endpoint_transport__", None)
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

            self._routes[action] = _make_handler(method_name, func)
            self._transports[action] = getattr(func, "__endpoint_transport__", None)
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

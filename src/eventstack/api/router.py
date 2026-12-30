import inspect
from collections.abc import Callable


class ApiRouter:
    def __init__(self) -> None:
        self._routes: dict[str, Callable] = {}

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

    def resolve(self, action: str) -> Callable | None:
        return self._routes.get(action)
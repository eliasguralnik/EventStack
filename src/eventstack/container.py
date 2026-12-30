from typing import Any, TypeVar, get_type_hints
import inspect

T = TypeVar("T")


class Container:

    def __init__(self) -> None:
        self._instances: dict[type, Any] = {}
        self._providers: set[type] = set()
        self._resolving: set[type] = set()

    def register_instance(self, token: type[T], instance: T) -> None:
        self._instances[token] = instance

    def register_provider(self, provider: type) -> None:
        self._providers.add(provider)

    def resolve(self, token: type[T]) -> T:
        if token in self._instances:
            return self._instances[token]

        if token not in self._providers:
            raise ValueError(
                f"Provider {token.__name__} is not registered"
            )

        if token in self._resolving:
            raise ValueError(
                f"Circular dependency detected: {token.__name__}"
            )

        self._resolving.add(token)

        try:
            instance = self._create_instance(token)
            self._instances[token] = instance

            return instance

        finally:
            self._resolving.remove(token)

    def _create_instance(self, provider: type[T]) -> T:
        constructor = provider.__init__

        if constructor is object.__init__:
            return provider()

        signature = inspect.signature(constructor)
        hints = get_type_hints(constructor)

        dependencies = {}

        for name, parameter in signature.parameters.items():
            if name == "self":
                continue

            if parameter.kind in (
                inspect.Parameter.VAR_POSITIONAL,
                inspect.Parameter.VAR_KEYWORD,
            ):
                continue

            if parameter.kind == inspect.Parameter.POSITIONAL_ONLY:
                raise TypeError(
                    f"Positional-only parameter '{name}' is not supported"
                )

            if name not in hints:
                raise TypeError(
                    f"Missing type annotation for '{name}' "
                    f"in {provider.__name__}"
                )

            dependency_type = hints[name]

            dependencies[name] = self.resolve(dependency_type)

        return provider(**dependencies)
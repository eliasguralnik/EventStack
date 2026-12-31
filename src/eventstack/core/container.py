from typing import Any, TypeVar, get_type_hints
import inspect

T = TypeVar("T")


class Container:

    def __init__(self) -> None:
        self._instances: dict[type, Any] = {}
        self._providers: set[type] = set()
        self._overrides: dict[type, Any] = {}
        self._known: set[type] = set()
        self._resolving: set[type] = set()

    def register_instance(self, token: type[T], instance: T) -> None:
        self._known.add(token)
        if token not in self._overrides:
            self._instances[token] = instance

    def register_provider(self, provider: type) -> None:
        self._known.add(provider)
        self._providers.add(provider)

    def override(self, token: type[T], replacement: Any) -> None:
        if not isinstance(token, type):
            raise TypeError("Override token must be a type")
        self._overrides[token] = replacement
        self._instances.pop(token, None)

    def validate_overrides(self) -> None:
        unknown = [token for token in self._overrides if token not in self._known]
        if unknown:
            names = ", ".join(token.__name__ for token in unknown)
            raise ValueError(f"Cannot override unregistered provider: {names}")

    def resolve(self, token: type[T]) -> T:
        if token in self._instances:
            return self._instances[token]

        if token in self._overrides:
            replacement = self._overrides[token]
            if not isinstance(replacement, type):
                self._instances[token] = replacement
                return replacement
            return self._resolve_class(token, replacement)

        if token not in self._providers:
            raise ValueError(
                f"Provider {token.__name__} is not registered"
            )

        return self._resolve_class(token, token)

    def _resolve_class(self, token: type[T], impl: type[T]) -> T:
        if token in self._resolving:
            raise ValueError(
                f"Circular dependency detected: {token.__name__}"
            )

        self._resolving.add(token)

        try:
            instance = self._create_instance(impl)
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

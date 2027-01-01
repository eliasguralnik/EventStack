from __future__ import annotations

import inspect
import types
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from typing import Any, TypeVar, Union, get_args, get_origin, get_type_hints

from .provider import Provider, Scope, _UNSET, provide

T = TypeVar("T")


def _format_token(token: Any) -> str:
    return getattr(token, "__name__", repr(token))


def _unwrap_optional(annotation: Any) -> Any:
    origin = get_origin(annotation)
    if origin in (Union, types.UnionType):
        args = get_args(annotation)
        non_none = [arg for arg in args if arg is not type(None)]
        if len(non_none) == 1 and type(None) in args:
            return non_none[0]
    return annotation


async def _close_instance(instance: Any) -> None:
    aclose = getattr(instance, "aclose", None)
    if callable(aclose):
        result = aclose()
        if inspect.isawaitable(result):
            await result
        return
    close = getattr(instance, "close", None)
    if callable(close):
        result = close()
        if inspect.isawaitable(result):
            await result


class Container:

    def __init__(self) -> None:
        self._instances: dict[type, Any] = {}
        self._bindings: dict[type, Provider] = {}
        self._contextual: dict[type, Callable[[type | None], Any]] = {}
        self._overrides: dict[type, Any] = {}
        self._known: set[type] = set()
        self._scope_var: ContextVar[dict[type, Any] | None] = ContextVar(
            "eventstack_request_scope",
            default=None,
        )

    @asynccontextmanager
    async def scope(self) -> AsyncIterator[None]:
        """Open an isolated request scope and close all scoped instances on exit."""
        scoped: dict[type, Any] = {}
        reset_token = self._scope_var.set(scoped)
        try:
            yield
        finally:
            self._scope_var.reset(reset_token)
            first_error: Exception | None = None
            for instance in reversed(list(scoped.values())):
                try:
                    await _close_instance(instance)
                except Exception as exc:
                    if first_error is None:
                        first_error = exc
            if first_error is not None:
                raise first_error

    def has(self, token: Any) -> bool:
        """Return True if ``token`` is registered in this container."""
        return self._is_registered(token)

    def _is_registered(self, token: Any) -> bool:
        return (
            token in self._instances
            or token in self._overrides
            or token in self._bindings
            or token in self._contextual
        )

    def register_contextual(
        self,
        token: type[T],
        factory: Callable[[type | None], T],
    ) -> None:
        """Register a token built per consuming class (e.g. Logger per service)."""
        self._known.add(token)
        self._contextual[token] = factory

    def register_instance(self, token: type[T], instance: T) -> None:
        self._known.add(token)
        if token not in self._overrides:
            self._instances[token] = instance

    def register_value(self, token: type[T], value: T) -> None:
        self.register_instance(token, value)

    def register_class(
        self,
        token: type[T],
        impl: type[T],
        *,
        scope: Scope = Scope.SINGLETON,
    ) -> None:
        self.register_provider(provide(token, use_class=impl, scope=scope))

    def register_factory(
        self,
        token: type[T],
        factory: Callable[..., T],
        *,
        scope: Scope = Scope.SINGLETON,
    ) -> None:
        self.register_provider(provide(token, use_factory=factory, scope=scope))

    def register_provider(self, provider: type | Provider) -> None:
        if isinstance(provider, Provider):
            binding = provider
        elif isinstance(provider, type):
            binding = Provider(token=provider, use_class=provider)
        else:
            raise TypeError("Provider must be a class or a provide(...) definition")

        existing = self._bindings.get(binding.token)
        if existing is not None and existing != binding:
            raise ValueError(
                f"Duplicate provider registration for {_format_token(binding.token)}"
            )

        self._known.add(binding.token)
        if binding.use_value is not _UNSET:
            if binding.token not in self._overrides:
                self._instances[binding.token] = binding.use_value
            self._bindings[binding.token] = binding
        else:
            self._bindings[binding.token] = binding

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

    def _effective_binding(self, token: type) -> Provider | None:
        if token in self._overrides:
            replacement = self._overrides[token]
            if isinstance(replacement, Provider):
                return replacement
            if isinstance(replacement, type):
                return Provider(token=token, use_class=replacement)
            return None
        return self._bindings.get(token)

    def _direct_dependencies(self, binding: Provider) -> list[type]:
        if binding.use_value is not _UNSET:
            return []
        if binding.use_factory is not None:
            target: Callable[..., Any] = binding.use_factory
            skip_self = False
        else:
            assert binding.use_class is not None
            constructor = binding.use_class.__init__
            if constructor is object.__init__:
                return []
            target = constructor
            skip_self = True

        try:
            signature = inspect.signature(target)
            hints = get_type_hints(target)
        except Exception:
            return []

        deps: list[type] = []
        for name, parameter in signature.parameters.items():
            if skip_self and name == "self":
                continue
            if name not in hints:
                continue
            dep_type = _unwrap_optional(hints[name])
            if isinstance(dep_type, type) and self._is_registered(dep_type):
                deps.append(dep_type)
        return deps

    def dependencies_of(self, token: type) -> list[type]:
        """Return direct registered dependency tokens of a provider or controller."""
        binding = self._effective_binding(token)
        if binding is None:
            return []
        return self._direct_dependencies(binding)

    def effective_scope(self, token: type) -> Scope:
        """Return the effective scope of a token, propagating Scope.REQUEST upward."""
        visited: set[type] = set()

        def check(current: type) -> Scope:
            if current in visited:
                return Scope.SINGLETON
            visited.add(current)

            binding = self._effective_binding(current)
            if binding is None:
                return Scope.SINGLETON
            if binding.scope is Scope.REQUEST:
                return Scope.REQUEST

            for dep in self._direct_dependencies(binding):
                if check(dep) is Scope.REQUEST:
                    return Scope.REQUEST

            return binding.scope

        return check(token)

    def resolve(self, token: type[T]) -> T:
        return self._resolve(token, (), consumer=None)

    def _resolve(
        self,
        token: type[T],
        chain: tuple[type, ...],
        *,
        consumer: type | None = None,
    ) -> T:
        if token in self._instances:
            return self._instances[token]

        if token in self._overrides:
            replacement = self._overrides[token]
            if isinstance(replacement, Provider):
                return self._resolve_with_scope(token, replacement, chain)
            if isinstance(replacement, type):
                return self._resolve_with_scope(
                    token,
                    Provider(token=token, use_class=replacement),
                    chain,
                )
            self._instances[token] = replacement
            return replacement

        if token in self._contextual:
            return self._contextual[token](consumer)

        if token not in self._bindings:
            name = _format_token(token)
            if chain:
                path = " -> ".join([*(_format_token(t) for t in chain), name])
                raise ValueError(
                    f"Provider {name} is not registered (dependency chain: {path})"
                )
            raise ValueError(f"Provider {name} is not registered")

        return self._resolve_with_scope(token, self._bindings[token], chain)

    def _resolve_with_scope(
        self,
        token: type[T],
        binding: Provider,
        chain: tuple[type, ...],
    ) -> T:
        if binding.use_value is not _UNSET:
            self._instances[token] = binding.use_value
            return binding.use_value

        scope = self.effective_scope(token)

        if scope is Scope.REQUEST:
            scoped = self._scope_var.get()
            if scoped is None:
                raise RuntimeError(
                    f"Cannot resolve request-scoped provider {_format_token(token)} "
                    f"outside of a request scope. Use 'async with container.scope():'."
                )
            if token in scoped:
                return scoped[token]
            instance = self._build_binding(token, binding, chain)
            scoped[token] = instance
            return instance

        if scope is Scope.TRANSIENT:
            return self._build_binding(token, binding, chain)

        instance = self._build_binding(token, binding, chain)
        self._instances[token] = instance
        return instance

    def _build_binding(
        self,
        token: type[T],
        binding: Provider,
        chain: tuple[type, ...],
    ) -> T:
        if binding.use_factory is not None:
            return self._resolve_factory(token, binding.use_factory, chain)
        assert binding.use_class is not None
        return self._resolve_class(token, binding.use_class, chain)

    def _check_circular(self, token: type, chain: tuple[type, ...]) -> None:
        if token in chain:
            start = chain.index(token)
            cycle = " -> ".join(
                [*(_format_token(t) for t in chain[start:]), _format_token(token)]
            )
            raise ValueError(f"Circular dependency detected: {cycle}")

    def _resolve_class(
        self,
        token: type[T],
        impl: type[T],
        chain: tuple[type, ...],
    ) -> T:
        self._check_circular(token, chain)
        return self._create_instance(impl, (*chain, token))

    def _resolve_factory(
        self,
        token: type[T],
        factory: Callable[..., T],
        chain: tuple[type, ...],
    ) -> T:
        self._check_circular(token, chain)
        owner = getattr(factory, "__name__", token.__name__)
        dependencies = self._resolve_dependencies(
            factory,
            owner,
            skip_self=False,
            chain=(*chain, token),
        )
        return factory(**dependencies)

    def _create_instance(self, provider: type[T], chain: tuple[type, ...]) -> T:
        constructor = provider.__init__

        if constructor is object.__init__:
            return provider()

        dependencies = self._resolve_dependencies(
            constructor,
            provider.__name__,
            skip_self=True,
            chain=chain,
            consumer=provider,
        )
        return provider(**dependencies)

    def _resolve_dependencies(
        self,
        callable_obj: Callable[..., Any],
        owner_name: str,
        *,
        skip_self: bool,
        chain: tuple[type, ...],
        consumer: type | None = None,
    ) -> dict[str, Any]:
        signature = inspect.signature(callable_obj)
        hints = get_type_hints(callable_obj)

        dependencies: dict[str, Any] = {}

        for name, parameter in signature.parameters.items():
            if skip_self and name == "self":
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

            has_default = parameter.default is not inspect.Parameter.empty

            if name not in hints:
                if has_default:
                    continue
                raise TypeError(
                    f"Missing type annotation for '{name}' "
                    f"in {owner_name}"
                )

            dependency_type = _unwrap_optional(hints[name])

            if has_default and not self._is_registered(dependency_type):
                continue

            dependencies[name] = self._resolve(dependency_type, chain, consumer=consumer)

        return dependencies

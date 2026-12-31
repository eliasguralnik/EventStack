import ast
from pathlib import Path
from typing import Optional
import unittest

import eventstack.core as core_pkg
from eventstack import Container, Module, provide
from eventstack.testing import TestStack, expect


class CacheService:
    def __init__(self) -> None:
        self.name = "redis-cache"


class UsersRepo:
    pass


class ContainerDefaultsAndErrorsTests(unittest.TestCase):
    def test_primitive_and_unannotated_defaults_are_preserved(self) -> None:
        class UsersService:
            def __init__(
                self,
                repo: UsersRepo,
                timeout: int = 30,
                retries=3,
                label: str = "default",
            ) -> None:
                self.repo = repo
                self.timeout = timeout
                self.retries = retries
                self.label = label

        @Module(providers=[UsersRepo, UsersService])
        class AppModule:
            pass

        stack = TestStack(AppModule)
        service = stack.get(UsersService)

        expect(service.repo).instance_of(UsersRepo)
        expect(service.timeout).equal(30)
        expect(service.retries).equal(3)
        expect(service.label).equal("default")

    def test_optional_dependency_uses_default_when_unregistered(self) -> None:
        class UsersService:
            def __init__(
                self,
                repo: UsersRepo,
                cache: CacheService | None = None,
                alt_cache: Optional[CacheService] = None,
            ) -> None:
                self.repo = repo
                self.cache = cache
                self.alt_cache = alt_cache

        @Module(providers=[UsersRepo, UsersService])
        class AppModule:
            pass

        service = TestStack(AppModule).get(UsersService)
        expect(service.cache).is_none()
        expect(service.alt_cache).is_none()

    def test_optional_dependency_is_injected_when_registered(self) -> None:
        class UsersService:
            def __init__(
                self,
                repo: UsersRepo,
                cache: CacheService | None = None,
            ) -> None:
                self.repo = repo
                self.cache = cache

        @Module(providers=[UsersRepo, CacheService, UsersService])
        class AppModule:
            pass

        service = TestStack(AppModule).get(UsersService)
        expect(service.cache).instance_of(CacheService)
        expect(service.cache.name).equal("redis-cache")

    def test_factory_supports_default_parameters(self) -> None:
        class Client:
            def __init__(self, timeout: int) -> None:
                self.timeout = timeout

        def make_client(repo: UsersRepo, timeout: int = 15) -> Client:
            return Client(timeout=timeout)

        container = Container()
        container.register_provider(UsersRepo)
        container.register_provider(provide(Client, use_factory=make_client))

        expect(container.resolve(Client).timeout).equal(15)

    def test_missing_dependency_error_includes_full_chain(self) -> None:
        class StripeClient:
            pass

        class BillingService:
            def __init__(self, stripe: StripeClient) -> None:
                self.stripe = stripe

        class OrdersService:
            def __init__(self, billing: BillingService) -> None:
                self.billing = billing

        class OrdersController:
            def __init__(self, orders: OrdersService) -> None:
                self.orders = orders

        container = Container()
        container.register_provider(BillingService)
        container.register_provider(OrdersService)
        container.register_provider(OrdersController)

        with expect.raises(
            ValueError,
            "Provider StripeClient is not registered "
            "(dependency chain: OrdersController -> OrdersService -> BillingService -> StripeClient)",
        ):
            container.resolve(OrdersController)

    def test_circular_dependency_error_includes_full_cycle(self) -> None:
        class ServiceA:
            pass

        class ServiceB:
            pass

        class ServiceC:
            pass

        def make_a(b: ServiceB) -> ServiceA:
            return ServiceA()

        def make_b(c: ServiceC) -> ServiceB:
            return ServiceB()

        def make_c(a: ServiceA) -> ServiceC:
            return ServiceC()

        container = Container()
        container.register_factory(ServiceA, make_a)
        container.register_factory(ServiceB, make_b)
        container.register_factory(ServiceC, make_c)

        with expect.raises(
            ValueError,
            "Circular dependency detected: ServiceA -> ServiceB -> ServiceC -> ServiceA",
        ):
            container.resolve(ServiceA)

    def test_core_package_is_protocol_agnostic(self) -> None:
        forbidden = {"transports", "faststream", "websockets", "aiohttp", "grpc"}
        core_dir = Path(core_pkg.__file__).resolve().parent

        for path in core_dir.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        expect(forbidden).not_contains(top)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    parts = set(node.module.split("."))
                    expect(parts & forbidden).empty()

    def test_conflicting_duplicate_provider_raises_error(self) -> None:
        class Cache:
            pass

        class RedisCache(Cache):
            pass

        class MemoryCache(Cache):
            pass

        container = Container()
        container.register_class(Cache, RedisCache)
        # Re-registering the exact same binding is allowed (idempotent)
        container.register_class(Cache, RedisCache)

        with expect.raises(ValueError, "Duplicate provider registration for Cache"):
            container.register_class(Cache, MemoryCache)


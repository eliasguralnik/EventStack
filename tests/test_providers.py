from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Protocol
import unittest

from eventstack import Container, EventStack, EventStackConfig, Module, provide
from eventstack.api import Controller, Endpoint
from eventstack.lifecycle import OnStartup
from eventstack.testing import TestStack, expect


class StorageProtocol(Protocol):
    def save(self, key: str) -> str: ...


class AbstractCache(ABC):
    @abstractmethod
    def get(self, key: str) -> str: ...


@dataclass(frozen=True)
class AppSettings:
    prefix: str
    use_cloud: bool = False


class LocalStorage:
    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        self.started = False

    @OnStartup()
    async def boot(self) -> None:
        self.started = True

    def save(self, key: str) -> str:
        return f"local:{self.settings.prefix}:{key}"


class CloudStorage:
    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings

    def save(self, key: str) -> str:
        return f"cloud:{self.settings.prefix}:{key}"


class MemoryCache(AbstractCache):
    def __init__(self, namespace: str) -> None:
        self.namespace = namespace

    def get(self, key: str) -> str:
        return f"{self.namespace}:{key}"


class FilesService:
    def __init__(self, storage: StorageProtocol, cache: AbstractCache) -> None:
        self.storage = storage
        self.cache = cache

    def store(self, name: str) -> dict[str, str]:
        return {
            "saved": self.storage.save(name),
            "cached": self.cache.get(name),
        }


@Controller("files")
class FilesController:
    def __init__(self, service: FilesService) -> None:
        self.service = service

    @Endpoint("store")
    async def store(self, name: str) -> dict[str, str]:
        return self.service.store(name)


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_use_class_use_value_and_use_factory_in_module(self) -> None:
        factory_calls = 0

        def make_cache(settings: AppSettings) -> AbstractCache:
            nonlocal factory_calls
            factory_calls += 1
            return MemoryCache(namespace=f"ns-{settings.prefix}")

        settings = AppSettings(prefix="dev")

        @Module(
            providers=[
                provide(AppSettings, use_value=settings),
                provide(StorageProtocol, use_class=LocalStorage),
                provide(AbstractCache, use_factory=make_cache),
                FilesService,
            ],
            controllers=[FilesController],
        )
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            storage = stack.get(StorageProtocol)
            expect(storage).instance_of(LocalStorage)
            expect(storage.started).is_true()

            res = await stack.call(FilesController.store, name="photo.png")
            expect(res).ok({"saved": "local:dev:photo.png", "cached": "ns-dev:photo.png"})

            # Singleton caching: factory was called exactly once
            expect(stack.get(AbstractCache)).equal(stack.get(AbstractCache))
            expect(factory_calls).equal(1)

    async def test_conditional_use_class_and_factory_switching(self) -> None:
        for is_prod, expected_prefix in ((False, "local"), (True, "cloud")):
            @Module(
                providers=[
                    provide(AppSettings, use_value=AppSettings(prefix="app", use_cloud=is_prod)),
                    provide(StorageProtocol, use_class=CloudStorage if is_prod else LocalStorage),
                ],
            )
            class EnvModule:
                pass

            stack = TestStack(EnvModule)
            storage = stack.get(StorageProtocol)
            expect(storage.save("doc")).equal(f"{expected_prefix}:app:doc")

    async def test_overrides_work_on_custom_providers(self) -> None:
        @Module(
            providers=[
                provide(AppSettings, use_value=AppSettings(prefix="prod")),
                provide(StorageProtocol, use_class=CloudStorage),
                provide(AbstractCache, use_factory=lambda: MemoryCache("prod")),
                FilesService,
            ],
            controllers=[FilesController],
        )
        class ProdModule:
            pass

        stack = (
            TestStack(ProdModule)
            .mock(StorageProtocol, save="mocked-save")
            .use(AbstractCache, MemoryCache("test"))
        )

        res = await stack.call(FilesController.store, name="a.txt")
        expect(res).ok({"saved": "mocked-save", "cached": "test:a.txt"})
        expect(stack.get(StorageProtocol).save).called_with("a.txt")

    def test_use_value_supports_falsy_values(self) -> None:
        class FlagToken:
            pass

        class ZeroToken:
            pass

        class NoneToken:
            pass

        container = Container()
        container.register_provider(provide(FlagToken, use_value=False))
        container.register_provider(provide(ZeroToken, use_value=0))
        container.register_provider(provide(NoneToken, use_value=None))

        expect(container.resolve(FlagToken)).is_false()
        expect(container.resolve(ZeroToken)).equal(0)
        expect(container.resolve(NoneToken)).is_none()

    def test_circular_dependency_through_factory_is_detected(self) -> None:
        class TokenA:
            pass

        class TokenB:
            pass

        def make_a(b: TokenB) -> TokenA:
            return TokenA()

        def make_b(a: TokenA) -> TokenB:
            return TokenB()

        container = Container()
        container.register_factory(TokenA, make_a)
        container.register_factory(TokenB, make_b)

        with expect.raises(ValueError, "Circular dependency detected"):
            container.resolve(TokenA)

    def test_provide_validation_errors(self) -> None:
        class Dummy:
            pass

        async def async_factory() -> Dummy:
            return Dummy()

        with expect.raises(TypeError, "must be a type"):
            provide("not-a-type", use_value=1)  # type: ignore[arg-type]

        with expect.raises(ValueError, "Specify exactly one"):
            provide(Dummy)

        with expect.raises(ValueError, "Specify exactly one"):
            provide(Dummy, use_class=Dummy, use_value=Dummy())

        with expect.raises(TypeError, "use_class must be a class"):
            provide(Dummy, use_class=Dummy())  # type: ignore[arg-type]

        with expect.raises(TypeError, "use_factory must be callable"):
            provide(Dummy, use_factory=123)  # type: ignore[arg-type]

        with expect.raises(TypeError, "Async factories are not supported"):
            provide(Dummy, use_factory=async_factory)

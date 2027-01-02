---
title: Dependency Injection
description: Wire services cleanly using Python constructor type annotations, custom provide() bindings, Protocol/ABC tokens, and dependency overrides.
---

# Dependency Injection

<p class="es-lead">
  EventStack's DI container uses standard Python constructor type annotations — no special <code>@Injectable()</code> markers or property decorators required on your classes.
</p>

## Constructor Injection

Any class listed in `@Module(providers=[...])` or `@Module(controllers=[...])` (as well as `Guard` and `Middleware` classes) automatically receives its constructor dependencies based on `__init__` type hints:

```python
from eventstack import Controller, Endpoint, Logger, Module


class InventoryRepository:
    async def stock_for(self, sku: str) -> int:
        return 42


class InventoryService:
    def __init__(self, repo: InventoryRepository, logger: Logger) -> None:
        self.repo = repo
        self.logger = logger  # Automatically named "InventoryService"

    async def check(self, sku: str) -> dict[str, object]:
        qty = await self.repo.stock_for(sku)
        self.logger.info("Checked stock", sku=sku, quantity=qty)
        return {"sku": sku, "available": qty > 0, "quantity": qty}


@Controller("inventory")
class InventoryController:
    def __init__(self, inventory: InventoryService) -> None:
        self.inventory = inventory

    @Endpoint("check")
    async def check(self, sku: str) -> dict[str, object]:
        return await self.inventory.check(sku)


@Module(
    providers=[InventoryRepository, InventoryService],
    controllers=[InventoryController],
)
class InventoryModule:
    pass
```

### Default & Optional Dependencies

The container handles default parameter values and `Optional` unions naturally:

- **Primitive or unannotated defaults:** Parameters like `timeout: int = 30`, `label: str = "default"`, or `retries=3` keep their Python default values when their type is not registered as a provider.
- **Optional dependencies (`T | None = None` / `Optional[T] = None`):** If `T` **is** registered in the container, EventStack unwraps the union and injects `T`. If `T` is **not** registered, Python's default (`None`) is preserved cleanly!

```python
class UsersService:
    def __init__(
        self,
        repo: UsersRepo,
        cache: CacheService | None = None,  # Injected if registered, else None
        page_size: int = 25,                # Preserves default 25
    ) -> None:
        self.repo = repo
        self.cache = cache
        self.page_size = page_size
```

::: warning Unsupported Constructor Signatures
- Required parameters **without** a default value must carry a registered type annotation (otherwise `TypeError: Missing type annotation for '<param>' in <Class>` is raised).
- Positional-only parameters (`def __init__(self, repo: Repo, /):`) are rejected with a `TypeError`; use standard positional-or-keyword or keyword-only parameters.
:::

## Custom Providers with `provide()`

When you want to bind an abstract base class (`ABC`), a `typing.Protocol`, a prebuilt configuration object, or a dynamic factory function, use `provide()`:

```python
from eventstack import Scope, provide

provide(
    token: type[T],
    *,
    use_class: type[T] | None = None,
    use_value: Any = ...,
    use_factory: Callable[..., T] | None = None,
    scope: Scope = Scope.SINGLETON,
) -> Provider
```

You must specify **exactly one** of `use_class`, `use_value`, or `use_factory`.

### 1. `use_class` — Bind Protocols & Abstract Interfaces

Decouple business logic from concrete storage or gateway implementations by typing constructors against a `Protocol` or `ABC`:

```python
from dataclasses import dataclass
from typing import Protocol

from eventstack import Module, provide, stage


class StorageGateway(Protocol):
    async def upload(self, key: str, data: bytes) -> str: ...


class LocalDiskStorage:
    async def upload(self, key: str, data: bytes) -> str:
        return f"file:///tmp/{key}"


class S3Storage:
    async def upload(self, key: str, data: bytes) -> str:
        return f"s3://prod-bucket/{key}"


@Module(
    providers=[
        provide(
            StorageGateway,
            use_class=S3Storage if stage.has(stage.PROD) else LocalDiskStorage,
        ),
    ],
)
class StorageModule:
    pass
```

Classes registered via `use_class` enjoy full constructor DI and lifecycle hook registration (`@OnStartup`, `@OnShutdown`, `@Interval`, `@Cron`, `@HealthCheck`).

### 2. `use_value` — Inject Constants, Settings & Prebuilt Clients

Bind a token to a pre-constructed object (including falsy values like `False`, `0`, or `None`):

```python
from dataclasses import dataclass
from eventstack import Module, provide


@dataclass(frozen=True)
class BillingSettings:
    currency: str = "USD"
    tax_rate: float = 0.17


@Module(
    providers=[
        provide(BillingSettings, use_value=BillingSettings(currency="ILS")),
    ],
)
class BillingModule:
    pass
```

::: info `use_value` Scope Rule
Because `use_value` supplies an already-created object, it only supports `Scope.SINGLETON`. Passing `Scope.REQUEST` or `Scope.TRANSIENT` with `use_value` raises a `ValueError`.
:::

### 3. `use_factory` — Dynamic Construction with Injected Dependencies

Pass a synchronous callable whose type-annotated parameters are automatically resolved from the container:

```python
from abc import ABC, abstractmethod
from eventstack import Module, Scope, provide


class Cache(ABC):
    @abstractmethod
    def get(self, key: str) -> str | None: ...


def build_cache(settings: BillingSettings, timeout: int = 5) -> Cache:
    return MemoryCache(namespace=f"billing:{settings.currency}", timeout=timeout)


@Module(
    providers=[
        provide(BillingSettings, use_value=BillingSettings()),
        provide(Cache, use_factory=build_cache, scope=Scope.SINGLETON),
    ],
)
class CacheModule:
    pass
```

::: warning Synchronous Factories Only
`use_factory` functions must be synchronous (`def`, not `async def`). If your service needs asynchronous network initialization (such as opening a connection pool or warming a cache), return the service instance from a synchronous constructor/factory and perform the async initialization in an `@OnStartup()` method on the class.
:::

## Overriding Providers

You can swap any registered provider without touching module definitions — ideal for integration tests, local sandboxes, or feature flags.

### Application-Level Overrides

Pass `overrides={Token: replacement}` to `EventStack(...)`, where `replacement` can be an **instance**, a **replacement class** (which gets its own dependencies injected!), a **`provide(...)` definition**, or a **`unittest.mock` object**:

```python
app = EventStack(
    MainModule,
    config=config,
    overrides={
        StorageGateway: InMemoryStorage(),
        EmailService: FakeEmailService,  # Class override: DI resolves FakeEmailService.__init__!
    },
)
```

When an instance override replaces a provider, the original class is **never instantiated** and its `@OnStartup` / `@OnShutdown` hooks do **not** run. If you attempt to override a token that was never registered in the module graph, EventStack raises `ValueError: Cannot override unregistered provider: <Name>` to catch stale test mocks immediately.

### Direct `Container` API

For advanced framework extensions or standalone scripts, `Container` can also be used directly:

| Method | Description |
| --- | --- |
| `container.resolve(Token)` | Resolves and returns the instance bound to `Token`. |
| `container.has(Token)` | Returns `True` if `Token` is registered. |
| `container.register_provider(cls_or_provider)` | Registers a class or `provide(...)` definition (rejects conflicting duplicate bindings). |
| `container.register_class(Token, Impl, *, scope=...)` | Shorthand for `provide(Token, use_class=Impl, scope=scope)`. |
| `container.register_value(Token, value)` | Shorthand for `register_instance(Token, value)`. |
| `container.register_factory(Token, fn, *, scope=...)` | Shorthand for `provide(Token, use_factory=fn, scope=scope)`. |
| `container.register_contextual(Token, fn)` | Builds an instance per consuming class (`fn(consumer_cls)`), used internally for `Logger`. |
| `container.override(Token, replacement)` | Replaces an existing binding and invalidates any cached singleton instance. |
| `async with container.scope():` | Opens an isolated `Scope.REQUEST` context and runs `aclose()`/`close()` on exit. |

## Dependency Chain & Cycle Diagnostics

EventStack includes full dependency paths in every container error so you never have to guess why resolution failed:

- **Missing provider:**
  `ValueError: Provider StripeClient is not registered (dependency chain: OrdersController -> OrdersService -> BillingService -> StripeClient)`
- **Circular dependency (across classes or factories):**
  `ValueError: Circular dependency detected: ServiceA -> ServiceB -> ServiceC -> ServiceA`
- **Conflicting duplicate registration:**
  `ValueError: Duplicate provider registration for Cache` (re-registering the *exact* same binding is idempotent and allowed).

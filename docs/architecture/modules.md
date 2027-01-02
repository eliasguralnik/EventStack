---
title: Modules & Encapsulation
description: Organize your EventStack application into cohesive, encapsulated @Module boundaries with imports, exports, and global modules.
---

# Modules & Encapsulation

<p class="es-lead">
  Every EventStack application is a directed graph of <code>@Module</code> classes rooted at a single root module (typically <code>MainModule</code> or <code>AppModule</code>). Modules define clear ownership boundaries for services, repositories, and controllers.
</p>

## Defining a `@Module`

The `@Module` decorator attaches metadata describing a domain slice of your application:

```python
from eventstack import Module

from .controller import OrdersController
from .repository import OrdersRepository
from .service import OrdersService


@Module(
    imports=[AuthModule],
    providers=[OrdersRepository, OrdersService],
    controllers=[OrdersController],
    exports=[OrdersService],
    global_=False,
)
class OrdersModule:
    pass
```

### `@Module` Parameters

| Keyword Argument | Type | Default | Description |
| --- | --- | --- | --- |
| `imports` | `list[type] \| None` | `None` | Other `@Module` classes whose exported providers should be visible inside this module. |
| `providers` | `list[type \| Provider] \| None` | `None` | Service classes or custom `provide(...)` definitions registered in the DI container and owned by this module. |
| `controllers` | `list[type] \| None` | `None` | `@Controller` classes exposing `@Endpoint` RPC routes and/or `@Subscribe` broker handlers. |
| `exports` | `list[type \| Provider] \| None` | `None` | Controls encapsulation. When omitted (`None`), all providers in this module are public. When specified as a list, **only** listed tokens are visible to importing modules. |
| `global_` | `bool` | `False` | When `True`, exported providers become injectable across every module in the application without listing this module in `imports=[...]`. |

## Module Encapsulation Rules

EventStack supports **progressive encapsulation**: quick prototypes require zero boilerplate, while large multi-team codebases can enforce strict visibility boundaries at startup.

### 1. Open by Default (`exports=None`)

When you omit `exports`, all of the module's own `providers` (plus any public providers from its `imports`) are automatically exported to any module that imports it:

```python
@Module(providers=[UsersService])
class UsersModule:
    pass


@Module(imports=[UsersModule], controllers=[BillingController])
class BillingModule:
    # BillingController can inject UsersService
    pass
```

### 2. Strict Encapsulation (`exports=[...]`)

As soon as you pass an explicit `exports=[...]` list, **every unlisted provider in `providers` becomes private** to that module:

```python
class PasswordHasher:
    def hash(self, raw: str) -> str:
        return f"argon2:{raw}"


class AuthService:
    def __init__(self, hasher: PasswordHasher) -> None:
        self.hasher = hasher


@Module(
    providers=[PasswordHasher, AuthService],
    exports=[AuthService],  # PasswordHasher is now strictly private!
)
class AuthModule:
    pass
```

If `BillingService` inside `BillingModule` tries to inject `PasswordHasher`, EventStack aborts startup immediately with an explicit architectural error:

```text
ValueError: BillingService (in BillingModule) cannot inject private provider PasswordHasher from AuthModule. Export it in AuthModule to share it.
```

Likewise, if `BillingModule` tries to inject `AuthService` **without** importing `AuthModule`:

```text
ValueError: BillingService (in BillingModule) cannot inject AuthService from AuthModule. Import AuthModule in BillingModule or mark AuthModule with global_=True.
```

::: tip Fully Private Modules (`exports=[]`)
Pass `exports=[]` when a module owns background workers, `@Subscribe` consumers, or `@Cron` jobs whose internal services should never be injected anywhere else:

```python
@Module(providers=[ReconciliationWorker], exports=[])
class ReconciliationModule:
    pass
```
:::

### 3. Re-Exporting Imported Providers

A module can import another module and re-export a subset (or all) of its exported providers to create clean aggregator/shared modules:

```python
@Module(
    imports=[AuthModule, TelemetryModule],
    exports=[AuthService],  # Re-exports AuthService to consumers of CoreModule
)
class CoreModule:
    pass
```

Attempting to export a token that is neither provided nor imported by the module raises a `ValueError` at startup.

## Global Modules (`global_=True`)

Cross-cutting infrastructure modules — such as database pools, configuration objects, or authentication verifiers — often need to be available everywhere without repeating `imports=[DatabaseModule]` in twenty feature modules.

Mark the module with `global_=True` and import it once in your root `MainModule`:

```python
@Module(
    providers=[ConnectionPool, DatabaseClient],
    exports=[DatabaseClient],
    global_=True,
)
class DatabaseModule:
    pass


@Module(
    imports=[DatabaseModule, UsersModule, OrdersModule],
)
class MainModule:
    pass
```

::: info Private Providers Stay Private in Global Modules
`global_=True` only broadcasts the module's **exported** tokens. In the example above, `DatabaseClient` is injectable everywhere, while `ConnectionPool` remains strictly private to `DatabaseModule`!
:::

## How Module Loading Works Under the Hood

When `EventStack(MainModule, config)` (or `register_modules(root, container)`) runs:

1. **Framework Bootstrap:** Registers `Container`, contextual `Logger`, `ApiRouter`, `Dispatcher`, `LifecycleManager`, and `HealthRegistry` (plus `Events`, `WebSocketHub`, `Metrics`, `Publisher`, `GuardRegistry`, `MiddlewareRegistry`, `ThrottleRegistry`, and `ExceptionRegistry`).
2. **Depth-First DAG Traversal:** Visits `imports` recursively (deduplicating shared modules so diamonds in the import graph only initialize once), registers all `providers` and `controllers`, and records module export/visibility tables.
3. **Override Validation:** Validates any `overrides={...}` or `TestStack.use()` / `.mock()` tokens to guarantee you never accidentally mock an unregistered class.
4. **Static Visibility Audit:** Verifies every provider and controller dependency against `exports`, `imports`, and `global_` rules before instantiating user services.
5. **Eager Singleton Resolution & Hook Binding:** Resolves all `Scope.SINGLETON` providers and controllers up front (catching missing dependencies immediately), binds `@Publish`, `@OnStartup`, `@OnShutdown`, `@Interval`, `@Cron`, and `@HealthCheck` methods, and registers `Scope.REQUEST` controllers lazily per request/message scope.

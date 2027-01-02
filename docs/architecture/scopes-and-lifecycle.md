---
title: Scopes, Lifecycle & Cron
description: Manage provider lifetimes with SINGLETON, REQUEST, and TRANSIENT scopes, automatic aclose() cleanup, startup/shutdown hooks, intervals, and timezone-aware @Cron jobs.
---

# Scopes, Lifecycle & Cron

<p class="es-lead">
  Control how long service instances live, guarantee deterministic cleanup of per-request resources, and orchestrate startup hooks, recurring intervals, and 5-field cron schedules with zero external dependencies.
</p>

## Dependency Injection Scopes (`Scope`)

Every provider bound via `provide(..., scope=...)` uses one of three lifetimes from `eventstack.Scope`:

| Scope | Value | Lifetime & Caching Behavior |
| --- | --- | --- |
| `Scope.SINGLETON` | `"singleton"` | **Default.** Instantiated once at startup and shared across all requests, subscriptions, and background jobs. Eligible for `@OnStartup`, `@OnShutdown`, `@Interval`, `@Cron`, and `@HealthCheck`. |
| `Scope.REQUEST` | `"request"` | Instantiated once **per isolated request/subscription scope** (`ContextVar`-backed), shared by every consumer within that same request, and automatically closed when the request exits. |
| `Scope.TRANSIENT` | `"transient"` | Creates a brand-new instance every time the token is injected or resolved. |

### Automatic Request-Scope Propagation

Suppose `DbSession` is registered with `Scope.REQUEST`, `OrdersService` is registered with the default `Scope.SINGLETON`, and `OrdersController` injects both `OrdersService` and `DbSession`.

If `OrdersService` stayed a singleton, it would capture a single stale `DbSession` forever! To prevent this bug automatically, `Container.effective_scope(token)` inspects the dependency graph and **propagates `Scope.REQUEST` upward** to every provider and controller that transitively depends on a request-scoped provider:

```python
from eventstack import Controller, Endpoint, Module, Scope, Subscribe, provide


class DbSession:
    def __init__(self) -> None:
        self.in_transaction = True

    async def aclose(self) -> None:
        # Automatically awaited at the end of every RPC call or @Subscribe message!
        self.in_transaction = False


class OrdersService:
    # Automatically promoted to Scope.REQUEST because it depends on DbSession
    def __init__(self, db: DbSession) -> None:
        self.db = db


@Controller("orders")
class OrdersController:
    # Also promoted to Scope.REQUEST: OrdersController.db is OrdersService.db!
    def __init__(self, service: OrdersService, db: DbSession) -> None:
        self.service = service
        self.db = db

    @Endpoint("create")
    async def create(self, item: str) -> dict[str, object]:
        assert self.db is self.service.db  # Always True within the same request!
        return {"item": item}

    @Subscribe("orders/imported")
    async def on_import(self, item: str) -> None:
        # @Subscribe handlers also open an isolated Scope.REQUEST per message!
        ...


@Module(
    providers=[
        provide(DbSession, use_class=DbSession, scope=Scope.REQUEST),
        OrdersService,
    ],
    controllers=[OrdersController],
)
class OrdersModule:
    pass
```

### Automatic Resource Cleanup (`aclose` / `close`)

Whenever a request scope exits — whether after an RPC `@Endpoint`, a broker `@Subscribe` message, an SSE/WebSocket guard check, or a manual `async with container.scope():` block — the container tears down all request-scoped instances created during that scope in **reverse creation order (LIFO)**:

1. If the instance defines a callable `aclose()`, it is called (and awaited if awaitable).
2. Otherwise, if the instance defines a callable `close()`, it is called (and awaited if awaitable).
3. Even if one resource's `aclose()` raises an exception, **every remaining scoped resource is still guaranteed to close**, and the first cleanup exception is re-raised afterward.

### Manual Scopes in Background Workers

Resolving a `Scope.REQUEST` provider outside an active scope raises a `RuntimeError`. In `@Cron`, `@Interval`, or standalone scripts, open an explicit scope using `async with container.scope():`:

```python
from eventstack import Container, Cron


class NightlyBillingJob:
    def __init__(self, container: Container) -> None:
        self.container = container

    @Cron("0 2 * * *", tz="UTC")
    async def run(self) -> None:
        async with self.container.scope():
            orders = self.container.resolve(OrdersService)
            await orders.settle_pending()
        # DbSession.aclose() has already completed here
```

---

## Application Lifecycle Hooks

Decorate **parameterless `async def` methods** on any `Scope.SINGLETON` provider with `@OnStartup()` or `@OnShutdown()`:

```python
from eventstack import OnShutdown, OnStartup


class DatabasePool:
    @OnStartup()
    async def connect(self) -> None:
        self.pool = await create_async_pool(...)

    @OnShutdown()
    async def disconnect(self) -> None:
        await self.pool.close()
```

### Execution Order & Guarantees

When `EventStack.run()` (or `async with app.lifespan():`) executes:
1. All configured `transports` open in registration order (`AsyncExitStack`). If a later transport fails to connect, any already-opened transports are stopped cleanly.
2. `@OnStartup()` hooks execute sequentially in module registration order.
3. `@Interval(...)` and `@Cron(...)` background `asyncio.Task`s start, and `HealthRegistry` marks the application **ready** (`GET /ready` transitions from `503` to `200`).
4. On `SIGINT`, `SIGTERM`, or context exit:
   - `HealthRegistry` immediately transitions `is_ready` to `False`.
   - All running `@Interval` and `@Cron` tasks are cancelled and awaited.
   - `@OnShutdown()` hooks run in **reverse registration order (LIFO)**. Exceptions in one shutdown hook are logged and never prevent remaining shutdown hooks from executing.
   - All transports close gracefully (honoring `Server.shutdown_timeout`, default `10.0s`).

::: warning Async & Parameterless Constraint
Lifecycle and scheduler methods (`@OnStartup`, `@OnShutdown`, `@Interval`, `@Cron`) **must** be `async def` methods with **no parameters** other than `self`. Decorating a synchronous method or a method accepting arguments raises a `TypeError` during module registration.
:::

---

## Recurring Intervals (`@Interval`)

Schedule an async method to run repeatedly every `seconds` seconds:

```python
from eventstack import Interval


class MetricsFlusher:
    @Interval(30.0, immediate=True)
    async def flush_snapshots(self) -> None:
        ...
```

| Parameter | Type | Default | Description |
| --- | --- | --- | --- |
| `seconds` | `float` | *Required* | Finite positive number (`> 0`) of seconds to sleep between runs. |
| `immediate` | `bool` | `False` | When `False`, waits `seconds` before the first run. When `True`, executes immediately on startup before sleeping. |

Unhandled exceptions inside an `@Interval` task are logged via `Logger("Lifecycle").exception(...)` without crashing the loop; the scheduler continues firing on subsequent intervals until application shutdown.

---

## Scheduled Cron Jobs (`@Cron`)

EventStack includes a **zero-dependency 5-field Vixie cron parser and scheduler** supporting ranges, steps, lists, presets, and IANA timezones via Python's standard `zoneinfo`.

```python
from datetime import timezone
from eventstack import Cron


class MaintenanceService:
    # Every 15 minutes in system local time
    @Cron("*/15 * * * *")
    async def sync_exchange_rates(self) -> None:
        ...

    # Weekdays (Mon–Fri) at 09:30 Asia/Jerusalem time
    @Cron("30 9 * * 1-5", tz="Asia/Jerusalem")
    async def send_morning_digest(self) -> None:
        ...

    # Midnight UTC every day using a preset
    @Cron("@daily", tz=timezone.utc)
    async def prune_expired_sessions(self) -> None:
        ...
```

### 5-Field Cron Syntax

```text
┌───────────── minute (0 - 59)
│ ┌───────────── hour (0 - 23)
│ │ ┌───────────── day of month (1 - 31)
│ │ │ ┌───────────── month (1 - 12)
│ │ │ │ ┌───────────── day of week (0 - 6 or 7; both 0 and 7 represent Sunday)
│ │ │ │ │
* * * * *
```

Supported operators in every field:
- `*` — Every valid value in the field's range.
- `a-b` — Inclusive range (e.g., `1-5` for Monday through Friday).
- `*/n` or `a-b/n` — Step increment `n > 0` (e.g., `*/15` -> `0, 15, 30, 45`).
- `a,b,c` — Comma-separated list of values, ranges, or stepped ranges (e.g., `0,30 8-18 * * 1-5`).

::: info Day-of-Month + Day-of-Week Semantics
Following standard Vixie cron behavior: if **either** day-of-month or day-of-week is `*`, the restricted field controls matching. If **both** day-of-month and day-of-week are restricted (not `*`), the job runs when **either** field matches (`OR`).
:::

### Built-In Presets

| Preset | Expanded 5-Field Expression | Schedule |
| --- | --- | --- |
| `@hourly` | `0 * * * *` | Top of every hour (`XX:00`) |
| `@daily` / `@midnight` | `0 0 * * *` | Every day at `00:00` |
| `@weekly` | `0 0 * * 0` | Every Sunday at `00:00` |
| `@monthly` | `0 0 1 * *` | 1st day of every month at `00:00` |
| `@yearly` / `@annually` | `0 0 1 1 *` | January 1st at `00:00` |

### Timezones & Programmatic Schedule Testing

- Pass `tz="UTC"`, any IANA timezone string (such as `"Asia/Jerusalem"`, `"Europe/Berlin"`, `"America/New_York"`), a `datetime.tzinfo` object, or `None` (system local time).
- Invalid cron expressions fail **immediately at decoration/import time** with a clear `ValueError`.
- You can also unit-test cron expressions directly using `CronSchedule.parse()` from `eventstack.lifecycle`:

```python
from datetime import datetime, timezone
from eventstack.lifecycle import CronSchedule

schedule = CronSchedule.parse("30 9 * * 1-5")
after = datetime(2027, 1, 1, 10, 0, tzinfo=timezone.utc)  # Friday 10:00
next_dt = schedule.next_run(after)
# datetime(2027, 1, 4, 9, 30, tzinfo=datetime.timezone.utc) (Monday 09:30)
```

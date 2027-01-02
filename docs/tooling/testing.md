---
title: Testing with TestStack
description: Write fast, zero-network unit and integration tests using TestStack (EventStack.test), .use(), .mock(), .call(), .emit(), @describe, @should, and expect().
---

# Testing with TestStack

<p class="es-lead">
  <code>eventstack.testing</code> runs your entire module graph, DI scopes, middleware, guards, roles, rate limits, DTO validation, exception mappers, lifecycle hooks, and broker subscriptions <strong>in-process</strong> — in milliseconds, with zero open sockets or external broker containers.
</p>

## Creating a `TestStack`

Construct a harness directly via `TestStack(RootModule, config=None)` or `EventStack.test(RootModule, config=None)`:

```python
from eventstack import EventStack
from eventstack.testing import TestStack

# Both are identical; if config is omitted, TestStack configures an in-memory
# default broker (`EventStackConfig(transports={"default": MQTT()})`) automatically!
stack = TestStack(AppModule)
stack = EventStack.test(AppModule, config=custom_config)
```

### Overriding & Mocking Providers (`.use()` & `.mock()`)

Chain `.use()` and `.mock()` **before** resolving providers or calling endpoints:

- **`stack.use(Token, replacement)`:** Replaces `Token` with an instance, a fake class (whose own `__init__` dependencies are still resolved from the container!), or a `provide(...)` binding.
- **`stack.mock(Token, **method_returns)`:** Replaces `Token` with `unittest.mock.create_autospec(Token, instance=True)` — automatically creating `AsyncMock`s for `async def` methods and `MagicMock`s for sync methods, while pre-configuring return values!

```python
stack = (
    TestStack(AppModule)
    .use(StorageGateway, InMemoryStorage())
    .mock(
        EmailService,
        format_address="ada@test.local",  # Sync method return value
        send="queued-id-1",               # Async method return value (awaited automatically!)
    )
)
```

::: warning Immutability & Strict Token Checking
- Once `stack.app` is built (on your first `.get()`, `.call()`, `.emit()`, or `async with stack:`), calling `.use()` or `.mock()` raises `RuntimeError: Cannot modify overrides after TestStack has been built`.
- Mocking or overriding a class that is not registered in the module graph raises `ValueError: Cannot override unregistered provider: <Name>`, preventing stale mocks from giving false confidence.
:::

### Running Lifecycle Hooks (`async with stack:`)

Entering `async with stack:` runs all `@OnStartup()` hooks (and starts `@Interval`/`@Cron` tasks + flips `HealthRegistry` to ready), and exiting runs `@OnShutdown()` hooks — **without** starting real HTTP, WebSocket, gRPC, or broker network listeners, even if `config` defines them!

```python
async with TestStack(AppModule, config=prod_config).mock(EmailService) as stack:
    ok, readiness = await stack.ready()
    assert ok is True
# @OnShutdown() hooks have completed here
```

## Calling Endpoints, Emitting Events & Inspecting State

### `TestStack` Methods Reference

| Method / Property | Return Type | Description |
| --- | --- | --- |
| `stack.get(Token)` | `T` | Resolves any registered provider or controller from `stack.container`. |
| `await stack.call(Controller.method, *args, **kwargs)` | `ApiResponse` | Type-checked RPC call binding `*args`/`**kwargs` against the method signature and dispatching through the full `Dispatcher` pipeline. |
| `await stack.call("prefix.name", payload_dict=None, **kwargs)` | `ApiResponse` | String-based RPC dispatch (merges optional positional `dict` with `**kwargs`). |
| `await stack.emit(topic, payload=None, *, broker=None, **kwargs)` | `list[Any]` | Simulates an incoming broker message across matching `@Subscribe` handlers (with real DTO validation, retries, replies, and DLQ capture). |
| `stack.published` | `list[PublishedMessage]` | Copy of all messages recorded by `@Publish`, `Publisher.publish()`, `@Subscribe(reply=...)`, and DLQ routing (`PublishedMessage(topic, payload, broker)`). |
| `stack.clear_published()` | `None` | Clears recorded messages between assertions. |
| `stack.health()` | `dict[str, Any]` | Liveness payload (equivalent to `GET /health`). |
| `await stack.ready()` | `tuple[bool, dict]` | Executes all `@HealthCheck` methods (equivalent to `GET /ready`). |
| `stack.metrics()` | `str` | Renders Prometheus `0.0.4` text metrics (equivalent to `GET /metrics`). |
| `stack.schema()` | `dict[str, Any]` | Returns auto-generated JSON-Schema manifest (equivalent to `GET /schema`). |

### Passing Request Headers in `stack.call(...)`

Pass `headers={"Authorization": "Bearer ..."}` to `stack.call(...)` to test guards, `@Roles`, `X-Forwarded-For` throttling, and `X-Request-Id` propagation:

```python
# Works with both typed method references and action strings!
res = await stack.call(
    UsersController.me,
    headers={"Authorization": "Bearer admin-token"},
)
```

*(Note: if your endpoint method itself literally declares a payload parameter named `headers`, `TestStack` detects it via `inspect.signature` and treats `headers=` as payload data rather than request headers.)*

---

## Declarative Specs (`@describe` & `@should`)

Write expressive, zero-boilerplate async or sync specifications with `@describe` and `@should`, and run them via `eventstack start test` (or `run_tests("tests")` / `run_spec_module(mod)`):

```python [tests/test_orders.py]
from eventstack.testing import TestStack, describe, expect, should

from main_module import MainModule
from modules.orders.controller import OrdersController
from modules.orders.service import PaymentGateway


@describe("OrdersModule")
class OrdersSpec:
    async def setup(self) -> None:
        # Fresh OrdersSpec instance + setup() runs before EVERY @should method!
        self.stack = TestStack(MainModule).mock(
            PaymentGateway,
            capture={"tx_id": "tx_100"},
        )
        await self.stack.__aenter__()

    async def teardown(self) -> None:
        # Guaranteed to run after every @should method, even on assertion failure
        await self.stack.__aexit__(None, None, None)

    @should("create an order and publish orders/created")
    async def create_order(self) -> None:
        res = await self.stack.call(
            OrdersController.create,
            sku="BOOK-1",
            quantity=2,
            headers={"Authorization": "Bearer user-tok"},
        )
        expect(res).ok()
        expect(res.data).matches({"sku": "BOOK-1", "quantity": 2})
        expect(self.stack).published("orders/created")
        expect(self.stack.get(PaymentGateway).capture).called_with("BOOK-1", 2)

    @should("reject invalid quantities with 400 BAD_REQUEST")
    async def reject_zero_quantity(self) -> None:
        res = await self.stack.call(
            OrdersController.create,
            sku="BOOK-1",
            quantity=0,
            headers={"Authorization": "Bearer user-tok"},
        )
        expect(res).error("Validation failed", status=400, code="BAD_REQUEST")
        expect(self.stack).not_published("orders/created")


@should("also support standalone @should test functions")
async def standalone_health_check() -> None:
    stack = TestStack(MainModule)
    expect(stack.health()["status"]).equal("ok")
```

::: tip Coexists Seamlessly with `unittest`
`eventstack start test` discovers `test*.py` files recursively under `tests/` and runs **both** `@describe`/`@should` specs and standard `unittest.TestCase` / `unittest.IsolatedAsyncioTestCase` classes in the same test run. You can also run `python -m unittest discover -s tests` with `pytest` or standard `unittest` runners whenever using `TestCase` classes.
:::

---

## Fluent Assertions (`expect`)

`expect(target)` dispatches on the target type to return a chainable, richly typed expectation helper:

### 1. `expect(api_response)` (`ResponseExpectation`)

| Matcher | Description |
| --- | --- |
| `.ok(data=...)` | Asserts `response.success is True`. If `data` is supplied, also asserts `response.data == data`. |
| `.error(message=..., *, status=None, code=None)` | Asserts `response.success is False`, optionally checking exact `error` message, `status` (`401`, `429`, etc.), and `code` (`"UNAUTHORIZED"`, etc.). |

### 2. `expect(test_stack)` (`StackExpectation`)

| Matcher | Description |
| --- | --- |
| `.published(topic, payload=..., *, broker=None)` | Asserts at least one message matching `topic` (and optional `payload` and `broker` name) was published. |
| `.not_published(topic, *, broker=None)` | Asserts no message was published to `topic` (optionally scoped to `broker`). |

### 3. `expect(mock_method)` (`MockExpectation`)

| Matcher | Description |
| --- | --- |
| `.called(times=None)` | Asserts the mock was called at least once (or exactly `times` times when an `int` is passed). |
| `.not_called()` | Asserts `mock.call_count == 0`. |
| `.called_with(*args, **kwargs)` | Asserts `call(*args, **kwargs)` is present in `mock.call_args_list`. |

### 4. `expect(value)` (`ValueExpectation`) & `expect.raises(...)`

| Matcher | Description |
| --- | --- |
| `.equal(x)` / `.not_equal(x)` | Value equality (`==` / `!=`). |
| `.is_true()` / `.is_false()` | Strict identity check (`is True` / `is False`). |
| `.is_none()` / `.not_none()` | Strict `None` check (`is None` / `is not None`). |
| `.contains(item)` / `.not_contains(item)` | Membership check (`in` / `not in`). |
| `.length(n)` / `.empty()` / `.not_empty()` | Collection/string length checks (`len(v) == n`, `== 0`, `!= 0`). |
| `.matches(subset_dict)` | Asserts `value` is a `dict` containing every key/value pair in `subset_dict`. |
| `.gt(x)` / `.gte(x)` / `.lt(x)` / `.lte(x)` | Numeric/comparable ordering (`>`, `>=`, `<`, `<=`). |
| `.instance_of(cls_or_tuple)` | `isinstance(value, cls_or_tuple)`. |
| `with expect.raises(ExcType, match="substr") as ctx:` | Asserts sync or `await`ed code inside the `with` block raises `ExcType` (with optional substring match on `str(exc)`); captured exception is stored on `ctx.value`. |

---
title: Middleware Pipeline
description: Wrap RPC endpoint execution in an async onion pipeline with Middleware and @UseMiddleware for caching, context enrichment, and telemetry.
---

# Middleware Pipeline

<p class="es-lead">
  While Guards return a boolean yes/no authorization decision, <code>Middleware</code> wraps the entire request lifecycle in an <strong>onion pipeline</strong> — running logic both <em>before</em> and <em>after</em> guards, throttling, DTO validation, and the endpoint handler.
</p>

## Request Execution Order

Every RPC dispatch executes inside an isolated `Scope.REQUEST` container scope in this exact order:

```text
Incoming ApiRequest
  │
  ├─► Global Middleware (before `await next()`)
  │     └─► Controller @UseMiddleware (before `await next()`)
  │           └─► Endpoint @UseMiddleware (before `await next()`)
  │                 ├─► 1. Guards & @Roles (Global -> Controller -> Endpoint)
  │                 ├─► 2. @Throttle Sliding-Window Check
  │                 ├─► 3. DTO & Parameter Validation
  │                 └─► 4. @Endpoint Handler Execution
  │           ◄─┘ Endpoint @UseMiddleware (after `await next()`)
  │     ◄─┘ Controller @UseMiddleware (after `await next()`)
  ◄─┘ Global Middleware (after `await next()`)
  │
Outgoing ApiResponse (+ X-Request-Id & X-RateLimit-* headers)
```

Notice two powerful consequences of this design:
1. **Middleware runs before Guards:** A middleware can resolve a tenant header or load session metadata into `ctx.state["tenant"]` so downstream `Guard`s can authorize against it.
2. **Middleware can inspect, transform, or short-circuit responses:** Returning a cached value without calling `await next()` skips guards, validation, and the handler completely; transforming the return value of `await next()` wraps `ApiResponse.data`.

## Writing & Attaching `Middleware`

Subclass `Middleware` and implement `async def handle(self, ctx: RequestContext, next: NextFn) -> Any`:

```python
import time
from eventstack import (
    Controller,
    Endpoint,
    EventStackConfig,
    Logger,
    Middleware,
    Module,
    RequestContext,
    UseMiddleware,
)


class TenantMiddleware(Middleware):
    async def handle(self, ctx: RequestContext, next):
        ctx.state["tenant"] = ctx.headers.get("x-tenant", "public")
        return await next()


class AuditTimingMiddleware(Middleware):
    def __init__(self, logger: Logger) -> None:
        self.logger = logger

    async def handle(self, ctx: RequestContext, next):
        start = time.perf_counter()
        failed = False
        try:
            return await next()
        except Exception:
            failed = True
            raise
        finally:
            elapsed_ms = round((time.perf_counter() - start) * 1000, 1)
            self.logger.info(
                "Audit trail",
                action=ctx.action,
                tenant=ctx.state.get("tenant"),
                failed=failed,
                elapsed_ms=elapsed_ms,
            )
```

Attach middleware at any of the three scopes:

```python
# 1) Global middleware (runs on every endpoint, including @Public() routes)
config = EventStackConfig(
    middleware=[TenantMiddleware],
)


# 2) Controller-level & 3) Endpoint-level middleware
@Controller("catalog")
@UseMiddleware(AuditTimingMiddleware)
class CatalogController:
    @Endpoint("get")
    @UseMiddleware(ResponseCacheMiddleware)
    async def get_product(self, sku: str) -> dict[str, object]:
        return {"sku": sku, "price": 49.0}
```

## Short-Circuiting & Response Caching Example

Because `Middleware` supports full constructor DI, injecting a cache provider lets you short-circuit hot read endpoints cleanly:

```python
from eventstack import Middleware, RequestContext


class CacheStore:
    def __init__(self) -> None:
        self._entries: dict[str, object] = {}

    def get(self, key: str) -> object | None:
        return self._entries.get(key)

    def set(self, key: str, value: object) -> None:
        self._entries[key] = value


class ResponseCacheMiddleware(Middleware):
    def __init__(self, cache: CacheStore) -> None:
        self.cache = cache

    async def handle(self, ctx: RequestContext, next):
        cache_key = f"{ctx.action}:{ctx.data.get('sku')}"
        cached = self.cache.get(cache_key)
        if cached is not None:
            return cached  # Short-circuits pipeline -> 200 ApiResponse(data=cached)

        result = await next()
        self.cache.set(cache_key, result)
        return result
```

::: warning Security Note When Caching in Middleware
Because middleware executes **before** guards, never return a cached response before calling `await next()` on endpoints that require per-user authorization unless your cache key includes the verified user/tenant identity or the endpoint is public!
:::

## Sharing Request-Scoped State with Controllers

Because `Dispatcher` opens `async with self.container.scope():` **outside** `middleware.execute(...)`, any `Scope.REQUEST` provider injected into a `Middleware`, a `Guard`, and a `@Controller` within the same request resolves to the **exact same instance** — and is automatically closed via `aclose()` / `close()` once the outermost middleware finishes.

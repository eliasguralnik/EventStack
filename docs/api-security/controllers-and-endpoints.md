---
title: Controllers & Endpoints
description: Define @Controller and @Endpoint RPC actions, filter endpoints by transport, inspect RequestContext and case-insensitive Headers, and propagate X-Request-Id.
---

# Controllers & Endpoints

<p class="es-lead">
  Controllers group related RPC actions (<code>@Endpoint</code>) and broker consumers (<code>@Subscribe</code>) under a logical domain prefix, remaining completely independent of the underlying network transport.
</p>

## Defining a `@Controller` and `@Endpoint`

Import `Controller` and `Endpoint` directly from `eventstack` (or `eventstack.api`):

```python
from eventstack import Controller, Endpoint, Module, RequestContext


@Controller("orders")
class OrdersController:
    def __init__(self, service: OrdersService) -> None:
        self.service = service

    @Endpoint("get")
    async def get_order(self, order_id: str, ctx: RequestContext) -> dict[str, object]:
        """Fetch a single order by ID."""
        return await self.service.find_one(order_id, caller=ctx.user)

    @Endpoint("cancel")
    async def cancel_order(self, order_id: str, reason: str = "customer_request") -> dict[str, str]:
        return await self.service.cancel(order_id, reason=reason)
```

- **Action Naming:** `@Controller("orders")` combined with `@Endpoint("get")` registers the RPC action **`"orders.get"`**.
- **Duplicate Protection:** Registering two endpoints with the same `"prefix.name"` action across any modules raises `ValueError: Duplicate endpoint: orders.get` at startup.
- **Docstring Introspection:** The endpoint method's docstring (`"""Fetch a single order by ID."""`) is automatically extracted into `GET /schema`, `eventstack schema`, and **EventStack Studio**.

## Transport Filtering (`transport=`)

By default, every `@Endpoint` is reachable across **all** configured RPC server transports (`HTTP`, `WebSocket`, and `GRPC`).

When an action should only be exposed on a specific listener or protocol, pass `transport=` to `@Endpoint`:

```python
from eventstack import Controller, Endpoint, EventStackConfig, GRPC, HTTP, WebSocket


@Controller("internal")
class InternalController:
    # 1) Available on EVERY configured server transport (default)
    @Endpoint("ping")
    async def ping(self) -> str:
        return "pong"

    # 2) Restricted by transport CLASS: available on any WebSocket transport
    @Endpoint("subscribe_room", transport=WebSocket)
    async def subscribe_room(self, room: str, ctx: RequestContext) -> dict[str, str]:
        return {"joined": room}

    # 3) Restricted by transport NAME: ONLY available on the "admin_api" listener!
    @Endpoint("reindex", transport="admin_api")
    async def reindex(self) -> dict[str, bool]:
        return {"reindexed": True}


config = EventStackConfig(
    transports={
        "public_api": HTTP(host="0.0.0.0", port=8000),
        "admin_api": HTTP(host="127.0.0.1", port=8001),  # Loopback-only admin port
        "ws": WebSocket(port=8765),
        "grpc": GRPC(port=50051),
    }
)
```

If a client invokes `"internal.reindex"` on `"public_api"` or `"ws"`, the router resolves `None` and returns a clean `404 NOT_FOUND` (`"Endpoint not found"`), never revealing that the endpoint exists on another transport.

## Wire Protocol: `ApiRequest` & `ApiResponse`

All RPC transports (`HTTP POST /rpc`, `WebSocket` text frames, `GRPC eventstack.Dispatcher/Call`, and `TestStack.call()`) exchange the same canonical JSON envelope defined in `eventstack.api`:

### `ApiRequest`

```json
{
  "id": "req-42",
  "action": "orders.get",
  "data": {
    "order_id": "ord_991"
  },
  "headers": {
    "x-client-version": "1.4.0"
  }
}
```

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `id` | `str` | *Required* | Client-supplied correlation identifier echoed back in `ApiResponse.id`. |
| `action` | `str` | *Required* | Dot-qualified route name (`"<controller_prefix>.<endpoint_name>"`). |
| `data` | `dict[str, Any]` | `{}` | JSON object validated against the endpoint's DTO or parameter type annotations. |
| `headers` | `dict[str, str]` | `{}` | Payload-level metadata headers (merged with transport headers such as HTTP headers or gRPC invocation metadata, with transport headers taking precedence). |

### `ApiResponse`

::: code-group

```json [Success (200)]
{
  "id": "req-42",
  "success": true,
  "data": {
    "id": "ord_991",
    "status": "paid"
  },
  "error": null,
  "status": null,
  "code": null,
  "details": null
}
```

```json [Error (4xx / 5xx)]
{
  "id": "req-42",
  "success": false,
  "data": null,
  "error": "Validation failed",
  "status": 400,
  "code": "BAD_REQUEST",
  "details": [
    {
      "field": "order_id",
      "message": "Field required"
    }
  ]
}
```

:::

## `RequestContext` & `Headers`

Any `@Endpoint` can access request metadata simply by adding a parameter annotated as `RequestContext` alongside its DTO or typed payload arguments. EventStack injects `RequestContext` automatically and **excludes** it from your endpoint's JSON input schema!

```python
from eventstack import Controller, Endpoint, RequestContext


@Controller("profile")
class ProfileController:
    @Endpoint("whoami")
    async def whoami(self, ctx: RequestContext) -> dict[str, object]:
        user_agent = ctx.headers.get("User-Agent", "unknown")  # Case-insensitive!
        return {
            "request_id": ctx.request_id,
            "transport": ctx.transport,
            "user": ctx.user,
            "user_agent": user_agent,
        }
```

::: tip Accessing `RequestContext` Deep in Services
`RequestContext` is also registered as a contextual provider in the DI container and exposed via `get_request_context()` from `eventstack.guards`, so helper functions or request-scoped services can read the active context during a request without threading `ctx` through every method call.
:::

### `RequestContext` Attributes

| Attribute | Type | Description |
| --- | --- | --- |
| `action` | `str` | Target action string (e.g., `"profile.whoami"`, `"sse.events"`, `"ws.connect"`). |
| `request_id` | `str` | Active correlation ID (`X-Request-Id` header if provided, else non-empty `request.id`). |
| `transport` | `str` | Configured transport name (e.g., `"api"`, `"ws"`), `"studio"`, `"test"`, or `"internal"`. |
| `headers` | `Headers` | Case-insensitive read-only mapping (`ctx.headers["authorization"] == ctx.headers["Authorization"]`, `.get(key, default)`, `.to_dict()`, `key in ctx.headers`). |
| `data` | `dict[str, Any]` | Raw unvalidated request payload dictionary. |
| `user` | `Any` | Authenticated principal populated by an auth `Guard` (or Studio role cookie), `None` by default. |
| `roles` | `tuple[str, ...]` | Effective `@Roles(...)` tuple required for this route (`()` if unrestricted or `@Public()`). |
| `state` | `dict[str, Any]` | Mutable per-request dictionary for sharing values between middleware, guards, transports, and handlers (e.g., `ctx.state["remote"]` on HTTP or `ctx.state["ws"]` on WebSocket). |

## End-to-End `X-Request-Id` Correlation

Every RPC dispatch automatically establishes a correlation ID across logs, `RequestContext`, and HTTP response headers:

1. If the incoming request includes an `X-Request-Id` header, EventStack adopts that exact value.
2. Otherwise, it falls back to `ApiRequest.id` (or generates an 8-character hex ID).
3. Inside the request, `ctx.request_id` and `Logger.get_request()` both return that ID, tagging every structured log entry automatically (`[gw-trace-99]`).
4. On `HTTP`, the `Dispatcher` writes `X-Request-Id: <id>` back onto the outgoing HTTP response headers — even on `4xx` / `5xx` error responses.

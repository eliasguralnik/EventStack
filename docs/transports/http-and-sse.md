---
title: HTTP RPC & Server-Sent Events
description: Expose JSON-RPC endpoints, health/metrics routes, and multi-channel Server-Sent Events (SSE) streams with backpressure protection and sse_guards.
---

# HTTP RPC & Server-Sent Events

<p class="es-lead">
  The <code>HTTP</code> transport (powered by <code>aiohttp</code>) serves your RPC dispatcher alongside liveness/readiness probes, optional Prometheus metrics, developer schema introspection, and multi-channel Server-Sent Events.
</p>

::: info Prerequisite Extra
Install the `http` driver extra before running `HTTP(...)`:
```sh
pip install "eventstack[http]"
# or in an EventStack project:
eventstack add http
```
:::

## Configuring `HTTP`

```python
from eventstack import CORS, EventStackConfig, HTTP, env

config = EventStackConfig(
    transports={
        "api": HTTP(
            host="127.0.0.1",
            port=env("PORT", default=8000),
            sse=True,
            sse_guards=[AuthGuard, ChannelOwnershipGuard],
            health=True,
            metrics=True,
            expose_schema=None,  # Auto: True in stage.DEV, False in stage.PROD
            cors=CORS(origins=["https://app.example.com"], credentials=True),
            max_body_size=1024 * 1024,
            timeout=30.0,
            shutdown_timeout=10.0,
        )
    }
)
```

### Exposed HTTP Routes

| Method & Path | Enabled When | Purpose |
| --- | --- | --- |
| `POST /rpc` | Always | Dispatches `ApiRequest` JSON payloads to `@Endpoint` handlers and returns `ApiResponse` with matching HTTP status codes (`200`, `400`, `401`, `403`, `404`, `408`, `413`, `422`, `429`, `500`, `503`, etc.). |
| `GET /health` | `health=True` *(default)* | Liveness check (`200 OK`, `{"status": "ok", "uptime_s": ...}`). |
| `GET /ready` | `health=True` *(default)* | Readiness check executing all `@HealthCheck` methods in parallel (`200` when ready, `503` otherwise). |
| `GET /events` | `sse=True` *(default `False`)* | Server-Sent Events stream supporting broadcast and `?channel=...` filtering. |
| `GET /metrics` | `metrics=True` *(default `False`)* | Prometheus `0.0.4` text exposition endpoint (`text/plain; charset=utf-8`). |
| `GET /schema` | `expose_schema=True` or (`None` & `stage.DEV`) | Auto-generated JSON-Schema manifest of all actions, DTOs, guards, roles, throttles, subscriptions, and transports. |
| `GET /docs` | Same as `GET /schema` | Bundled interactive UI served directly from the running HTTP listener in `DEV`. |

## Calling `POST /rpc`

Send `Content-Type: application/json` with `{ "id", "action", "data", "headers"? }`. HTTP request headers (such as `Authorization` and `X-Request-Id`) are automatically merged into `RequestContext.headers`:

```ts [TypeScript Client Example]
export async function rpc<T>(
  action: string,
  data: Record<string, unknown> = {},
  token?: string,
): Promise<T> {
  const res = await fetch('http://127.0.0.1:8000/rpc', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({
      id: crypto.randomUUID(),
      action,
      data,
    }),
  })
  const payload = await res.json()
  if (!payload.success) {
    throw Object.assign(new Error(payload.error), {
      status: payload.status,
      code: payload.code,
      details: payload.details,
    })
  }
  return payload.data as T
}
```

---

## Server-Sent Events (`Events`)

Enable `HTTP(sse=True)` and inject `Events` into any controller, service, broker subscriber, or cron job to push realtime updates over standard HTTP streams (`GET /events`).

### Emitting Broadcast & Channel Events

```python
from eventstack import Controller, Endpoint, Events


@Controller("orders")
class OrdersController:
    def __init__(self, events: Events) -> None:
        self.events = events

    @Endpoint("ship")
    async def ship(self, order_id: str, user_id: str) -> dict[str, object]:
        # 1) Targeted push to subscribers of channel "user:<user_id>"
        delivered = await self.events.emit(
            {"order_id": order_id, "status": "shipped"},
            channel=f"user:{user_id}",
            event="order.updated",
            event_id=f"evt-{order_id}",
        )

        # 2) Global broadcast (channel=None) reaches ALL connected SSE listeners
        await self.events.emit(
            {"recent_shipments": 1},
            event="stats.tick",
        )
        return {"order_id": order_id, "notified_tabs": delivered}
```

`events.emit(...)` returns the integer count of client queues that received the frame.

### Wire Format & Multi-Channel Subscriptions

Clients subscribe to global broadcasts via `GET /events`, or subscribe to one or more named channels by passing repeated `?channel=` query parameters (such clients receive **both** their subscribed channels and global broadcasts):

::: code-group

```js [Browser EventSource]
const es = new EventSource(
  'http://127.0.0.1:8000/events?channel=user:42&channel=announcements',
  { withCredentials: true },
)

// Named event ("event: order.updated")
es.addEventListener('order.updated', (e) => {
  console.log('Order update:', e.lastEventId, JSON.parse(e.data))
})

// Unnamed default events (no `event=` passed to emit)
es.onmessage = (e) => {
  console.log('Broadcast:', JSON.parse(e.data))
}
```

```text [Raw SSE Wire Frame]
id: evt-ord_99
event: order.updated
data: {"order_id": "ord_99", "status": "shipped"}

: heartbeat
```

:::

### Built-In Operational Protections

`Events` includes three production safeguards out of the box:
1. **Automatic Keep-Alive Heartbeats:** Every 15 seconds of inactivity, the stream writes `: heartbeat\n\n` so load balancers and NGINX proxies never drop idle connections.
2. **Bounded Backpressure (Slow-Client Disconnect):** Each connected listener gets a bounded `asyncio.Queue(maxsize=64)`. If a stalled client falls 64 frames behind, EventStack automatically unregisters its channels, evicts the queue, and closes that connection cleanly so slow browsers can never exhaust server memory.
3. **Header Injection Prevention:** Newlines (`\r` or `\n`) in `event` or `event_id` are rejected with a `ValueError`, and `allow_nan=False` guarantees strict RFC 8259 JSON payloads.

### Protecting `/events` with `sse_guards`

Pass `sse_guards=[...]` on `HTTP(...)` to authenticate SSE connections and authorize requested channels before the `text/event-stream` response starts:

```python
from eventstack import ForbiddenException, Guard, HTTP, RequestContext, UnauthorizedException


class SseAuthGuard(Guard):
    async def can_activate(self, ctx: RequestContext) -> bool:
        # ctx.action == "sse.events"
        # ctx.data == {"channels": ["user:7"], "query": {"channel": "user:7"}}
        token = ctx.headers.get("authorization")
        if not token:
            raise UnauthorizedException("Missing SSE token")
        ctx.user = await verify_jwt(token)
        return True


class ChannelOwnershipGuard(Guard):
    def can_activate(self, ctx: RequestContext) -> bool:
        for ch in ctx.data["channels"]:
            if ch.startswith("user:") and ch != f"user:{ctx.user['id']}":
                raise ForbiddenException("Cannot subscribe to another user's channel")
        return True


api = HTTP(port=8000, sse=True, sse_guards=[SseAuthGuard, ChannelOwnershipGuard])
```

When an `sse_guard` rejects a request, `/events` returns a standard JSON `ApiResponse` with the matching HTTP status (`401` or `403`) instead of opening the stream.

### Testing `Events` In-Memory

You can test `Events` fanout directly in unit tests without `aiohttp` using `async with events.listen(["channel"]) as queue:`:

```python
events = stack.get(Events)
async with events.listen(["user:7"]) as queue:
    await stack.call("orders.ship", order_id="ord_1", user_id="7")
    raw_frame = queue.get_nowait()
    assert b'"status": "shipped"' in raw_frame
```

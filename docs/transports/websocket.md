---
title: WebSocket & Rooms Hub
description: Serve bidirectional JSON-RPC over WebSockets, push targeted room and broadcast events via WebSocketHub, and secure handshakes with connection guards and origin checks.
---

# WebSocket & Rooms Hub

<p class="es-lead">
  The <code>WebSocket</code> transport (powered by <code>websockets>=14</code>) combines full-duplex RPC dispatch with an injectable <code>WebSocketHub</code> for room subscriptions, direct connection pushes, and server-wide broadcasts.
</p>

::: info Prerequisite Extra
Install the `websocket` driver extra:
```sh
pip install "eventstack[websocket]"
# or in an EventStack project:
eventstack add ws
```
:::

## Configuring `WebSocket`

```python
from eventstack import EventStackConfig, WebSocket

config = EventStackConfig(
    transports={
        "ws": WebSocket(
            host="127.0.0.1",
            port=8765,
            origins=["https://app.example.com"],
            guards=[WsHandshakeAuthGuard],
            max_message_size=1024 * 1024,  # 1 MiB
            ping_interval=20.0,            # Set None to disable keepalive pings
            ping_timeout=20.0,
            timeout=30.0,                  # Per-RPC-call execution timeout
            shutdown_timeout=10.0,
        )
    }
)
```

### Configuration Fields

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `host` | `Host` | `"127.0.0.1"` | Bind address (`"0.0.0.0"` for external interfaces). |
| `port` | `Port` | `8765` | TCP port (`1..65535`). |
| `origins` | `list[str] \| bool \| None` | `None` | Origin allowlist. `None`/`False` rejects browser `Origin` headers; `True`/`["*"]` allows all origins; `["https://..."]` restricts browser origins while permitting CLI/backend clients without `Origin`. |
| `guards` | `list[type[Guard] \| Guard]` | `[]` | Handshake guards executed once when a client connects (`ctx.action == "ws.connect"`). |
| `max_message_size` | `int` | `1048576` | Maximum incoming frame size in bytes (`>= 1`). |
| `ping_interval` | `float \| None` | `20.0` | Seconds (`> 0`) between server WebSocket `PING` frames (`None` disables pings). |
| `ping_timeout` | `float \| None` | `20.0` | Seconds (`> 0`) to wait for a client `PONG` before dropping dead connections. |
| `timeout` | `float \| None` | `30.0` | Per-message RPC dispatch timeout (`408 REQUEST_TIMEOUT` on expiry). |

## RPC Over WebSocket

Connected clients send UTF-8 JSON text frames matching `ApiRequest` and receive UTF-8 JSON `ApiResponse` frames. Handshake HTTP headers (such as `Authorization` or `Cookie`) are captured on connect and forwarded to `RequestContext.headers` on every RPC message over that socket.

::: warning Text Frames Only
Sending binary WebSocket frames is rejected immediately — the server closes the connection with standard WebSocket code **`1003`** (`"Only JSON text messages supported"`).
:::

## Rooms & Server Push (`WebSocketHub`)

Inject `WebSocketHub` into any controller, service, broker `@Subscribe` consumer, or `@Cron` job to manage room memberships and push server-initiated events.

During any WebSocket RPC call, the active `ServerConnection` is stored in **`ctx.state["ws"]`**:

```python
from eventstack import Controller, Endpoint, RequestContext, WebSocket, WebSocketHub


@Controller("chat")
class ChatController:
    def __init__(self, hub: WebSocketHub) -> None:
        self.hub = hub

    @Endpoint("join", transport=WebSocket)
    async def join(self, room: str, ctx: RequestContext) -> dict[str, object]:
        ws = ctx.state["ws"]
        self.hub.join(ws, room)
        return {
            "joined": room,
            "rooms": list(self.hub.rooms_of(ws)),
        }

    @Endpoint("leave", transport=WebSocket)
    async def leave(self, room: str, ctx: RequestContext) -> dict[str, str]:
        self.hub.leave(ctx.state["ws"], room)
        return {"left": room}

    @Endpoint("post")
    async def post_message(self, room: str, text: str) -> dict[str, int]:
        # Works even when triggered over HTTP or MQTT — pushes to all WS clients in `room`!
        delivered = await self.hub.emit(
            {"room": room, "text": text},
            room=room,
            event="chat.message",
        )
        return {"delivered": delivered}
```

### `WebSocketHub` Methods & Push Envelope

| Method | Return | Description |
| --- | --- | --- |
| `hub.join(conn, room)` | `None` | Adds `conn` to `room` (auto-registers `conn` if needed; rejects blank room names). |
| `hub.leave(conn, room)` | `None` | Removes `conn` from `room` and cleans up empty room sets. |
| `hub.rooms_of(conn)` | `tuple[str, ...]` | Sorted tuple of rooms `conn` currently belongs to. |
| `await hub.send(conn, data, *, event=None)` | `bool` | Sends a server-push frame to a single connection (`False` + unregisters if closed). |
| `await hub.emit(data, *, room=None, event=None)` | `int` | Pushes to all members of `room` (or broadcasts to all connections if `room=None`). Returns delivered count. |
| `await hub.broadcast(data, *, event=None)` | `int` | Shorthand for `await hub.emit(data, event=event)` across all active connections. |

Server-pushed frames use a clean JSON envelope distinguishable from RPC replies (which carry `"id"` and `"success"`):

```json
{
  "event": "chat.message",
  "data": {
    "room": "general",
    "text": "Deployment v1.0.0 complete"
  }
}
```

When a client disconnects (cleanly or abruptly), `WebSocketServer` automatically unregisters the connection from `hub.connections` and every room — leaving zero memory leaks, while updating the `eventstack_ws_connections` Prometheus gauge live.

## Handshake Connection Guards

To reject unauthenticated WebSocket clients immediately upon connection rather than waiting for their first RPC message, pass `guards=[...]` to `WebSocket(...)`:

```python
from eventstack import Guard, RequestContext, UnauthorizedException


class WsHandshakeAuthGuard(Guard):
    async def can_activate(self, ctx: RequestContext) -> bool:
        # ctx.action == "ws.connect", ctx.state["ws"] == connection
        if ctx.headers.get("authorization") != "Bearer valid-secret":
            raise UnauthorizedException("Missing or invalid WebSocket token")
        return True
```

If a connection guard fails:
- `UnauthorizedException` (`status == 401`) closes the socket with code **`4401`** and the exception message (truncated to 120 chars per RFC 6455 close-frame limits).
- `ForbiddenException` or any other `EventStackException` closes the socket with code **`4403`**.

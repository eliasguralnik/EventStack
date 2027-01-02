---
title: EventStack Studio & Schema
description: Inspect endpoints, test RPC actions, simulate role cookies, emit broker topics, monitor SSE streams in EventStack Studio, and export JSON-Schema manifests.
---

# EventStack Studio & Schema

<p class="es-lead">
  EventStack ships a zero-dependency, bundled Svelte 5 developer workbench — <strong>EventStack Studio</strong> — powered by automatic JSON-Schema introspection across all your RPC endpoints, DTOs, guards, roles, rate limits, broker subscriptions, and SSE channels.
</p>

## Launching EventStack Studio

Run `eventstack studio` from your project root:

```sh
eventstack studio
# EventStack Studio  ->  http://127.0.0.1:4200
```

You can override the bind address, port, or project files via CLI flags or `EventStackConfig(studio=Studio(...))`:

::: code-group

```sh [CLI Flags]
eventstack studio --host 127.0.0.1 --port 4321
eventstack studio --config src/config.py --module src/main_module.py
```

```python [config.py]
from eventstack import EventStackConfig, Studio

config = EventStackConfig(
    studio=Studio(
        host="127.0.0.1",
        port=4200,
        token_factory=None,  # Optional callable(role: str) -> str | Awaitable[str]
    ),
)
```

:::

### How `StudioServer` Works Without Live Brokers

`eventstack studio` starts an in-process, zero-dependency `asyncio` HTTP server (`StudioServer`) rather than requiring `aiohttp` or running external message brokers:
1. Activates `stage.DEV` automatically.
2. Runs your application's `@OnStartup()` and `@OnShutdown()` lifecycle hooks cleanly.
3. Dispatches RPC calls through your **real** `Dispatcher` (executing your actual middleware, guards, `@Roles`, `@Throttle`, and DTO validators).
4. Simulates `@Subscribe` broker emissions **in-process** — running real DTO validation, exponential backoff retries, exception mappers, and capturing `reply` and `dlq` envelopes directly in the Studio response panel without needing a local Kafka or RabbitMQ cluster!

## Studio Features

### 1. Protocol-Aware RPC Runner & Schema Explorer

Every registered `@Endpoint` appears in Studio with:
- Protocol badges (`HTTP`, `WebSocket`, `GRPC`, or transport-restricted tags).
- Security & pipeline badges (`PUBLIC`, active `Guard` names, required `@Roles`, `Middleware` chain, and effective `@Throttle` limit/window).
- Interactive JSON request editor pre-populated from your `Dto` or typed parameter JSON Schema, plus custom request headers and live response status/latency/details inspection.

### 2. 1-Click Role Token & Cookie Auth Modal

Testing `@Roles("admin")` or `ctx.user`-dependent endpoints usually requires manually minting JWTs and copying `Authorization` headers. Studio streamlines this with a centered **Auth & Roles** modal (`GET/POST /studio/auth`, `POST /studio/auth/logout`):

- **Built-in Studio Mode (`token_factory=None`, default):** Select one or more roles (e.g., `admin`, `editor`) and a `user_id`. Studio signs an ephemeral HS256 session cookie (`eventstack_studio_token`) with a per-run 32-byte random secret. When Studio sends RPC requests (`X-Studio-Auth: 1`), `StudioServer` populates `ctx.user` (`{"id": ..., "sub": ..., "name": ..., "role": ..., "roles": [...], "studio": True}`) and enforces `@Roles(...)` (`roles_only=True`) so you can test `200` vs `403` role behavior immediately!
- **Real Application Token Mode (`Studio(token_factory=...)`):** When your endpoints rely on custom auth guards (`AuthGuard`), provide `Studio(token_factory=lambda role: jwt_service.sign("studio-dev", role))` (sync or async callable). Studio stores your real application token in the cookie and injects `Authorization: Bearer <token>`, running **your full custom guard chain**!
- **Testing `401 Unauthorized`:** Toggle off Studio Auth in the request panel (sends `X-Studio-Auth: 0`) to bypass the active cookie and verify unauthenticated `401` behavior without logging out.

### 3. Live `@Subscribe` Broker Emitter

Select any `@Subscribe` topic in Studio and click **Emit** (`POST /studio/emit`):
- Executes `invoke_subscription(...)` inside a fresh `Scope.REQUEST` and correlation `request_id`.
- Displays the handler's return value per matched broker, any message published to a `reply=` topic, and any Dead-Letter Queue (`dlq`) envelope generated after validation failures or exhausted retries.

### 4. Live SSE Stream Inspector & Emitter

Studio connects directly to `/events` (with optional `?channel=...` filters) to display incoming Server-Sent Events in real time, and includes an SSE emitter (`POST /studio/sse-emit`) to broadcast test frames to any channel on demand.

### 5. Live Liveness & Readiness Inspection

Studio polls `GET /health` and `GET /ready` so you can monitor application uptime and individual `@HealthCheck` statuses and latencies live.

---

## Automatic JSON-Schema Introspection

Every EventStack application can generate a complete JSON-Schema manifest describing its RPC surface, broker subscriptions, and transports.

### Accessing the Schema

1. **Over HTTP in `stage.DEV` (`GET /schema` & `GET /docs`):**
   When `HTTP(expose_schema=None)` (the default), `GET /schema` and `GET /docs` are **automatically enabled in `stage.DEV`** and **disabled in `stage.PROD`** (`Cache-Control: no-store`). Override explicitly with `HTTP(expose_schema=True)` or `HTTP(expose_schema=False)`.
2. **Via CLI (`eventstack schema`):**
   Export the JSON manifest to `stdout` or a file in CI pipelines (for frontend SDK generation or contract diffing) without starting transports:
   ```sh
   eventstack schema > schema.json
   ```
3. **Programmatically (`app.schema()` / `stack.schema()`):**
   Call `app.schema()` on an `EventStack` instance or `stack.schema()` on a `TestStack` in tests.

### Manifest Structure

```json
{
  "actions": {
    "users.create": {
      "description": "Create a new user account.",
      "public": false,
      "guards": ["AuthGuard"],
      "roles": ["admin"],
      "middleware": ["AuditTimingMiddleware"],
      "transport": null,
      "protocols": ["HTTP", "WebSocket"],
      "throttle": { "limit": 60, "window": 60.0 },
      "input": {
        "title": "CreateUserDto",
        "type": "object",
        "properties": {
          "name": { "type": "string", "description": "Display name" },
          "email": { "type": "string" },
          "age": { "type": "integer", "minimum": 18 }
        },
        "required": ["name", "email", "age"]
      },
      "output": {
        "title": "UserOutDto",
        "type": "object",
        "properties": {
          "id": { "type": "string" },
          "email": { "type": "string" }
        },
        "required": ["id", "email"]
      }
    }
  },
  "subscriptions": [
    {
      "topic": "orders/created",
      "broker": "broker",
      "broker_type": "MQTT",
      "description": "Handle newly created orders.",
      "reply": "orders/ack",
      "retries": 3,
      "dlq": "orders/created.dlq",
      "input": { "type": "object", "properties": { "order_id": { "type": "integer" } } }
    }
  ],
  "transports": {
    "api": { "type": "HTTP", "host": "127.0.0.1", "port": 8000, "sse": true, "health": true, "timeout": 30.0, "cors": true },
    "broker": { "type": "MQTT", "host": "localhost", "port": 1883, "retries": 3, "dlq": "{topic}.dlq" }
  }
}
```

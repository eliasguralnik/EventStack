---
title: Rate Limiting, CORS & Limits
description: Harden production services with @Throttle sliding-window rate limiting, swappable ThrottleStore backends, CORS policies, payload limits, timeouts, and security headers.
---

# Rate Limiting, CORS & Limits

<p class="es-lead">
  EventStack ships built-in sliding-window rate limiting, strict CORS validation, request body and WebSocket frame limits, execution timeouts, graceful shutdown budgets, and default HTTP security headers.
</p>

## Rate Limiting (`@Throttle` & `ThrottleConfig`)

EventStack enforces sliding-window rate limits across **all** RPC transports (`HTTP`, `WebSocket`, `GRPC`, and `TestStack`) right after guards run — so `ctx.user` is already available for per-user rate-limit buckets!

### Per-Controller & Per-Endpoint `@Throttle`

```python
from eventstack import Controller, Endpoint, Public, RequestContext, Throttle


@Controller("auth")
@Throttle(limit=30, window=60.0)  # Default for all endpoints on AuthController
class AuthController:
    @Endpoint("login")
    @Public()
    @Throttle(limit=5, window=60.0, message="Too many login attempts. Try again shortly.")
    async def login(self, email: str, password: str) -> dict[str, str]:
        return {"token": "..."}

    @Endpoint("forgot_password")
    @Public()
    @Throttle(
        limit=3,
        window=300.0,
        key=lambda ctx: f"reset:{ctx.data.get('email', '').strip().lower()}",
    )
    async def forgot_password(self, email: str) -> dict[str, bool]:
        return {"sent": True}
```

### Global `ThrottleConfig` & Opting Out (`@Throttle(False)`)

Apply a baseline rate limit to every endpoint in `EventStackConfig(throttle=ThrottleConfig(...))` and selectively tighten or disable it per route:

```python
from eventstack import Controller, Endpoint, EventStackConfig, Throttle, ThrottleConfig


@Controller("orders")
class OrdersController:
    @Endpoint("list")
    async def list_orders(self) -> list:
        # Uses global ThrottleConfig(limit=120, window=60.0)
        return []

    @Endpoint("checkout")
    @Throttle(limit=10, window=60.0)
    async def checkout(self) -> dict:
        # Overrides global limit with 10 requests / 60s
        return {"ok": True}

    @Endpoint("internal_webhook")
    @Throttle(False)
    async def internal_webhook(self) -> dict:
        # Completely disables global (or controller) throttling on this endpoint!
        return {"received": True}


config = EventStackConfig(
    throttle=ThrottleConfig(
        limit=120,
        window=60.0,
        message="Too many requests",
    ),
)
```

`ThrottleConfig` inherits from `EnvironmentSettings`, so you can also configure it via environment variables (`ThrottleConfig(env_prefix="THROTTLE")` -> `THROTTLE_LIMIT`, `THROTTLE_WINDOW`, `THROTTLE_MESSAGE`).

### Default Bucket Key Resolution

When no custom `key=callable` is passed to `@Throttle(...)`, EventStack derives an isolated per-action bucket key in the following priority order:

1. **Authenticated User:** `user:<uid>:<action>` when `ctx.user` has `"id"` or `"sub"` (supports both `dict` mappings and object attributes).
2. **Reverse-Proxy Client IP:** `ip:<first_ip>:<action>` from the `X-Forwarded-For` header.
3. **Direct Socket Peer IP:** `ip:<remote>:<action>` from `ctx.state["remote"]` (populated automatically by `HTTP`).
4. **Anonymous Fallback:** `anon:<action>`.

### Rate-Limit Headers & `429` Error Details

On `HTTP`, throttled endpoints automatically emit standard rate-limit headers:
- `X-RateLimit-Limit`: Maximum requests allowed in the window (e.g., `"5"`).
- `X-RateLimit-Remaining`: Remaining calls in the sliding window (e.g., `"3"`, or `"0"` when blocked).
- `Retry-After`: Integer seconds (`>= 1`, rounded up) until the oldest timestamp expires from the sliding window (included on `429` responses).

When a client exceeds the limit, EventStack raises `TooManyRequestsException` (`429 TOO_MANY_REQUESTS`) with structured `details`:

```json
{
  "id": "req-6",
  "success": false,
  "data": null,
  "error": "Too many login attempts. Try again shortly.",
  "status": 429,
  "code": "TOO_MANY_REQUESTS",
  "details": {
    "limit": 5,
    "window_s": 60.0,
    "retry_after_s": 42.18
  }
}
```

### Custom `ThrottleStore` Backends (e.g., Redis)

By default, `Dispatcher` uses `MemoryThrottleStore` (an in-memory `deque`-based sliding window with automatic stale-timestamp pruning and an optional injectable `clock=` callable for deterministic time travel in unit tests).

To share rate limits across multiple horizontal replicas, subclass `ThrottleStore` and bind it in DI via `provide(ThrottleStore, use_class=RedisThrottleStore)`:

```python
from eventstack import Module, ThrottleStore, provide


class CustomThrottleStore(ThrottleStore):
    async def hit(self, key: str, limit: int, window: float) -> tuple[bool, int, float]:
        """Return (allowed, remaining, retry_after_s)."""
        ...


@Module(
    providers=[provide(ThrottleStore, use_class=CustomThrottleStore)],
)
class RateLimitModule:
    pass
```

See [Production Recipes -> Distributed Redis `ThrottleStore`](/operations/recipes#distributed-redis-throttlestore) for a complete atomic Redis Lua/sorted-set implementation.

---

## Cross-Origin Resource Sharing (`CORS`)

### HTTP CORS

Configure `cors` on `HTTP(...)` using a boolean shorthand, an origin list, or a full `CORS(...)` object:

```python
from eventstack import CORS, HTTP

# Disabled by default (cors=None / cors=False)
api_default = HTTP(port=8000)

# Open wildcard CORS (Access-Control-Allow-Origin: *)
api_open = HTTP(port=8000, cors=True)

# Origin allowlist shorthand (trailing slashes normalized automatically)
api_list = HTTP(port=8000, cors=["https://app.example.com", "http://localhost:5173"])

# Full CORS configuration with credentials and exposed headers
api_strict = HTTP(
    port=8000,
    cors=CORS(
        origins=["https://app.example.com"],
        methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-Id"],
        expose_headers=["X-Request-Id", "X-RateLimit-Remaining"],
        credentials=True,
        max_age=600,
    ),
)
```

Key HTTP CORS behaviors:
- **Fail-fast wildcard + credentials guard:** `CORS(origins=["*"], credentials=True)` is forbidden by the Fetch/CORS specification and raises a `ValidationError` immediately at startup.
- **Smart header echoing:** When `credentials=True` and `allow_headers=["*"]` (the default), preflight `OPTIONS` responses automatically echo the browser's `Access-Control-Request-Headers` value instead of sending literal `*`.
- **Complete coverage:** CORS headers (including `Vary: Origin` for non-wildcard origins) are applied to `OPTIONS` preflights (`204 No Content`), `200` RPC responses, `4xx`/`5xx` error responses, and `GET /events` SSE streams.

### WebSocket Origin Filtering

Protect browser WebSocket handshakes against Cross-Site WebSocket Hijacking (CSWSH) with `WebSocket(origins=...)`:

| `WebSocket(origins=...)` | Behavior |
| --- | --- |
| `None` or `False` *(default)* | Rejects browser requests carrying an `Origin` header (`403`), while allowing non-browser CLI/service clients (no `Origin` header). |
| `["https://app.example.com"]` | Allows listed browser origins (and non-browser clients without `Origin`); blocks unlisted origins during handshake. |
| `True` or `["*"]` | Allows connections from any browser origin. |

---

## Payload Sizes, Timeouts & Security Headers

### Size & Execution Limits

| Option | Transport(s) | Default | Behavior When Exceeded |
| --- | --- | --- | --- |
| `max_body_size` | `HTTP` | `1048576` (`1 MiB`) | Immediately returns `413 PAYLOAD_TOO_LARGE` JSON `ApiResponse` before parsing. |
| `max_message_size` | `WebSocket` | `1048576` (`1 MiB`) | Closes the WebSocket connection with message-too-big protocol error (`1009`). |
| `timeout` | `HTTP`, `WebSocket`, `GRPC` | `30.0` seconds (`None` to disable) | Cancels in-flight execution via `asyncio.wait_for` and returns `408 REQUEST_TIMEOUT`. |
| `shutdown_timeout` | `HTTP`, `WebSocket`, `GRPC` | `10.0` seconds | Grace period allowed for in-flight requests/connections to finish during server shutdown. |

### Default HTTP Security Headers

Every `HTTP` transport automatically attaches hardened headers without extra configuration:
- `X-Content-Type-Options: nosniff` on **every** HTTP response (including errors).
- `Cache-Control: no-store` on `/metrics`, `/schema`, and `/docs` (and `Cache-Control: no-cache` on `/events`).
- Strict `Content-Type: application/json` enforcement on `POST /rpc` (non-JSON requests receive `415 Unsupported Media Type`).

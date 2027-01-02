---
title: Production Recipes
description: Copy-pasteable production patterns for JWT authentication with @Roles, Redis-backed ThrottleStore, Kubernetes health probes + Prometheus scraping, and broker-to-SSE fanout.
---

# Production Recipes

<p class="es-lead">
  Complete, end-to-end recipes combining EventStack's DI, security pipeline, observability primitives, and transports for real-world deployments.
</p>

## JWT Authentication and `@Roles` RBAC

This recipe wires a DI-injected `JwtService` into a global `JwtAuthGuard`, enforces `@Roles(...)` across controllers, exposes a `@Public()` login endpoint with `@Throttle` brute-force protection, and hooks **`Studio(token_factory=...)`** so 1-click role switching in `eventstack studio` mints real application JWTs!

```python [auth_recipe.py]
from enum import Enum
import time
import jwt  # PyJWT (`pip install PyJWT`)

from eventstack import (
    Controller,
    Dto,
    Endpoint,
    EventStack,
    EventStackConfig,
    Guard,
    HTTP,
    Module,
    Public,
    RequestContext,
    Roles,
    Studio,
    Throttle,
    UnauthorizedException,
    env,
)
from eventstack.dto import Email, Secret


class Role(str, Enum):
    ADMIN = "admin"
    EDITOR = "editor"
    USER = "user"


class LoginDto(Dto):
    email: Email
    password: Secret


class JwtService:
    def __init__(self) -> None:
        self.secret = "replace-with-env-secret-in-prod"
        self.algorithm = "HS256"

    def sign(self, user_id: str, role: str) -> str:
        now = int(time.time())
        payload = {"sub": user_id, "id": user_id, "role": role, "iat": now, "exp": now + 3600}
        return jwt.encode(payload, self.secret, algorithm=self.algorithm)

    def verify(self, token: str) -> dict[str, object]:
        try:
            return jwt.decode(token, self.secret, algorithms=[self.algorithm])
        except jwt.PyJWTError as exc:
            raise UnauthorizedException("Invalid or expired token") from exc


class JwtAuthGuard(Guard):
    def __init__(self, tokens: JwtService) -> None:
        self.tokens = tokens

    async def can_activate(self, ctx: RequestContext) -> bool:
        header = ctx.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            raise UnauthorizedException("Missing Bearer token")
        raw_token = header.removeprefix("Bearer ").strip()
        ctx.user = self.tokens.verify(raw_token)
        return True


@Controller("auth")
class AuthController:
    def __init__(self, tokens: JwtService) -> None:
        self.tokens = tokens

    @Endpoint("login")
    @Public()
    @Throttle(limit=5, window=60.0, message="Too many login attempts")
    async def login(self, dto: LoginDto) -> dict[str, str]:
        # Verify user credentials against your database here...
        token = self.tokens.sign(user_id="usr_01", role=Role.EDITOR.value)
        return {"access_token": token}


@Controller("posts")
class PostsController:
    @Endpoint("publish")
    @Roles(Role.ADMIN, Role.EDITOR)
    async def publish(self, title: str, ctx: RequestContext) -> dict[str, object]:
        return {"title": title, "published_by": ctx.user["id"]}

    @Endpoint("purge_all")
    @Roles(Role.ADMIN)
    async def purge_all(self) -> dict[str, bool]:
        return {"purged": True}


@Module(
    providers=[JwtService],
    controllers=[AuthController, PostsController],
    exports=[JwtService],
    global_=True,
)
class AppModule:
    pass


# Wire Studio's 1-click role switcher to mint real tokens that pass JwtAuthGuard!
_studio_jwt = JwtService()

config = EventStackConfig(
    guards=[JwtAuthGuard],  # Opt-out security: every route protected unless @Public()
    studio=Studio(
        port=4200,
        token_factory=lambda role: _studio_jwt.sign(user_id="studio-dev", role=role),
    ),
    transports={"api": HTTP(port=env("PORT", default=8000))},
)

if __name__ == "__main__":
    EventStack(AppModule, config=config).run()
```

---

## Distributed Redis `ThrottleStore`

When running multiple worker replicas behind a load balancer, swap the default in-memory `MemoryThrottleStore` for an atomic Redis sliding-window `ThrottleStore` via `provide(ThrottleStore, use_class=RedisThrottleStore)` — **zero changes required** on any `@Throttle(...)` decorator or `ThrottleConfig`!

```python [redis_throttle.py]
import time
from uuid import uuid4
import redis.asyncio as aioredis  # `pip install redis`

from eventstack import (
    HealthCheck,
    Module,
    OnShutdown,
    OnStartup,
    ThrottleStore,
    provide,
)

# Atomic sliding-window Lua script:
# KEYS[1] = bucket key, ARGV[1] = now, ARGV[2] = window, ARGV[3] = limit, ARGV[4] = member_id
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
local cutoff = now - window

redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local count = redis.call('ZCARD', key)

if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_after = 0
    if oldest[2] then
        retry_after = math.max(0, tonumber(oldest[2]) + window - now)
    end
    return {0, 0, tostring(retry_after)}
end

redis.call('ZADD', key, now, member)
redis.call('EXPIRE', key, math.ceil(window) + 1)
return {1, limit - count - 1, "0"}
"""


class RedisThrottleStore(ThrottleStore):
    def __init__(self) -> None:
        self._redis: aioredis.Redis | None = None
        self._sha: str | None = None

    @OnStartup()
    async def connect(self) -> None:
        self._redis = aioredis.from_url("redis://localhost:6379", decode_responses=True)
        self._sha = await self._redis.script_load(_SLIDING_WINDOW_LUA)

    @OnShutdown()
    async def disconnect(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()

    @HealthCheck("redis_ratelimit", timeout=1.5)
    async def check_redis(self) -> bool:
        assert self._redis is not None
        return bool(await self._redis.ping())

    async def hit(self, key: str, limit: int, window: float) -> tuple[bool, int, float]:
        assert self._redis is not None and self._sha is not None
        allowed, remaining, retry_s = await self._redis.evalsha(
            self._sha,
            1,
            f"es:rl:{key}",
            time.time(),
            window,
            limit,
            uuid4().hex,
        )
        return bool(int(allowed)), int(remaining), float(retry_s)


@Module(
    providers=[provide(ThrottleStore, use_class=RedisThrottleStore)],
    exports=[ThrottleStore],
    global_=True,
)
class RedisRateLimitModule:
    pass
```

---

## Kubernetes Probes and Prometheus Scraping

In Kubernetes, you often want public RPC traffic on port `8000` while isolating `/metrics`, `/health`, and `/ready` on an internal cluster-only port `9090`, paired with JSON logs and graceful `SIGTERM` draining:

::: code-group

```python [config.py]
from eventstack import EventStackConfig, HTTP, Logging, env

config = EventStackConfig(
    logging=Logging(
        format="json",
        level=env("LOG_LEVEL", default="INFO"),
    ),
    transports={
        # Public traffic listener (health/metrics disabled externally)
        "public": HTTP(
            host="0.0.0.0",
            port=8000,
            health=False,
            metrics=False,
            timeout=25.0,
            shutdown_timeout=15.0,
        ),
        # Cluster-internal observability listener
        "ops": HTTP(
            host="0.0.0.0",
            port=9090,
            health=True,
            metrics=True,
            expose_schema=False,
        ),
    },
)
```

```yaml [deployment.yaml]
apiVersion: apps/v1
kind: Deployment
metadata:
  name: orders-service
spec:
  replicas: 3
  template:
    metadata:
      annotations:
        prometheus.io/scrape: "true"
        prometheus.io/port: "9090"
        prometheus.io/path: "/metrics"
    spec:
      terminationGracePeriodSeconds: 25
      containers:
        - name: app
          image: ghcr.io/org/orders-service:1.0.0
          command: ["eventstack", "start"]
          env:
            - name: EVENTSTACK_STAGE
              value: "prod"
          ports:
            - name: rpc
              containerPort: 8000
            - name: ops
              containerPort: 9090
          livenessProbe:
            httpGet:
              path: /health
              port: ops
            initialDelaySeconds: 5
            periodSeconds: 10
          readinessProbe:
            httpGet:
              path: /ready
              port: ops
            initialDelaySeconds: 3
            periodSeconds: 5
```

:::

When Kubernetes sends `SIGTERM` during a rolling update:
1. `LifecycleManager.is_ready` immediately becomes `False`, so `/ready` returns `503` and Kubernetes stops routing new traffic to the pod.
2. `@Interval` and `@Cron` background tasks cancel cleanly.
3. Active HTTP/gRPC requests get up to `shutdown_timeout=15.0s` (well inside `terminationGracePeriodSeconds: 25`) to complete before `@OnShutdown` closes database pools.

---

## Broker-to-SSE and WebSocket Fanout

Consume IoT sensor telemetry from `MQTT` with DTO validation, exponential backoff retries, and Dead-Letter Queue routing, then simultaneously push live updates to browser dashboards over **both** SSE channels (`Events`) and WebSocket rooms (`WebSocketHub`):

```python [telemetry_bridge.py]
from eventstack import (
    Controller,
    Dto,
    EventStackConfig,
    Events,
    HTTP,
    MQTT,
    Metrics,
    Module,
    Subscribe,
    WebSocket,
    WebSocketHub,
)
from eventstack.dto import NonEmptyStr


class SensorReadingDto(Dto):
    site_id: NonEmptyStr
    device_id: NonEmptyStr
    celsius: float


@Controller("telemetry")
class TelemetryBridgeController:
    def __init__(
        self,
        events: Events,
        ws_hub: WebSocketHub,
        metrics: Metrics,
    ) -> None:
        self.events = events
        self.ws_hub = ws_hub
        self.metrics = metrics

    @Subscribe("sites/readings", retries=3, retry_delay=0.5, dlq="{topic}/dlq")
    async def on_reading(self, dto: SensorReadingDto) -> dict[str, object]:
        payload = dto.to_dict()
        channel = f"site:{dto.site_id}"

        self.metrics.observe("sensor_temperature_celsius", dto.celsius, site=dto.site_id)

        # Fan out to SSE subscribers of ?channel=site:<site_id>
        sse_count = await self.events.emit(
            payload,
            channel=channel,
            event="sensor.reading",
        )
        # Fan out to WebSocket clients joined to room "site:<site_id>"
        ws_count = await self.ws_hub.emit(
            payload,
            room=channel,
            event="sensor.reading",
        )
        return {"sse": sse_count, "ws": ws_count}


@Module(controllers=[TelemetryBridgeController])
class TelemetryModule:
    pass


config = EventStackConfig(
    transports={
        "api": HTTP(port=8000, sse=True, metrics=True, cors=True),
        "ws": WebSocket(port=8765, origins=True),
        "mqtt": MQTT(env_prefix="MQTT"),
    }
)
```

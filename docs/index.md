---
title: EventStack Documentation
description: Modular async Python framework for RPC, HTTP/SSE, WebSocket, gRPC, and event-driven messaging.
outline: [2, 3]
prev: false
next:
  text: Introduction
  link: /getting-started/introduction
---

<div class="es-section-eyebrow">
  <span class="dot"></span>
  <span>EventStack v1.0.0 · Python 3.11+</span>
</div>

# EventStack Documentation

<p class="es-lead">
  Build modular, production-grade async Python backends where a single typed module serves HTTP RPC, Server-Sent Events, WebSocket, gRPC, and message brokers — powered by constructor DI and only 2 core dependencies.
</p>

<InstallBar />

## Explore the Framework

<CardGrid :cols="3">
  <DocCard
    icon="01"
    tag="Start"
    title="Quickstart"
    description="Scaffold a new project, add transports, generate your first module, and run with live reload in under two minutes."
    href="/getting-started/quickstart"
  />
  <DocCard
    icon="02"
    tag="Core"
    title="Architecture & DI"
    description="Organize code into encapsulated @Module units with constructor injection, custom providers, and request scopes."
    href="/architecture/modules"
  />
  <DocCard
    icon="03"
    tag="API"
    title="DTOs, Guards & Security"
    description="Validate inputs with Pydantic-powered DTOs, enforce RBAC with @UseGuards and @Roles, and apply @Throttle rate limits."
    href="/api-security/controllers-and-endpoints"
  />
  <DocCard
    icon="04"
    tag="RPC"
    title="HTTP, SSE, WS & gRPC"
    description="Expose the same typed @Endpoint handlers over JSON-RPC, WebSocket rooms, and gRPC unary services."
    href="/transports/http-and-sse"
  />
  <DocCard
    icon="05"
    tag="Events"
    title="Message Brokers"
    description="Subscribe and publish across MQTT, Kafka, RabbitMQ, Redis, and NATS with DTO validation, retries, and DLQ routing."
    href="/transports/message-brokers"
  />
  <DocCard
    icon="06"
    tag="DX"
    title="Studio, CLI & Testing"
    description="Inspect endpoints and broker topics in EventStack Studio, scaffold components via CLI, and test in-memory with TestStack."
    href="/tooling/studio-and-schema"
  />
</CardGrid>

## Write Once, Expose Everywhere

In a traditional Python stack, adding WebSocket push, a Kafka consumer, rate limiting, Prometheus metrics, and cron jobs turns into seven disconnected libraries with duplicated validation and error handling.

In EventStack, your **controllers, DTOs, guards, middleware, and exception mappers are completely protocol-agnostic**:

::: code-group

```python [app.py]
from eventstack import (
    Controller,
    Dto,
    Endpoint,
    EventStack,
    EventStackConfig,
    HTTP,
    Module,
    Subscribe,
    WebSocket,
)
from eventstack.dto import Email, NonEmptyStr


class CreateUserDto(Dto):
    name: NonEmptyStr
    email: Email


class UsersService:
    async def create(self, dto: CreateUserDto) -> dict[str, str]:
        return {"id": "usr_01", "name": dto.name, "email": dto.email}


@Controller("users")
class UsersController:
    def __init__(self, users: UsersService) -> None:
        self.users = users

    @Endpoint("create")
    async def create(self, dto: CreateUserDto) -> dict[str, str]:
        return await self.users.create(dto)

    @Subscribe("users/imported")
    async def on_imported(self, dto: CreateUserDto) -> dict[str, str]:
        return await self.users.create(dto)


@Module(providers=[UsersService], controllers=[UsersController])
class AppModule:
    pass


config = EventStackConfig(
    transports={
        "api": HTTP(port=8000, sse=True, metrics=True),
        "ws": WebSocket(port=8765),
    }
)

if __name__ == "__main__":
    EventStack(AppModule, config=config).run()
```

```sh [HTTP Call]
curl -X POST http://127.0.0.1:8000/rpc \
  -H "Content-Type: application/json" \
  -d '{
    "id": "req-1",
    "action": "users.create",
    "data": {"name": "Ada Lovelace", "email": "ada@example.com"}
  }'
```

```python [In-Process Test]
from eventstack.testing import TestStack, describe, expect, should


@describe("UsersModule")
class UsersSpec:
    def __init__(self) -> None:
        self.stack = TestStack(AppModule)

    @should("validate and create a user without opening sockets")
    async def create_user(self) -> None:
        res = await self.stack.call(
            UsersController.create,
            name="  Ada Lovelace  ",
            email="ADA@Example.com",
        )
        expect(res).ok({
            "id": "usr_01",
            "name": "Ada Lovelace",
            "email": "ada@example.com",
        })
```

:::

## What's Built In

| Subsystem | Capabilities |
| --- | --- |
| **Core & DI** | `@Module` encapsulation (`exports`, `global_`), constructor injection, `provide()` (`use_class`, `use_value`, `use_factory`), `Scope.SINGLETON` / `REQUEST` / `TRANSIENT`, `aclose()` cleanup |
| **Validation & Errors** | `Dto`, `Field(error=...)`, `Email`, `NonEmptyStr`, `PositiveInt`, `Secret`, `@validator`, `@model_validator`, `@computed`, 18 typed `EventStackException` classes, MRO exception mapping |
| **Security & Pipeline** | `Guard`, `@UseGuards`, `@Public`, `@Roles`, `RolesGuard`, onion `Middleware` (`@UseMiddleware`), `@Throttle` sliding-window rate limiting, `CORS`, payload & timeout limits |
| **RPC & Realtime** | `HTTP` (`POST /rpc`, `GET /events` SSE channels & `sse_guards`), `WebSocket` (`WebSocketHub` rooms, heartbeats, connection guards), `GRPC` (`eventstack.Dispatcher/Call`) |
| **Message Brokers** | `MQTT`, `Kafka`, `RabbitMQ`, `Redis`, `NATS` via FastStream drivers, `@Subscribe` (DTO validation, `reply`, exponential backoff `retries`, `{topic}` DLQ), `@Publish`, `Publisher` |
| **Operations & DX** | Structured `Logger` with secret redaction & `@Log(flow=True)`, `@OnStartup`/`@OnShutdown`/`@Interval`/`@Cron`, `/health` & `/ready` (`@HealthCheck`), Prometheus `/metrics`, **EventStack Studio**, 7 CLI generators, `TestStack` |

## Production Recipes

Jump straight into complete, copy-pasteable patterns for real-world deployments:

<CardGrid :cols="2">
  <DocCard
    tag="Auth"
    title="JWT Authentication & @Roles RBAC"
    description="Verify Bearer tokens in a DI-powered Guard, populate ctx.user, enforce role hierarchies, and wire Studio 1-click auth."
    href="/operations/recipes#jwt-authentication-and-roles-rbac"
  />
  <DocCard
    tag="Scale"
    title="Redis-Backed Rate Limiting"
    description="Swap MemoryThrottleStore for a distributed Redis sliding-window ThrottleStore across multiple replicas via DI."
    href="/operations/recipes#distributed-redis-throttlestore"
  />
  <DocCard
    tag="Kubernetes"
    title="K8s Health Probes & Prometheus"
    description="Configure liveness (/health), parallel readiness checks (/ready), graceful shutdown_timeout, and Prometheus scraping (/metrics)."
    href="/operations/recipes#kubernetes-probes-and-prometheus-scraping"
  />
  <DocCard
    tag="Realtime"
    title="Broker-to-SSE & WebSocket Bridge"
    description="Consume MQTT or Kafka telemetry with retries and DLQ routing, then fan out validated updates to browser channels."
    href="/operations/recipes#broker-to-sse-and-websocket-fanout"
  />
</CardGrid>

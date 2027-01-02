---
title: Introduction
description: Why EventStack exists, how its protocol-agnostic core works, and how requests flow through the framework.
---

# Introduction

<p class="es-lead">
  EventStack is a NestJS-inspired modular async Python framework designed to unify RPC servers, realtime streams, and event-driven message brokers under a single dependency-injected architecture.
</p>

## Why EventStack?

Modern Python backends rarely speak a single protocol. A typical service might expose JSON endpoints to a web dashboard, push live state updates over Server-Sent Events or WebSockets, call internal services over gRPC, and process asynchronous jobs from Kafka, RabbitMQ, MQTT, Redis, or NATS.

Assembling that stack from separate libraries usually leads to recurring architectural friction:

- **Duplicated pipelines:** Input validation, authentication, logging correlation, and error formatting get re-implemented separately for HTTP routes, WebSocket message loops, and broker consumers.
- **Ad-hoc global state:** Database pools, broker clients, and configuration objects leak into module-level globals that are painful to swap or isolate in tests.
- **Heavy dependency trees:** Installing one framework pulls in dozens of transitive packages for drivers and tools your service never uses.

EventStack solves these three problems at the architectural level:

1. **Zero-bloat core (`pydantic` + `python-dotenv` only):** The core package contains the DI container, module loader, request pipeline, DTO validator, structured logger, cron scheduler, health registry, Prometheus metrics exporter, test harness, and EventStack Studio — with **zero** network driver bloat. You opt into optional extras (`http`, `websocket`, `grpc`, `mqtt`, `kafka`, `rabbit`, `redis`, `nats`) only when needed.
2. **Protocol-agnostic core (`eventstack.core` & `Dispatcher`):** Controllers, services, guards, middleware, rate limiters, and DTOs have zero coupling to `aiohttp`, `websockets`, `grpcio`, or `faststream`. Adding a second transport to `EventStackConfig` exposes your existing handlers automatically.
3. **First-class testability:** Because providers are wired through constructor type annotations and transports are decoupled from business logic, `TestStack` executes your full middleware, guard, throttle, DTO, and subscription pipeline in-memory in milliseconds — without binding ports or spinning up broker containers.

## Architecture Overview

Every EventStack application is composed of four layers:

```
┌─────────────────────────────────────────────────────────────────────────┐
│                              Transports                                 │
│   Servers: HTTP (/rpc, /events, /health, /ready, /metrics) · WS · gRPC  │
│   Brokers: MQTT · Kafka · RabbitMQ · Redis · NATS                       │
└───────────────────┬─────────────────────────────────┬───────────────────┘
                    │ ApiRequest                      │ Broker Payload
                    ▼                                 ▼
┌───────────────────────────────────────┐ ┌───────────────────────────────┐
│           RPC Dispatcher              │ │     Subscription Runner       │
│  1. Request Scope & X-Request-Id      │ │  1. Request Scope & Req ID    │
│  2. Middleware (Onion Pipeline)       │ │  2. DTO / Type Validation     │
│  3. Guards & @Roles (RBAC)            │ │  3. Exponential Backoff Retry │
│  4. @Throttle (Sliding Window)        │ │  4. Exception Mapping         │
│  5. DTO & Parameter Validation        │ │  5. Reply & DLQ Routing       │
└───────────────────┬───────────────────┘ └───────────────┬───────────────┘
                    │                                     │
                    └──────────────────┬──────────────────┘
                                       ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                        @Module & DI Container                           │
│   @Controller (@Endpoint, @Subscribe)  ·  Providers (Services, Stores)  │
│   Built-in Injectables: Logger · Publisher · Events · WebSocketHub      │
│                         Metrics · HealthRegistry · RequestContext       │
└─────────────────────────────────────────────────────────────────────────┘
```

### Core Building Blocks

| Concept | Decorator / Class | Role |
| --- | --- | --- |
| **Module** | `@Module(...)` | Groups related `providers` and `controllers`, imports other modules, and controls public visibility via `exports` and `global_`. |
| **Provider** | Plain class or `provide(...)` | Any service, repository, client, or value resolved by constructor type hints under `SINGLETON`, `REQUEST`, or `TRANSIENT` scope. |
| **Controller** | `@Controller("prefix")` | Groups RPC `@Endpoint("name")` actions (`prefix.name`) and broker `@Subscribe("topic")` handlers. |
| **DTO** | `class MyDto(Dto)` | Validates, trims, and coerces incoming payloads using Pydantic v2 with structured 400 error details. |
| **Middleware** | `class MyMw(Middleware)` | Wraps endpoint execution in an onion pipeline (`before -> await next() -> after`) for timing, caching, or context enrichment. |
| **Guard** | `class MyGuard(Guard)` | Authorizes requests (`can_activate(ctx)`) before throttling or DTO validation runs; pairs with `@Public()` and `@Roles(...)`. |
| **Transport** | `HTTP`, `WebSocket`, `GRPC`, `MQTT`, `Kafka`, `RabbitMQ`, `Redis`, `NATS` | Configured declaratively in `EventStackConfig(transports={...})` and managed automatically by `EventStack.lifespan()`. |

## Built-In Injectable Services

When `EventStack` initializes your root module, the DI container automatically registers framework services that any provider, controller, guard, or middleware can request in its `__init__`:

- `Logger` — Contextual structured logger automatically named after the consuming class (e.g., `"UsersService"`).
- `Publisher` — Publishes messages to configured message brokers (`await self.publisher.publish("topic", payload)`).
- `Events` — Emits Server-Sent Events to broadcast or named channels (`await self.events.emit(data, channel="user:7")`).
- `WebSocketHub` — Manages active WebSocket connections, room memberships, and server-push broadcasts.
- `Metrics` — Thread-safe Prometheus registry for custom counters, gauges, and summary observations.
- `HealthRegistry` — Programmatic access to liveness and `@HealthCheck` readiness checks.
- `Container` — Direct access to the active DI container for dynamic resolution or manual `async with container.scope():` blocks.
- `RequestContext` — Active request metadata (`action`, `request_id`, `transport`, `headers`, `data`, `user`, `roles`, `state`).

## Next Steps

<CardGrid :cols="2">
  <DocCard
    title="Installation & Extras"
    description="Install EventStack with pip or uv and choose only the transport drivers your service requires."
    href="/getting-started/installation"
  />
  <DocCard
    title="Quickstart"
    description="Create your first project with the EventStack CLI, run with live reload, and open EventStack Studio."
    href="/getting-started/quickstart"
  />
</CardGrid>

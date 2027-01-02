<p align="center">
  <img src="https://raw.githubusercontent.com/eliasguralnik/EventStack/main/assets/banner.png" alt="EventStack — Modular Async Python Framework" width="100%" />
</p>

<p align="center">
  <a href="https://pypi.org/project/eventstack/"><img src="https://img.shields.io/pypi/v/eventstack?style=flat-square&logo=pypi&logoColor=white&label=PyPI&labelColor=181a1f&color=ff6c37" alt="PyPI version" /></a>&nbsp;
  <a href="https://pypi.org/project/eventstack/"><img src="https://img.shields.io/pypi/pyversions/eventstack?style=flat-square&logo=python&logoColor=white&label=Python&labelColor=181a1f&color=38bdf8" alt="Python versions" /></a>&nbsp;
  <a href="https://github.com/eliasguralnik/EventStack/actions/workflows/release.yml"><img src="https://img.shields.io/github/actions/workflow/status/eliasguralnik/EventStack/release.yml?branch=main&style=flat-square&logo=githubactions&logoColor=white&label=CI&labelColor=181a1f&color=34d399" alt="CI" /></a>&nbsp;
  <a href="https://github.com/eliasguralnik/EventStack/blob/main/LICENSE"><img src="https://img.shields.io/github/license/eliasguralnik/EventStack?style=flat-square&label=License&labelColor=181a1f&color=a78bfa" alt="MIT License" /></a>
</p>

<p align="center">
  <strong>Stop gluing together 7 libraries to build a production async Python backend.</strong><br />
  EventStack gives Python a clean, NestJS-inspired architecture where one module serves HTTP, SSE, WebSocket, gRPC, and message brokers — with only 2 core dependencies.
</p>

---

## Why EventStack?

Most Python backends start simple and quickly turn into a fragile mix of an HTTP framework, a separate WebSocket setup, a broker client, a rate-limiter, a cron library, a metrics package, and manual dependency wiring — duplicating validation, auth, and error handling across every layer.

EventStack replaces that glue with one cohesive stack:

- **Write once, expose everywhere** — The same typed handler can answer HTTP RPC, WebSocket, gRPC, and broker topics (`MQTT`, `Kafka`, `RabbitMQ`, `Redis`, `NATS`) with shared DTO validation, guards, and error handling.
- **Production-ready, zero bloat** — Constructor DI, modules, guards, `@Roles`, `@Throttle`, `@Cron`, `/health`, `/ready`, and Prometheus `/metrics` are built in — with only `pydantic` and `python-dotenv` in the core.
- **Built for teams & fast iteration** — Clean module boundaries, swappable providers, in-process `TestStack` testing, CLI generators, and **EventStack Studio** to inspect and test every protocol in one UI.

---

## A Simple Example

```python
from eventstack import Controller, Dto, Endpoint, EventStack, EventStackConfig, HTTP, Module


class CreateUserDto(Dto):
    name: str
    email: str


class UsersService:
    async def create(self, dto: CreateUserDto) -> dict:
        return {"id": "u_1", "name": dto.name, "email": dto.email}


@Controller("users")
class UsersController:
    def __init__(self, users: UsersService):
        self.users = users

    @Endpoint("create")
    async def create(self, dto: CreateUserDto) -> dict:
        return await self.users.create(dto)


@Module(providers=[UsersService], controllers=[UsersController])
class AppModule:
    pass


config = EventStackConfig(transports={"api": HTTP(port=8000)})

if __name__ == "__main__":
    EventStack(AppModule, config=config).run()
```

Add `WebSocket()`, `GRPC()`, `MQTT()`, or `Kafka()` to `transports` and your module works across those protocols too — without rewriting your handlers.

---

## Quickstart

Requires **Python 3.11+**.

```sh
pip install eventstack
eventstack new my-app
cd my-app
eventstack add http
eventstack g module users
eventstack start dev
```

> Already inside an empty directory? Run `eventstack init`. Using `uv`? Run `uvx eventstack new my-app`.

---

## What's Included

| Area | Included |
| --- | --- |
| **Architecture** | Modular DI, scopes & custom providers |
| **API & Security** | DTO validation, guards, roles, middleware, CORS & rate limiting |
| **RPC & Realtime** | HTTP, Server-Sent Events, WebSocket & gRPC |
| **Message Brokers** | MQTT, Kafka, RabbitMQ, Redis & NATS (with retries & DLQ) |
| **Operations** | Structured logging, health checks, Prometheus metrics & cron jobs |
| **DX & Testing** | CLI generators, live reload, in-process testing & Studio UI |

---

## CLI

```sh
eventstack new my-app           # Create a new project (or `eventstack init`)
eventstack add http mqtt        # Install transport extras & update config.py
eventstack g module users       # Generate module, controller, service, subscriber, dto, guard, middleware
eventstack start dev            # Run with live reload
eventstack start test           # Run tests
eventstack studio               # Open EventStack Studio UI
eventstack routes               # Inspect all registered endpoints & subscriptions
```

---

## Optional Transports

Install only what you use:

```sh
pip install "eventstack[http,websocket,mqtt]"
# or everything:
pip install "eventstack[all]"
```

Available extras: `http` · `websocket` · `grpc` · `mqtt` · `kafka` · `rabbit` · `redis` · `nats` · `all`

---

## Documentation

Full guides, API references, and examples for every feature are available in the **[EventStack Documentation](https://eliasguralnik.github.io/EventStack/)**.

---

## Author & Links

Created and maintained by **[Elias Guralnik](https://github.com/eliasguralnik)** ([contact@guralnik.dev](mailto:contact@guralnik.dev)).

[Documentation](https://eliasguralnik.github.io/EventStack/) · [Changelog](CHANGELOG.md) · [Security Policy](SECURITY.md) · [MIT License](LICENSE)

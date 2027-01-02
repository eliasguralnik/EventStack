---
title: CLI & Code Generators
description: Complete reference for every eventstack CLI command, route introspection, environment check, and all 7 module and component code generators.
---

# CLI & Code Generators

<p class="es-lead">
  The <code>eventstack</code> CLI scaffolds projects, installs protocol extras, runs isolated live-reload dev servers and test suites, validates environment configuration, inspects routes and JSON schemas, launches Studio, and generates boilerplate-free components.
</p>

## Command Overview

| Command | Summary |
| --- | --- |
| `eventstack new <directory>` | Create a new EventStack project in `<directory>` with `main.py`, `config.py`, `main_module.py`, `modules/`, `tests/test_app.py`, `pyproject.toml`, and `.gitignore`. |
| `eventstack init` | Initialize an EventStack project in the current empty directory. |
| `eventstack add <protocols...>` | Install one or more transport extras via `uv add` (`http`, `sse`, `websocket`/`ws`, `grpc`, `mqtt`, `kafka`, `rabbit`/`rabbitmq`, `redis`, `nats`, `all`) and update starter `config.py`. |
| `eventstack start` | Execute `main.py` once in production/default mode (auto-detects local `.venv` Python). |
| `eventstack start dev` / `eventstack dev` | Run `main.py` under an isolated file watcher (`*.py`, `.env`) with `stage.DEV` active and fresh bytecode cache per reload. |
| `eventstack start test` | Run `@describe`/`@should` specs and `unittest` cases in `tests/` with `stage.TEST` active (non-zero exit on failure or empty suite). |
| `eventstack env check` | Validate `config.py` (`config = EventStackConfig(...)`) and all `env()` / `env_prefix` bindings without starting transports. |
| `eventstack routes [--json]` | Print a formatted table (or `--json` object) of all registered RPC endpoints, `@Subscribe` topics, and HTTP listeners. |
| `eventstack schema` | Print the full auto-generated JSON-Schema manifest to `stdout`. |
| `eventstack studio` | Launch the local EventStack Studio interactive UI (`http://127.0.0.1:4200` by default). |
| `eventstack generate <kind> <name>` (`g`) | Scaffold a `module`, `controller`, `service`, `subscriber`, `dto`, `guard`, or `middleware`. |

---

## Route & Subscription Introspection (`eventstack routes`)

Inspect your entire application's effective wiring — including inherited controller guards, roles, middleware, DTOs, transport filters, effective broker retries, and resolved DLQ topics — right from the terminal:

::: code-group

```sh [Human-Readable Table]
eventstack routes
# Optional custom paths:
# eventstack routes --config app/config.py --module app/main_module.py
```

```text [Terminal Output]
RPC Endpoints (2)
  users.create  dto=CreateUserDto  guards=AuthGuard  roles=admin,moderator  middleware=TimingMw  transport=api
  users.login   [PUBLIC]

Subscriptions (1)
  orders/created  broker=broker  reply=orders/ack  retries=3  dlq=orders/created.dlq

HTTP Listeners (1)
  api (http://127.0.0.1:8000): POST /rpc, GET /health, GET /ready, GET /events  cors=on
```

```sh [Machine-Readable JSON]
eventstack routes --json
```

:::

`load_project_app()` locates `MainModule` in `main_module.py` (or automatically selects the single `@Module`-decorated class in the file if named differently, such as `AppModule`).

---

## All 7 Code Generators (`eventstack generate` / `g`)

EventStack includes **7 generators** supporting both full names and short aliases, kebab-case (`order-items`) or snake_case (`order_items`) identifiers, and **both global and module-scoped target paths**!

### Generator Reference Table

| Kind | Alias | Global Command (`<name>`) | Global Output Path | Module-Scoped (`<mod>/<name>`) | Module-Scoped Output Path |
| --- | --- | --- | --- | --- | --- |
| `module` | `m` | `eventstack g m users` | `modules/users/{module,controller,service}.py` + `tests/test_users.py` + registers in `main_module.py` | — | — |
| `controller` | `c` | `eventstack g c billing` | `controllers/billing_controller.py` (`BillingController`) | `eventstack g c users/admin` | `modules/users/admin_controller.py` (`AdminController`) |
| `service` | `s` | `eventstack g s email` | `services/email_service.py` (`EmailService`) | `eventstack g s users/token` | `modules/users/token_service.py` (`TokenService`) |
| `subscriber` | `sub` | `eventstack g sub orders` | `subscribers/orders_subscriber.py` (`OrdersSubscriber`) | `eventstack g sub users/events` | `modules/users/events_subscriber.py` (`EventsSubscriber`) |
| `dto` | `dto` | `eventstack g dto create-user` | `dtos/create_user_dto.py` (`CreateUserDto`) | `eventstack g dto users/update-user` | `modules/users/dto/update_user_dto.py` (`UpdateUserDto`) |
| `guard` | `gu` | `eventstack g gu auth` | `guards/auth_guard.py` (`AuthGuard`) | `eventstack g gu users/owner` | `modules/users/guards/owner_guard.py` (`OwnerGuard`) |
| `middleware` | `mw` | `eventstack g mw timing` | `middleware/timing_middleware.py` (`TimingMiddleware`) | `eventstack g mw users/audit` | `modules/users/middleware/audit_middleware.py` (`AuditMiddleware`) |

### Smart Generator Safeguards

1. **Automatic Suffix Deduplication:** Running `eventstack g gu auth_guard` or `eventstack g gu auth` both produce `guards/auth_guard.py` (`class AuthGuard(Guard)`) — never `auth_guard_guard.py`.
2. **Atomic Module Registration:** `eventstack g module <name>` stages the updated `main_module.py` in a temporary directory, verifies it compiles with `compile(...)`, writes all module files and `tests/test_<name>.py` exclusively (`"x"` mode), and rolls back cleanly if any file error occurs.
3. **Zero Overwrites & Symlink Safety:** Generators never overwrite existing files and refuse to traverse symlinks or `../` path escapes.
4. **Automatic Package Initialization:** When creating subdirectories like `guards/` or `modules/users/dto/`, EventStack creates `__init__.py` automatically if missing.

### Generated Templates Preview

::: code-group

```python [Guard (g gu auth)]
from eventstack import Guard, RequestContext


class AuthGuard(Guard):
    async def can_activate(self, ctx: RequestContext) -> bool:
        return True
```

```python [Middleware (g mw timing)]
from eventstack import Middleware, RequestContext


class TimingMiddleware(Middleware):
    async def handle(self, ctx: RequestContext, next):
        return await next()
```

```python [DTO (g dto create-user)]
from eventstack.dto import Dto, Field


class CreateUserDto(Dto):
    name: str = Field(min_length=1)
```

```python [Subscriber (g sub orders)]
from eventstack import Subscribe
from eventstack.api import Controller


@Controller("orders")
class OrdersSubscriber:
    @Subscribe("orders/events")
    async def on_event(self, payload: dict) -> None:
        pass
```

:::

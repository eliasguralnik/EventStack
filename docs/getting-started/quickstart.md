---
title: Quickstart
description: Scaffold a new EventStack project, generate a feature module, run with live reload, and test endpoints in Studio.
---

# Quickstart

<p class="es-lead">
  Go from an empty terminal to a running, tested, multi-protocol EventStack application in two minutes.
</p>

## 1. Create a New Project

Use `eventstack new <directory>` to scaffold a fresh project, or `eventstack init` if you are already inside an empty directory:

::: code-group

```sh [New Directory]
eventstack new my-app
cd my-app
```

```sh [Existing Empty Directory]
mkdir my-app && cd my-app
eventstack init
```

```sh [Using uvx]
uvx eventstack new my-app
cd my-app
```

:::

### Generated Project Structure

EventStack creates a clean, modular layout with zero boilerplate clutter:

```text
my-app/
├── .gitignore          # Ignores .venv/, __pycache__/, and .env
├── pyproject.toml      # Python >=3.11 project manifest
├── main.py             # Entrypoint: EventStack(MainModule, config=config).run()
├── config.py           # Typed EventStackConfig (transports, logging, guards, etc.)
├── main_module.py      # Root @Module importing your feature modules
├── modules/
│   └── __init__.py     # Feature modules live under modules/<name>/
└── tests/
    └── test_app.py     # Starter in-process TestStack specification
```

Let's inspect the three core starter files:

::: code-group

```python [main.py]
from eventstack import EventStack

from config import config
from main_module import MainModule


if __name__ == "__main__":
    EventStack(MainModule, config=config).run()
```

```python [config.py]
import eventstack as es

# Optional prefix: es.MQTT(env_prefix="DEVICE")
# Custom names: es.MQTT(host=es.env("DEVICE_HOST"), port=es.env("PORT", default=1883))


config = es.EventStackConfig(
    transports={
        # eventstack: transports
    },
)
```

```python [main_module.py]
from eventstack import Module

# eventstack: imports


@Module(imports=[
    # eventstack: modules
])
class MainModule:
    pass
```

:::

## 2. Add an HTTP Transport

Add the `http` protocol extra (or `sse` if you also want Server-Sent Events enabled right away):

```sh
eventstack add http
```

Your `config.py` now includes `"http": es.HTTP()` listening on `127.0.0.1:8000`.

## 3. Generate a Feature Module

Generate a `users` module with `eventstack generate module` (or its shorthand `eventstack g m`):

```sh
eventstack g module users
```

This single command:
1. Creates `modules/users/service.py` (`UsersService`), `modules/users/controller.py` (`UsersController` with `@Controller("users")` and `@Endpoint("hello")`), and `modules/users/module.py` (`UsersModule`).
2. Registers `UsersModule` inside `MainModule` in `main_module.py`.
3. Generates an in-process test suite in `tests/test_users.py`.

::: code-group

```python [modules/users/service.py]
class UsersService:
    def hello(self, name: str) -> str:
        return f"Hello, {name}!"
```

```python [modules/users/controller.py]
from eventstack.api import Controller, Endpoint

from .service import UsersService


@Controller("users")
class UsersController:
    def __init__(self, service: UsersService):
        self.service = service

    @Endpoint("hello")
    async def hello(self, name: str) -> str:
        return self.service.hello(name)
```

```python [modules/users/module.py]
from eventstack import Module

from .controller import UsersController
from .service import UsersService


@Module(providers=[UsersService], controllers=[UsersController])
class UsersModule:
    pass
```

:::

## 4. Run the Application

EventStack provides three execution modes through `eventstack start`:

### Development Mode (Live Reload)

```sh
eventstack start dev
# Alias: eventstack dev
```

What happens under the hood in `dev` mode:
- Automatically activates `stage.DEV` (enabling `DEBUG` logs, code-snippet tracebacks, and `GET /schema` + `GET /docs`).
- Watches all `*.py` files and `.env` every `300ms` (ignoring `.venv`, `__pycache__`, `node_modules`, `build`, and `dist`).
- Runs the worker subprocess with an isolated temporary `pycache_prefix` so rapid edits never load stale `.pyc` bytecode.
- Stays alive if your code raises a syntax or startup error — simply save your fix and the worker restarts cleanly after running shutdown hooks.

### Production Mode (Single Run)

```sh
eventstack start
```

Runs `main.py` directly (defaulting to `stage.PROD` unless `STAGE` or `EVENTSTACK_STAGE` is set) and handles `SIGINT` / `SIGTERM` for graceful shutdown across all transports and `@OnShutdown` hooks.

::: tip Virtual Environment Auto-Detection
If `eventstack` is installed globally on your machine while optional drivers (like `aiohttp` or `faststream`) are installed inside your project's `.venv`, `eventstack start` automatically detects and executes `.venv/bin/python` (or `.venv\Scripts\python.exe` on Windows).
:::

### Call Your Endpoint

While `eventstack start dev` is running, send a JSON-RPC request to `POST /rpc`:

```sh
curl -X POST http://127.0.0.1:8000/rpc \
  -H "Content-Type: application/json" \
  -d '{"id": "1", "action": "users.hello", "data": {"name": "Elias"}}'
```

Response (`200 OK`):

```json
{
  "id": "1",
  "success": true,
  "data": "Hello, Elias!",
  "error": null,
  "status": null,
  "code": null,
  "details": null
}
```

And check liveness and readiness probes (enabled on `HTTP` by default):

```sh
curl http://127.0.0.1:8000/health
# {"status": "ok", "uptime_s": 4.2}

curl http://127.0.0.1:8000/ready
# {"status": "ok", "checks": {}}
```

## 5. Run Your Tests & Open Studio

Run the test runner across `tests/`:

```sh
eventstack start test
```

```text
  App
    ✓ should wire the application (2ms)

  UsersModule
    ✓ should greet a user (1ms)

  2 passed in 3ms
```

Or launch **EventStack Studio** to explore your schema, test RPC actions, simulate role tokens, and emit broker/SSE events visually:

```sh
eventstack studio
# EventStack Studio -> http://127.0.0.1:4200
```

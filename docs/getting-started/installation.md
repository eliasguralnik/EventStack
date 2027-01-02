---
title: Installation & Extras
description: Install EventStack core and optional transport drivers with pip, uv, or eventstack add.
---

# Installation & Extras

<p class="es-lead">
  EventStack requires <strong>Python 3.11 or newer</strong> (3.11, 3.12, and 3.13 are officially supported and tested) and ships with PEP 561 static type annotations (<code>py.typed</code>) out of the box.
</p>

## Core Installation

Installing `eventstack` without extras installs **only two runtime dependencies**: `pydantic>=2,<3` and `python-dotenv>=1,<2`.

::: code-group

```sh [pip]
pip install eventstack
```

```sh [uv]
uv add eventstack
```

```sh [uvx (No Global Install)]
uvx eventstack new my-app
```

:::

The core package includes:
- Dependency Injection (`@Module`, `Container`, `provide`, `Scope`)
- Controllers, Endpoints, DTOs, Exceptions, Guards, `@Roles`, Middleware, and `@Throttle`
- Lifecycle hooks (`@OnStartup`, `@OnShutdown`, `@Interval`, `@Cron`)
- Structured `Logger`, `@Log`, `@HealthCheck`, and Prometheus `Metrics`
- `eventstack` CLI, all 7 code generators, **EventStack Studio** (`eventstack studio`), and `TestStack`

## Optional Transport Extras

Network servers and message broker drivers are packaged as optional extras so production images only contain the libraries you actually deploy.

::: code-group

```sh [pip]
# Install specific transports
pip install "eventstack[http,websocket,mqtt]"

# Or install every supported transport at once
pip install "eventstack[all]"
```

```sh [uv]
# Install specific transports
uv add "eventstack[http,websocket,mqtt]"

# Or install every supported transport at once
uv add "eventstack[all]"
```

```sh [EventStack CLI]
# Inside an EventStack uv project: updates pyproject.toml AND starter config.py
eventstack add http websocket mqtt
```

:::

### Extras Reference Table

| Extra | CLI `add` Aliases | Underlying Driver Package | Config Class |
| --- | --- | --- | --- |
| `http` | `http`, `sse` | `aiohttp>=3.10,<4` | `HTTP(...)` |
| `websocket` | `websocket`, `ws` | `websockets>=14` | `WebSocket(...)` |
| `grpc` | `grpc` | `grpcio>=1.60,<2` | `GRPC(...)` |
| `mqtt` | `mqtt` | `faststream[mqtt]>=0.7,<0.8` | `MQTT(...)` |
| `kafka` | `kafka` | `faststream[kafka]>=0.7,<0.8` | `Kafka(...)` |
| `rabbit` | `rabbit`, `rabbitmq` | `faststream[rabbit]>=0.7,<0.8` | `RabbitMQ(...)` |
| `redis` | `redis` | `faststream[redis]>=0.7,<0.8` | `Redis(...)` |
| `nats` | `nats` | `faststream[nats]>=0.7,<0.8` | `NATS(...)` |
| `all` | `all` | All of the drivers above | All transports |

::: tip Automatic Missing-Driver Hints
If you configure a transport in `EventStackConfig` whose optional driver is not installed yet, `EventStack` catches the `ImportError` during startup and raises an actionable message telling you the exact command to run — for example:
`RuntimeError: Cannot load broker. Run eventstack add rabbit`
:::

## Adding Transports with `eventstack add`

In projects created with `eventstack new` or `eventstack init` (managed by `uv`), `eventstack add` performs two steps atomically:

1. Merges the new extras into your existing `eventstack[...]` dependency in `pyproject.toml` and runs `uv add`.
2. If `config.py` still contains the `# eventstack: transports` marker from the starter template, inserts the corresponding transport entry automatically.

```sh
# Installs eventstack[http] and configures "http": es.HTTP(sse=True) in config.py
eventstack add sse

# Installs eventstack[http,mqtt,websocket] (deduplicating existing extras)
eventstack add mqtt ws
```

::: info Custom `config.py` Safety
If you have customized `config.py` and removed the `# eventstack: transports` marker, `eventstack add` still installs the Python dependencies cleanly via `uv add` and leaves your `config.py` untouched.
:::

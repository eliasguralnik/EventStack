---
title: Configuration & Stages
description: Configure EventStackConfig, bind .env and environment variables with env() and env_prefix, manage runtime stages, and validate settings in CI.
---

# Configuration & Stages

<p class="es-lead">
  EventStack treats configuration as strict, immutable, validated data. Missing variables, malformed ports, duplicate server listeners, and typos fail fast before any socket or broker connection opens.
</p>

## `EventStackConfig`

`EventStackConfig` is an immutable (`frozen=True`), strict (`strict=True`, `extra="forbid"`) Pydantic model passed to `EventStack(RootModule, config=config)`.

```python [config.py]
from eventstack import (
    CORS,
    EventStackConfig,
    HTTP,
    Logging,
    MQTT,
    Studio,
    ThrottleConfig,
    WebSocket,
    env,
)

config = EventStackConfig(
    default_broker="mqtt",
    logging=Logging(env_prefix="LOG"),
    studio=Studio(port=4200),
    throttle=ThrottleConfig(limit=120, window=60.0),
    exceptions={},
    guards=[],
    middleware=[],
    transports={
        "api": HTTP(
            host="0.0.0.0",
            port=env("PORT", default=8000),
            sse=True,
            metrics=True,
            cors=CORS(origins=["https://app.example.com"], credentials=True),
        ),
        "ws": WebSocket(port=8765),
        "mqtt": MQTT(env_prefix="MQTT", retries=3, dlq="{topic}.dlq"),
    },
)
```

### `EventStackConfig` Fields

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `transports` | `dict[Name, Transport]` | `{}` | Named server and broker transports (`HTTP`, `WebSocket`, `GRPC`, `MQTT`, `Kafka`, `RabbitMQ`, `Redis`, `NATS`). |
| `default_broker` | `Name \| None` | `None` | Default broker key used by `@Subscribe`, `@Publish`, and `Publisher` when multiple brokers are configured and `broker=` is omitted. |
| `logging` | `Logging \| None` | `None` | Global structured logging configuration (level, `"pretty"` vs `"json"`, redaction, per-component levels, `on_error`). |
| `throttle` | `ThrottleConfig \| None` | `None` | Global sliding-window rate limit applied to all endpoints unless overridden or disabled via `@Throttle(...)`. |
| `exceptions` | `dict[type[BaseException], Any]` | `{}` | Domain exception mappers (MRO-resolved) translating custom exceptions into `EventStackException` responses. |
| `guards` | `list[type[Guard] \| Guard]` | `[]` | Global guards executed before controller and endpoint guards (skipped on `@Public()` routes). |
| `middleware` | `list[type[Middleware] \| Middleware]` | `[]` | Global middleware wrapping every RPC dispatch at the outermost layer of the onion pipeline. |
| `studio` | `Studio` | `Studio()` | Host, port (`127.0.0.1:4200`), and optional `token_factory` for `eventstack studio`. |

::: warning Built-In Structural Validations
`EventStackConfig` enforces three safety invariants at construction time:
1. **No duplicate server addresses:** Two `Server` transports (`HTTP`, `WebSocket`, `GRPC`) cannot bind the same `(host, port)` pair.
2. **Valid `default_broker`:** If `default_broker` is set, it must reference a key in `transports` that is a `Broker` (not an `HTTP` or `WebSocket` server).
3. **Secret hiding in errors:** `hide_input_in_errors=True` ensures sensitive values (passwords, broker URLs) are never echoed in validation tracebacks.
:::

## Environment Variables & `.env`

Every transport and settings class (`HTTP`, `WebSocket`, `GRPC`, `MQTT`, `Kafka`, `RabbitMQ`, `Redis`, `NATS`, `CORS`, `Logging`, `Studio`, `ThrottleConfig`) inherits from `EnvironmentSettings`, giving you two clean ways to bind configuration from `os.environ` and `.env`.

### How `.env` Is Located

EventStack resolves `.env` deterministically without mutating `os.environ`:
1. If `__main__.__file__` is `main.py`, EventStack reads the `.env` file located in the **same directory as `main.py`**.
2. Otherwise, it reads `.env` from the current working directory (`Path.cwd() / ".env"`).
3. Real process environment variables (`os.environ`) **always take precedence** over values in `.env`.

### Explicit Binding with `env()`

Use `env(name, *, default=...)` to bind an individual field to a specific environment variable name:

```python
from eventstack import HTTP, MQTT, env

# Required variable (fails if BROKER_HOST is unset or empty)
broker = MQTT(
    host=env("BROKER_HOST"),
    port=env("BROKER_PORT", default=1883),
)

# Note: eventstack.env is also directly callable as a module!
import eventstack.env as es_env
api = HTTP(port=es_env("API_PORT", default=8000))
```

::: danger No Silent Fallbacks on Malformed Values
`default=` is **only** used when the environment variable is completely unset. If `BROKER_PORT` is set to `""`, `"abc"`, or `"99999"`, EventStack **never** silently falls back to `1883` — it raises an explicit `ValueError` so misconfigured production variables are caught immediately.
:::

### Automatic Prefix Binding with `env_prefix`

Pass `env_prefix="PREFIX"` to bind every un-specified field on a settings model to `<PREFIX>_<FIELD_UPPER>`:

::: code-group

```ini [.env]
MQTT_HOST=broker.internal
MQTT_PORT=8883
MQTT_TLS=true
MQTT_USERNAME=device-gateway
MQTT_PASSWORD=s3cr3t-password

KAFKA_BOOTSTRAP_SERVERS=["kafka-1:9092", "kafka-2:9092"]
KAFKA_GROUP_ID=billing-workers
```

```python [config.py]
from eventstack import EventStackConfig, Kafka, MQTT, env

config = EventStackConfig(
    default_broker="mqtt",
    transports={
        # Reads MQTT_HOST, MQTT_PORT, MQTT_TLS, MQTT_USERNAME, MQTT_PASSWORD
        "mqtt": MQTT(env_prefix="MQTT"),

        # Reads KAFKA_BOOTSTRAP_SERVERS (JSON array) and KAFKA_GROUP_ID,
        # while explicitly overriding retries in Python:
        "kafka": Kafka(env_prefix="KAFKA", retries=3),
    },
)
```

:::

#### Type Coercion Rules for Environment Variables

| Target Field Type | Accepted String Format | Examples |
| --- | --- | --- |
| `str` / `Host` / `Name` | Non-empty string | `broker.internal` |
| `int` / `Port` | Signed base-10 integer (`1..65535` for `Port`) | `8000`, `1883` |
| `bool` | Case-insensitive `true`, `false`, `1`, `0` | `true`, `1`, `FALSE`, `0` |
| `list[str]` | Valid JSON array of strings | `["a:9092", "b:9092"]` |
| `SecretStr` | Non-empty string (automatically wrapped & masked in `repr`) | `amqp://user:pass@host:5672/` |

### Validating Config in CI (`eventstack env check`)

Before deploying or starting containers, validate `config.py` and all environment bindings without opening any network listeners:

```sh
eventstack env check
# Environment and configuration OK
```

If variables are missing or invalid, `eventstack env check` exits with status code `1` and lists every failing variable at once:

```text
Configuration error: Environment errors:
  MQTT_HOST (host) is required
  MQTT_PORT (port) requires an integer from 1 to 65535
```

## Runtime Stages (`stage`)

Import `stage` from `eventstack` (or `eventstack.env`) to inspect or control the active runtime environment(s).

```python
from eventstack import stage
```

### Built-In Stages & Automatic Detection

EventStack ships with four pre-registered stages:

| Constant | String Value | Automatic Activation & Framework Behavior |
| --- | --- | --- |
| `stage.DEV` | `"dev"` | Activated by `eventstack start dev`, `eventstack dev`, or `eventstack studio`. Sets default log level to `DEBUG`, shows rich code tracebacks, enables `@Log(flow=True)`, and exposes `GET /schema` & `GET /docs` on `HTTP`. |
| `stage.TEST` | `"test"` | Activated by `eventstack start test`. Suppresses startup banners and sets default log level to `WARNING` for clean test output. |
| `stage.STAGING` | `"staging"` | Activated via `STAGE=staging` or `EVENTSTACK_STAGE=staging`. Default log level `INFO`. |
| `stage.PROD` | `"prod"` | **Default fallback** when no stage variable or CLI flag is active. Default log level `INFO`, concise single-line exception summaries, `GET /schema` disabled by default. |

#### Detection Precedence

When `stage.get()` or `stage.has(...)` is evaluated without an explicit `stage.set(...)` override, EventStack checks in order:
1. `os.environ["EVENTSTACK_STAGE"]` or `os.environ["STAGE"]`
2. `.env` `EVENTSTACK_STAGE` or `STAGE`
3. `_EVENTSTACK_TEST == "1"` -> `{"test"}`
4. `_EVENTSTACK_DEV == "1"` -> `{"dev"}`
5. Fallback -> `{"prod"}`

Multiple comma-separated stages can be active simultaneously — for example: `STAGE="staging, canary"`.

### Querying, Mutating & Creating Custom Stages

```python
from eventstack import stage

# Check if at least one listed stage is active (OR semantics)
if stage.has(stage.DEV, stage.STAGING):
    ...

# Membership shorthand
if stage.PROD in stage:
    ...

# Inspect all active stages -> frozenset({'prod'})
active = stage.get()

# Register custom feature/diagnostic stages before using them
stage.create("canary", "mqtt_debug")
assert stage.CANARY == "canary"          # Dynamic uppercase attribute!
assert stage.MQTT_DEBUG == "mqtt_debug"

# Activate / deactivate stages programmatically
stage.set(stage.DEV, stage.MQTT_DEBUG)
stage.unset(stage.MQTT_DEBUG)

# Deactivate all stages or reset to defaults (useful in test tearDown)
stage.unset_all()
stage.reset()
```

::: tip Typo Protection
Passing an unregistered stage name to `stage.has("dve")`, `stage.set("dve")`, or `Logger(..., stage="dve")` immediately raises a `ValueError` listing all known stages, preventing silent dead-code bugs from misspelled environment names. Fix it or register custom stages first with `stage.create(...)`.
:::

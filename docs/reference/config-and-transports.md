---
title: Config & Transports Schema
description: Field-by-field configuration reference for EventStackConfig, Logging, Studio, ThrottleConfig, CORS, HTTP, WebSocket, GRPC, MQTT, Kafka, RabbitMQ, Redis, and NATS.
---

# Config & Transports Schema

<p class="es-lead">
  Complete field-by-field schema reference for every configuration and transport class in EventStack v1.0.0. All settings classes enforce <code>strict=True</code>, <code>extra="forbid"</code>, <code>frozen=True</code>, and <code>hide_input_in_errors=True</code>.
</p>

::: tip Environment Binding Support
Every class below except top-level `EventStackConfig` inherits from `EnvironmentSettings` — meaning **every field** accepts `env("VAR_NAME", default=...)`, and passing `env_prefix="PREFIX"` binds all unspecified fields to `<PREFIX>_<FIELD_UPPER>`.
:::

## Core Configuration Classes

### `EventStackConfig`

| Field | Type | Default | Constraints / Notes |
| --- | --- | --- | --- |
| `default_broker` | `Name \| None` | `None` | Must match a configured `Broker` key in `transports` when set. |
| `logging` | `Logging \| None` | `None` | Applied globally via `Logger.configure(...)` on `EventStack` init. |
| `studio` | `Studio` | `Studio()` | Defaults for `eventstack studio`. |
| `throttle` | `ThrottleConfig \| None` | `None` | Global sliding-window rate limit for all RPC endpoints. |
| `exceptions` | `dict[type[BaseException], Any]` | `{}` | Values must be an `EventStackException` subclass or `Callable[[BaseException], EventStackException]`. |
| `guards` | `list[type[Guard] \| Guard]` | `[]` | Global guards (skipped on `@Public()` endpoints). |
| `middleware` | `list[type[Middleware] \| Middleware]` | `[]` | Global onion middleware wrapping every RPC dispatch. |
| `transports` | `dict[Name, Transport]` | `{}` | Values must be typed `Transport` instances; duplicate `(host, port)` server addresses are rejected. |

### `Logging`

| Field | Type | Default | Constraints / Notes |
| --- | --- | --- | --- |
| `level` | `str \| None` | `None` | Built-in (`DEBUG`, `INFO`, `SUCCESS`, `WARNING`, `ERROR`, `CRITICAL`) or registered custom level name. `None` uses stage default (`DEV`=`DEBUG`, `TEST`=`WARNING`, `PROD`/`STAGING`=`INFO`). |
| `format` | `"pretty" \| "json"` | `"pretty"` | Selects `PrettyFormatter` or `JsonFormatter` (suppresses startup banner when `"json"`). |
| `colors` | `bool \| None` | `None` | `None` auto-detects TTY + `NO_COLOR` / `FORCE_COLOR`. |
| `hide` | `list[str]` | `[]` | Context names (e.g., `["HeartbeatService"]`) completely muted from output and `on_error`. |
| `levels` | `dict[str, str]` | `{}` | Per-component level overrides for both EventStack loggers (`"MQTT"`) and stdlib loggers (`"faststream"`). |
| `redact` | `list[str]` | `[]` | Additional case-insensitive substring keys masked as `"********"`. |
| `on_error` | `Callable[[dict[str, Any]], Any] \| None` | `None` | Invoked on `ERROR`/`CRITICAL` logs with `{level, context, message, request_id, fields, error}`. |
| `env_prefix` | `str \| None` | `None` | Prefix for automatic env lookup (e.g., `env_prefix="LOG"` -> `LOG_LEVEL`, `LOG_FORMAT`, `LOG_COLORS`). |

### `ThrottleConfig`

| Field | Type | Default | Constraints / Notes |
| --- | --- | --- | --- |
| `limit` | `int` | `60` | `>= 1`. Maximum requests allowed per bucket within `window`. |
| `window` | `float` | `60.0` | `> 0`. Sliding window length in seconds. |
| `message` | `str` | `"Too many requests"` | Error message returned on `429 TOO_MANY_REQUESTS`. |
| `env_prefix` | `str \| None` | `None` | Optional prefix for env resolution. |

### `Studio`

| Field | Type | Default | Constraints / Notes |
| --- | --- | --- | --- |
| `host` | `Host` | `"127.0.0.1"` | Bind address for `eventstack studio`. |
| `port` | `Port` | `4200` | TCP port (`1..65535`). |
| `token_factory` | `Callable[[str], str \| Awaitable[str]] \| None` | `None` | Optional sync/async callable taking `primary_role: str` and returning a real app auth token for 1-click Studio Auth. |
| `env_prefix` | `str \| None` | `None` | Optional prefix for env resolution. |

### `CORS`

| Field | Type | Default | Constraints / Notes |
| --- | --- | --- | --- |
| `origins` | `list[str]` | `["*"]` | Non-empty list; trailing slashes stripped automatically. Cannot contain `"*"` when `credentials=True`. |
| `methods` | `list[str]` | `["GET", "POST", "OPTIONS"]` | Returned in `Access-Control-Allow-Methods`. |
| `allow_headers` | `list[str]` | `["*"]` | Returned in `Access-Control-Allow-Headers` (echoes requested headers when `["*"]` and `credentials=True`). |
| `expose_headers` | `list[str]` | `[]` | Returned in `Access-Control-Expose-Headers` when non-empty. |
| `credentials` | `bool` | `False` | Emits `Access-Control-Allow-Credentials: true` when `True`. |
| `max_age` | `int` | `600` | `>= 0`. Preflight cache duration in seconds (`Access-Control-Max-Age`). |

---

## RPC Server Transports

All server transports require `eventstack[<extra>]` and inherit `host`, `timeout`, `shutdown_timeout`, and `env_prefix` from `Server`:

### `HTTP` (`eventstack[http]`)

| Field | Type | Default | Constraints / Notes |
| --- | --- | --- | --- |
| `host` | `Host` | `"127.0.0.1"` | Hostname or IP without scheme/port/whitespace. |
| `port` | `Port` | `8000` | `1..65535`. |
| `sse` | `bool` | `False` | Mounts `GET /events` Server-Sent Events stream when `True`. |
| `sse_guards` | `list[type[Guard] \| Guard]` | `[]` | Guards executed before opening `GET /events`. |
| `health` | `bool` | `True` | Mounts `GET /health` and `GET /ready` when `True`. |
| `metrics` | `bool` | `False` | Mounts `GET /metrics` (Prometheus `0.0.4`) when `True`. |
| `expose_schema` | `bool \| None` | `None` | Mounts `GET /schema` and `GET /docs`. `None` enables automatically only in `stage.DEV`. |
| `cors` | `CORS \| list[str] \| bool \| None` | `None` | `True` -> `CORS(origins=["*"])`; `[...]` -> `CORS(origins=[...])`; `False`/`None` -> disabled. |
| `max_body_size` | `int` | `1048576` | `>= 1` bytes (`1 MiB`). Larger bodies return `413 PAYLOAD_TOO_LARGE`. |
| `timeout` | `float \| None` | `30.0` | `> 0` seconds (`None` disables). Expired calls return `408 REQUEST_TIMEOUT`. |
| `shutdown_timeout` | `float` | `10.0` | `>= 0` seconds allowed for graceful HTTP runner shutdown. |

### `WebSocket` (`eventstack[websocket]`)

| Field | Type | Default | Constraints / Notes |
| --- | --- | --- | --- |
| `host` | `Host` | `"127.0.0.1"` | Bind address. |
| `port` | `Port` | `8765` | `1..65535`. |
| `origins` | `list[str] \| bool \| None` | `None` | Browser `Origin` validation (`None`/`False` blocks browser `Origin`; `True`/`["*"]` allows all; `[...]` allowlists). |
| `guards` | `list[type[Guard] \| Guard]` | `[]` | Connection handshake guards (`4401` on 401, `4403` otherwise). |
| `max_message_size` | `int` | `1048576` | `>= 1` bytes (`1 MiB`). |
| `ping_interval` | `float \| None` | `20.0` | `> 0` seconds between keepalive `PING` frames (`None` disables). |
| `ping_timeout` | `float \| None` | `20.0` | `> 0` seconds to await `PONG` response (`None` disables). |
| `timeout` | `float \| None` | `30.0` | `> 0` seconds per RPC call (`408 REQUEST_TIMEOUT`). |
| `shutdown_timeout` | `float` | `10.0` | `>= 0` seconds. |

### `GRPC` (`eventstack[grpc]`)

| Field | Type | Default | Constraints / Notes |
| --- | --- | --- | --- |
| `host` | `Host` | `"127.0.0.1"` | Bind address for `/eventstack.Dispatcher/Call`. |
| `port` | `Port` | `50051` | `1..65535`. |
| `timeout` | `float \| None` | `30.0` | `> 0` seconds per RPC call (`408 REQUEST_TIMEOUT`). |
| `shutdown_timeout` | `float` | `10.0` | `>= 0` seconds passed to `grpc.aio.Server.stop(grace)`. |

---

## Message Broker Transports

All broker transports inherit `retries: int = 0` (`>= 0`), `retry_delay: float = 0.5` (`>= 0`), `dlq: str | None = None` (supports `{topic}` interpolation), and `env_prefix: str | None = None` from `Broker`:

### `MQTT` (`eventstack[mqtt]`)

| Field | Type | Default | Constraints / Notes |
| --- | --- | --- | --- |
| `host` | `Host` | `"localhost"` | Broker hostname or IP. |
| `port` | `Port` | `1883` | `1..65535`. |
| `username` | `Name \| None` | `None` | Required whenever `password` is provided. |
| `password` | `SecretStr \| None` | `None` | Masked secret; setting `password` without `username` raises `ValueError`. |
| `client_id` | `str` | `""` | MQTT client identifier (`""` lets broker assign one). |
| `keepalive` | `int` | `60` | `0..65535` seconds. |
| `tls` | `bool` | `False` | Switches URI scheme to `mqtts://` and enables SSL in SASL security. |
| `retries` / `retry_delay` / `dlq` | `int` / `float` / `str \| None` | `0` / `0.5` / `None` | Default retry count, initial backoff seconds, and DLQ topic template. |

### `Kafka` (`eventstack[kafka]`)

| Field | Type | Default | Constraints / Notes |
| --- | --- | --- | --- |
| `bootstrap_servers` | `list[Name]` | `["localhost:9092"]` | Non-empty list (`min_length=1`); bindable via JSON array env var. |
| `group_id` | `Name \| None` | `None` | Consumer group ID passed to `client.subscriber(topic, group_id=...)`. |
| `retries` / `retry_delay` / `dlq` | `int` / `float` / `str \| None` | `0` / `0.5` / `None` | Default retry count, initial backoff seconds, and DLQ topic template. |

### `RabbitMQ` (`eventstack[rabbit]`)

| Field | Type | Default | Constraints / Notes |
| --- | --- | --- | --- |
| `url` | `SecretStr` | `SecretStr("amqp://guest:guest@localhost:5672/")` | `repr=False`. Validated for `amqp` or `amqps` scheme, non-empty hostname, and non-zero port. |
| `retries` / `retry_delay` / `dlq` | `int` / `float` / `str \| None` | `0` / `0.5` / `None` | Default retry count, initial backoff seconds, and DLQ topic template. |

### `Redis` (`eventstack[redis]`)

| Field | Type | Default | Constraints / Notes |
| --- | --- | --- | --- |
| `url` | `SecretStr` | `SecretStr("redis://localhost:6379")` | `repr=False`. Validated for `redis` or `rediss` scheme, non-empty hostname, and non-zero port. |
| `retries` / `retry_delay` / `dlq` | `int` / `float` / `str \| None` | `0` / `0.5` / `None` | Default retry count, initial backoff seconds, and DLQ topic template. |

### `NATS` (`eventstack[nats]`)

| Field | Type | Default | Constraints / Notes |
| --- | --- | --- | --- |
| `servers` | `list[Name]` | `["nats://localhost:4222"]` | `repr=False`, `min_length=1`; bindable via JSON array env var. |
| `retries` / `retry_delay` / `dlq` | `int` / `float` / `str \| None` | `0` / `0.5` / `None` | Default retry count, initial backoff seconds, and DLQ topic template. |

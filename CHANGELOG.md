## EventStack 1.0.0

- First stable release of EventStack.
- Refreshed `README.md` with project banner, quickstart, concise feature overview, CLI reference, and documentation links.
- Added `Documentation` URL to PyPI project metadata.

## EventStack 0.9.0

- Added rate limiting via `@Throttle(limit, window=60.0, *, key=..., message=...)`, `@Throttle(False)` opt-out, global `EventStackConfig(throttle=ThrottleConfig(...))`, DI-swappable `ThrottleStore` / `MemoryThrottleStore`, and standard `X-RateLimit-Limit`, `X-RateLimit-Remaining`, and `Retry-After` response headers.
- Added zero-dependency scheduled jobs via `@Cron(expression, *, tz=..., name=...)` supporting 5-field cron syntax, presets (`@hourly`, `@daily`, `@weekly`, `@monthly`, `@yearly`), and IANA timezones, exported alongside `Interval`, `OnStartup`, and `OnShutdown` at top-level.
- Added zero-dependency Prometheus metrics via `Metrics` (injectable custom counters/gauges/histograms, automatic RPC/subscription/SSE/WebSocket instrumentation), opt-in `HTTP(metrics=True)` exposing `GET /metrics`, and `TestStack.metrics()`.
- Added PEP 561 `py.typed` marker and complete PyPI package metadata (`license`, `authors`, `keywords`, `classifiers`, `urls`).
- Exported `Controller` and `Endpoint` directly from top-level `eventstack`.
- Added configurable `Server.shutdown_timeout` (default `10.0s`) for HTTP and gRPC graceful shutdown.
- Added end-to-end `X-Request-Id` correlation propagation and default HTTP security headers (`X-Content-Type-Options: nosniff`, `Cache-Control: no-store` on `/metrics`, `/schema`, and `/docs`).

## EventStack 0.8.3

- Redesigned EventStack Studio Auth & Roles panel as a centered modal dialog and fixed dark-mode number input controls.

## EventStack 0.8.2

- Upgraded EventStack Studio with a Postman-inspired design system, protocol badges across HTTP/WS/gRPC/MQTT/Kafka/RabbitMQ/Redis/NATS/SSE, live broker emit and SSE inspection, 1-click Role Token + Cookie Auth (`GET/POST /studio/auth`), and per-endpoint guard/auth visibility.
- Updated `eventstack new` / `init` templates to resolve the installed EventStack version dynamically.

## EventStack 0.8.1

- Restored backwards-compatible positional signature on messaging `bind()` alongside `SubscriptionRoute`.

## EventStack 0.8.0

- Added `eventstack routes` (`--json`), `eventstack schema`, and 7 CLI code generators (`g module`, `guard`, `middleware`, `dto`, `controller`, `service`, `subscriber`).
- Added automatic introspection schema (`GET /schema` in `DEV` stage) covering RPC endpoints, DTOs, guards, roles, subscriptions, and SSE.
- Added EventStack Studio (`eventstack studio`, `Studio(host=..., port=...)`) as a zero-dependency bundled Svelte 5 interactive API & messaging workbench.

## EventStack 0.7.0

- Added `CORS(...)` configuration for HTTP (`OPTIONS` preflight, error & SSE headers) and `WebSocket(origins=...)`.
- Added `@HealthCheck`, `HealthRegistry`, `GET /health` & `GET /ready` (`200`/`503`), and `TestStack.health()` / `.ready()`.
- Added body/message size limits (`HTTP(max_body_size=...)` -> `413`, `WebSocket(max_message_size=...)`) and `Server.timeout` -> `408` across HTTP, WebSocket, and gRPC.
- Added SSE channels (`Events.emit(..., channel=..., event=..., event_id=...)`) and `HTTP(sse_guards=[...])`.
- Added `WebSocketHub` (rooms, `join`/`leave`/`send`/`emit`/`broadcast`), heartbeat `ping_interval`/`ping_timeout`, and connection `guards`.
- Added `@Subscribe` DTO validation and broker- / decorator-level `retries`, `retry_delay`, and `dlq` routing.

## EventStack 0.6.0

- Added typed HTTP/RPC exceptions (`EventStackException` and 18 standard 4xx/5xx subclasses) with custom exception mapping via `EventStackConfig(exceptions={...})`.
- Added `Dto`, `DtoConfig`, `Field(..., error=...)`, `Secret`, `Email`, `NonEmptyStr`, `PositiveInt`, `@validator`, `@model_validator`, and `@computed` with automatic endpoint validation.
- Added `Guard`, `Headers`, `RequestContext`, `@UseGuards`, `@Public`, `@Roles`, and automatic/subclassable `RolesGuard`.
- Added `Middleware` and `@UseMiddleware` with an onion execution pipeline.

## EventStack 0.5.1

- Added runtime stage management via `from eventstack.env import stage` (`stage.DEV`, `stage.STAGING`, `stage.PROD`, `stage.TEST`, `stage.create()`, `stage.set()`, `stage.unset()`, `stage.unset_all()`, `stage.get()`, `stage.has()`) with automatic CLI and `STAGE` / `EVENTSTACK_STAGE` environment detection.
- Added the zero-config structured `Logger` (`from eventstack.logger import Logger`) with automatic module/class DI context, stage filtering, custom levels (`Logger.add_level(..., above=..., below=..., level=...)`, `Logger.set_color()`), async-safe request IDs (`get_request()` / `set_request()`), `logger.context()`, `logger.timer()`, automatic recursive secret redaction (including Pydantic `SecretStr`), and the `@Log` decorator (supporting classes, methods, call-tree indentation, and `flow=True` dev line tracing).
- Added `Logging(...)` configuration in `EventStackConfig` (`level`, `format="pretty"|"json"`, `colors`, `hide`, `levels`, `redact`, `on_error`, and `env_prefix="LOG"`), zero-dependency ANSI `PrettyFormatter` with code tracebacks, `JsonFormatter`, startup banner, and automatic framework logging across modules, router, transports, publisher, and lifecycle.

## EventStack 0.5.0

- Added custom providers via `provide(token, use_class=..., use_value=..., use_factory=...)` with automatic DI for factories and Protocol/ABC bindings.
- Added DI scopes (`Scope.SINGLETON`, `Scope.REQUEST`, `Scope.TRANSIENT`), automatic request-scope propagation, isolated `async with container.scope():` contexts, guaranteed `aclose()`/`close()` cleanup, and request-scoped `@Endpoint` & `@Subscribe` controllers.
- Added optional module encapsulation with `@Module(..., exports=[...], global_=True)` including re-export support and strict cross-module visibility validation.
- Added default parameter & `Optional` (`T | None = None`) support in DI, full dependency chains and cycle paths in container errors, duplicate provider conflict detection, and thread-safe resolution.
- Made `eventstack.core` completely protocol-agnostic (removed legacy v0.2 broker/WebSocket coupling from `core/` and moved `Inject` to `messaging/`).
- Added `@Endpoint(..., transport=...)` filtering by transport name or transport class across HTTP, WebSocket, and gRPC servers.

## EventStack 0.4.0

- Reorganized the framework into clean internal packages (`core`, `api`, `messaging`, `transports`, `lifecycle`, `cli`, `testing`) while preserving all public imports.
- Added dependency overrides via `Container.override(...)` and `EventStack(..., overrides={...})` with strict validation for unregistered tokens.
- Added native testing utilities in `eventstack.testing`: `TestStack` (`EventStack.test(...)`) with `.use()`, `.mock()`, `.get()`, typed `.call()`, in-memory `.emit()` / `.published`, declarative `@describe` / `@should` specs, `expect(...)` assertions (including `expect.raises(...)`), and automatic discovery via `eventstack start test`.
- Updated `eventstack new` / `init` and `eventstack generate module` to scaffold starter tests using `TestStack`, `@describe`, `@should`, and `expect`.

## EventStack 0.3.1

- Run the project once with `eventstack start`.
- Use `eventstack start dev` or `eventstack dev` for automatic restarts after Python or .env changes. The watcher stays active after application errors and allows time for shutdown hooks.
- Run unittest discovery with `eventstack start test`. Failed or empty suites return a nonzero exit code.
- New projects include a starter test in `tests/test_app.py`.

Upgrade with `uv lock --upgrade-package eventstack` followed by `uv sync` in projects allowing 0.3.1. Existing transport extras remain optional.

## EventStack 0.3.0

- Choose transports with `eventstack add mqtt websocket` or install individual extras. HTTP RPC, SSE, gRPC with JSON payloads, Kafka, RabbitMQ, Redis Pub/Sub and NATS are available alongside MQTT and WebSocket.
- Configure named connections with `EventStackConfig`. Use `env_prefix`, explicit `env()` bindings and `eventstack env check` to validate settings before startup.
- Use `@Subscribe`, `@Publish` and an injectable `Publisher` with a named broker, broker type or default broker.

## Upgrading from 0.2

- Update the project dependency to `eventstack[mqtt,websocket]>=0.3,<0.4` if you use both drivers. Core installations no longer include either driver.
- Configure `WebSocket()` explicitly in `EventStackConfig` or pass `websocket=True` to the low-level `register_modules` function.
- With multiple brokers, set `default_broker` or specify `broker=`. A single broker is selected automatically.
- Review your existing config.py manually. The CLI only adds defaults to marked starter configurations.

HTTP and gRPC expose the application dispatcher on loopback by default. They do not include authentication or TLS.

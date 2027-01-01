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

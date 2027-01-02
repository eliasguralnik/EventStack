---
title: Exports & Decorators Reference
description: Complete API reference for every public class, decorator, and helper exported across eventstack packages.
---

# Exports & Decorators Reference

<p class="es-lead">
  Complete, code-verified catalog of every public symbol exported by EventStack v1.0.0 across <code>eventstack</code>, <code>eventstack.dto</code>, <code>eventstack.env</code>, <code>eventstack.exceptions</code>, <code>eventstack.guards</code>, <code>eventstack.logger</code>, <code>eventstack.lifecycle</code>, and <code>eventstack.testing</code>.
</p>

## Top-Level `eventstack` Exports (`eventstack.__all__`)

### Application & Configuration

| Symbol | Signature | Description |
| --- | --- | --- |
| `EventStack` | `EventStack(root: type, config: EventStackConfig, *, overrides: dict[type, Any] \| None = None)` | Main application runtime. Methods: `.run()`, `await .serve()`, `async with .lifespan():`, `.schema()`, `EventStack.test(root, config=None)`. Attributes: `.container`, `.publisher`, `.transports`, `.subscriptions`. |
| `EventStackConfig` | `EventStackConfig(*, default_broker=None, logging=None, studio=Studio(), throttle=None, exceptions={}, guards=[], middleware=[], transports={})` | Strict immutable application configuration model. |
| `Studio` | `Studio(*, host="127.0.0.1", port=4200, token_factory=None, env_prefix=None)` | Configuration for `eventstack studio`. |
| `env` | `env(name: str, *, default: Any = ...)` | Binds an `EnvironmentSettings` field to an environment variable or `.env` key. |
| `stage` | `StageManager` singleton | Runtime stage manager (`stage.DEV`, `STAGING`, `PROD`, `TEST`, `.get()`, `.has()`, `.set()`, `.unset()`, `.unset_all()`, `.create()`, `.reset()`, `.known`). |

### Modules & Dependency Injection

| Symbol | Signature | Description |
| --- | --- | --- |
| `@Module` | `@Module(*, imports=None, providers=None, controllers=None, exports=None, global_=False)` | Declares an application module and its visibility rules. |
| `provide` | `provide(token: type[T], *, use_class=None, use_value=..., use_factory=None, scope=Scope.SINGLETON) -> Provider` | Creates a custom DI binding for classes, protocols/ABCs, values, or synchronous factories. |
| `Provider` | `Provider(token, use_class=None, use_value=..., use_factory=None, scope=Scope.SINGLETON)` | Frozen dataclass returned by `provide(...)`. |
| `Scope` | `Scope.SINGLETON` (`"singleton"`), `Scope.REQUEST` (`"request"`), `Scope.TRANSIENT` (`"transient"`) | Provider lifetime enumeration. |
| `Container` | `Container()` | Dependency injection container (`.resolve()`, `.has()`, `.override()`, `async with .scope():`, `.register_provider()`, `.register_class()`, `.register_value()`, `.register_factory()`, `.register_contextual()`, `.effective_scope()`). |
| `register_modules` | `register_modules(root, container, *, on_controller=None, on_scoped_controller=None, on_instance=None)` | Low-level module graph loader populating a `Container`. |

### Controllers, DTOs & Pipeline

| Symbol | Signature | Description |
| --- | --- | --- |
| `@Controller` | `@Controller(prefix: str)` | Prefixes all `@Endpoint` actions on the class as `"{prefix}.{name}"`. |
| `@Endpoint` | `@Endpoint(name: str, *, transport: str \| type \| None = None)` | Registers an async RPC endpoint handler, optionally restricted to a named transport or transport class. |
| `Dto` | `class MyDto(Dto): ...` | Pydantic v2 base DTO (`extra="ignore"`, `populate_by_name=True`, `.to_dict()`, `.to_json()`). |
| `Guard` | `class MyGuard(Guard): async def can_activate(self, ctx: RequestContext) -> bool` | Base class for authorization guards (sync or async `can_activate`). |
| `@UseGuards` | `@UseGuards(*guards: type[Guard] \| Guard)` | Attaches guards to a `@Controller` or `@Endpoint`. |
| `@Public` | `@Public()` | Skips global guards, controller guards, and `@Roles` on a `@Controller` or `@Endpoint`. |
| `@Roles` | `@Roles(*roles: str \| Enum)` | Restricts a `@Controller` or `@Endpoint` to users holding at least one listed role. |
| `RolesGuard` | `class RolesGuard(Guard)` | Built-in RBAC guard enforcing `@Roles` against `ctx.user` (subclassable). |
| `RequestContext` | `RequestContext(action, request_id, transport="internal", headers=Headers(), data={}, user=None, roles=(), state={})` | Per-request context injectable into endpoints, guards, and middleware. |
| `Headers` | `Headers(data: Mapping[str, Any] \| None = None)` | Case-insensitive read-only header mapping (`.get()`, `.to_dict()`). |
| `Middleware` | `class MyMw(Middleware): async def handle(self, ctx: RequestContext, next: NextFn) -> Any` | Base class for onion-pipeline request middleware. |
| `@UseMiddleware` | `@UseMiddleware(*middleware: type[Middleware] \| Middleware)` | Attaches middleware to a `@Controller` or `@Endpoint`. |
| `@Throttle` | `@Throttle(limit: int \| Literal[False], window: float = 60.0, *, key=None, message="Too many requests")` | Applies (or disables via `@Throttle(False)`) sliding-window rate limiting on a `@Controller` or `@Endpoint`. |
| `ThrottleConfig` | `ThrottleConfig(*, limit=60, window=60.0, message="Too many requests", env_prefix=None)` | Global rate-limit settings for `EventStackConfig(throttle=...)`. |
| `ThrottleStore` | `class ThrottleStore: async def hit(self, key, limit, window) -> tuple[bool, int, float]` | DI token & abstract base class for rate-limit storage backends. |
| `MemoryThrottleStore` | `MemoryThrottleStore(*, clock: Callable[[], float] \| None = None)` | Default in-memory sliding-window `ThrottleStore` (`.clear()`). |

### Messaging, Realtime, Lifecycle & Observability

| Symbol | Signature | Description |
| --- | --- | --- |
| `@Subscribe` | `@Subscribe(topic: str, *, reply=None, broker=None, retries=None, retry_delay=None, dlq=None)` | Subscribes an async controller method to a broker topic with DTO validation, exponential backoff retries, reply routing, and DLQ support. |
| `@Publish` | `@Publish(topic: str, *, broker=None)` | Publishes an async method's non-`None` return value to target broker(s) and returns it unchanged. |
| `Publisher` | `await publisher.publish(topic: str, message: Any, *, broker: str \| type \| None = None)` | Injectable application-wide broker publisher. |
| `Inject` | `Inject(token: type[T]) -> T` | FastStream `Depends` bridge resolving `token` from FastStream's `"container"` context. |
| `Events` | `await events.emit(data, *, channel=None, event=None, event_id=None) -> int` | Injectable SSE fanout manager (`async with events.listen(channels):`). |
| `WebSocketHub` | `WebSocketHub()` | Injectable WebSocket connection & room hub (`.join()`, `.leave()`, `.rooms_of()`, `await .send()`, `await .emit()`, `await .broadcast()`). |
| `@OnStartup` | `@OnStartup()` | Runs a parameterless `async def` method on singleton startup. |
| `@OnShutdown` | `@OnShutdown()` | Runs a parameterless `async def` method on shutdown in reverse (LIFO) order. |
| `@Interval` | `@Interval(seconds: float, *, immediate: bool = False)` | Schedules a parameterless `async def` method every `seconds` seconds. |
| `@Cron` | `@Cron(expression: str, *, tz: str \| tzinfo \| None = None)` | Schedules a parameterless `async def` method on a 5-field cron expression or `@preset`. |
| `Logger` | `Logger(name: str \| None = None, *, stage: str \| Iterable[str] \| None = None)` | Structured contextual logger (`.debug`, `.info`, `.success`, `.warning`, `.error`, `.critical`, `.exception`, `.context()`, `.timer()`, `Logger.add_level()`, `Logger.set_color()`, `Logger.set_request()`, `Logger.get_request()`, `Logger.configure()`). |
| `@Log` | `@Log` or `@Log(*, level=Logger.DEBUG, stage=None, args=True, result=True, flow=False)` | Automatic call-tree, duration, redacted I/O, and dev line-flow decorator for classes, methods, and functions. |
| `Logging` | `Logging(*, level=None, format="pretty", colors=None, hide=[], levels={}, redact=[], on_error=None, env_prefix=None)` | Global logging configuration model. |
| `@HealthCheck` | `@HealthCheck` or `@HealthCheck(name: str \| None = None, *, timeout: float = 5.0)` | Registers a parameterless sync/async readiness check on `/ready`. |
| `HealthRegistry` | `HealthRegistry(lifecycle=None)` | Manages `.liveness()`, `await .readiness()`, and `.add(name, fn, timeout=5.0)`. |
| `Metrics` | `Metrics()` | Thread-safe Prometheus `0.0.4` registry (`.inc()`, `.set()`, `.add_gauge()`, `.observe()`, `.register_gauge()`, `.render_prometheus()`). |

---

## Submodule Exports

### `eventstack.dto`

| Symbol | Description |
| --- | --- |
| `Dto` | Base DTO model (`extra="ignore"`, `populate_by_name=True`, `.to_dict()`, `.to_json()`). |
| `DtoConfig` | Alias of `pydantic.ConfigDict` (e.g., `model_config = DtoConfig(extra="forbid")`). |
| `Field(*args, error=None, **kwargs)` | Pydantic `Field` wrapper adding custom `error` message (`str`) or `EventStackException` class/instance override. |
| `Email` | Validated string type trimming whitespace, lowercasing, and checking email format. |
| `NonEmptyStr` | Validated string type trimming whitespace and rejecting empty strings. |
| `PositiveInt` | Validated integer (`> 0`). |
| `Secret` | Alias of `pydantic.SecretStr` (automatically redacted by `Logger` and `@Log`). |
| `@validator(*fields, mode="after", check_fields=None)` | Field validator decorator. |
| `@model_validator` / `@model_validator(mode="after" \| "before")` | Model validator decorator. |
| `@computed` | Computed property decorator (`@computed` + `@property`). |
| `validate_endpoint_input(handler, payload, *, context=None)` | Compiles and validates `payload` against `handler`'s type hints. |

### `eventstack.api`

Exports `Controller`, `Endpoint`, `ApiRouter`, `Dispatcher`, `ApiRequest`, `ApiResponse`, and lazy `WebSocketServer`.

### `eventstack.logger`

Exports `Logger`, `Log`, `Logging`, `PrettyFormatter`, `JsonFormatter`, and `SUCCESS_LEVEL` (`25`).

### `eventstack.testing`

Exports `TestStack`, `PublishedMessage`, `TestResult`, `describe`, `should`, `expect`, `run_tests`, and `run_spec_module`.

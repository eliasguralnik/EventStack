---
title: Structured Logging & @Log
description: Emit correlated, secret-redacted structured logs with Logger, PrettyFormatter, JsonFormatter, custom levels, timers, and @Log(flow=True) call-tree tracing.
---

# Structured Logging & `@Log`

<p class="es-lead">
  EventStack includes a zero-dependency structured logging engine designed for async microservices: automatic DI class context, async-safe request correlation IDs, recursive secret redaction, custom log levels, human-friendly code tracebacks in dev, single-line JSON in production, and call-tree tracing via <code>@Log</code>.
</p>

## Injecting or Instantiating `Logger`

When injected via constructor DI, `Logger` is registered as a **contextual provider** — automatically naming each logger after the class that receives it:

```python
from eventstack import Logger, Module


class PaymentService:
    def __init__(self, logger: Logger) -> None:
        self.logger = logger  # self.logger.name == "PaymentService"

    async def charge(self, order_id: str, amount: float) -> None:
        self.logger.info("Charging card", order_id=order_id, amount=amount)
        self.logger.success("Payment captured", order_id=order_id)
```

You can also use `Logger` standalone anywhere (outside DI):
- `Logger("CustomName")` — explicit context label.
- `Logger()` — infers the calling Python module's `__name__` automatically.

### Built-In Log Levels

EventStack extends Python's standard levels with **`SUCCESS` (`25`, between `INFO` `20` and `WARNING` `30`)**:

| Method | Constant | Numeric Level | Default ANSI Color |
| --- | --- | --- | --- |
| `logger.debug(msg, **fields)` | `Logger.DEBUG` | `10` | `magenta` |
| `logger.info(msg, **fields)` | `Logger.INFO` | `20` | `blue` |
| `logger.success(msg, **fields)` | `Logger.SUCCESS` (`SUCCESS_LEVEL`) | `25` | `green` |
| `logger.warning(msg, **fields)` | `Logger.WARNING` | `30` | `yellow` |
| `logger.error(msg, **fields)` | `Logger.ERROR` | `40` | `red` |
| `logger.exception(msg, **fields)` | `Logger.ERROR` *(with `exc_info=True`)* | `40` | `red` |
| `logger.critical(msg, **fields)` | `Logger.CRITICAL` | `50` | `dark_red` |

When `Logging(level=...)` is not set explicitly, the default threshold adapts automatically to the active [runtime stage](/getting-started/configuration#runtime-stages-stage):
- `stage.DEV` -> `DEBUG` (`10`)
- `stage.TEST` -> `WARNING` (`30`)
- `stage.PROD` / `stage.STAGING` -> `INFO` (`20`)

## Stage Filtering, Contexts, Timers & Request IDs

### Per-Logger & Per-Call Stage Filtering

Emit diagnostic logs only when specific stages are active (validated against registered stages so typos raise `ValueError` immediately):

```python
from eventstack import Logger, stage

# 1) Logger-wide default stage filter
mqtt_debug = Logger("MqttWire", stage=stage.DEV)
mqtt_debug.info("Raw packet received", bytes=128)  # Silent in PROD!

# 2) Per-call stage filter (accepts a single stage or list/tuple of stages)
logger.info("Canary payload dump", stage=[stage.DEV, stage.STAGING], payload=data)
```

### Scoped Context Fields & Execution Timers

Attach temporary structured fields across nested async calls with `logger.context(**fields)` (isolated per `asyncio.Task` via `ContextVar`), and benchmark code blocks with `logger.timer(...)`:

```python
with self.logger.context(tenant_id="acme", order_id="ord_42"):
    self.logger.info("Validating cart")  # Automatically includes tenant_id & order_id

    with self.logger.timer("Stripe charge", level="SUCCESS", gateway="stripe"):
        await stripe.capture(...)
    # Logs: "Stripe charge completed in 84ms  tenant_id=acme order_id=ord_42 gateway=stripe duration_ms=84.2"
```

If an exception escapes `with self.logger.timer(...)`, EventStack automatically logs `"<label> failed after <ms>ms"` at `ERROR` level with full `exc_info` and `duration_ms` before re-raising.

### Async-Safe Request IDs

RPC dispatches and `@Subscribe` messages bind a request ID automatically. For background jobs or scripts, manage correlation IDs via `Logger.set_request()` / `Logger.get_request()` / `Logger.clear_request()`:

```python
# Auto-generates an 8-char hex ID or accepts a custom string; restores previous ID on exit
with Logger.set_request("job-nightly-01") as req_id:
    logger.info("Starting batch")  # Tagged with [job-nightly-01]
```

## Custom Log Levels & Colors

Register domain-specific levels (such as `audit` or `security`) at startup using `Logger.add_level()`:

```python
from eventstack import Logger

# Relative positioning (`above=` or `below=`), exact `level=`, or default (INFO=20)
Logger.add_level("audit", color="cyan")
Logger.add_level("security", above=Logger.WARNING, color="magenta")
Logger.add_level("trace", below=Logger.DEBUG, color="gray")

# Customize existing level colors
Logger.set_color("info", "cyan")

# Every Logger instance now has .audit(), .security(), .trace() and Logger.SECURITY!
log = Logger("AuthService")
log.audit("Role updated", target_user="usr_9", new_role="admin")
log.security("Suspicious login velocity", ip="203.0.113.9")
```

Valid color names: `"gray"`, `"blue"`, `"cyan"`, `"green"`, `"yellow"`, `"magenta"`, `"red"`, `"dark_red"`, `"white"`. Custom level names are also accepted in `Logging(level="SECURITY")` and `Logging(levels={...})`. Call `Logger.reset_levels()` in tests to restore built-in defaults.

## Automatic Recursive Secret Redaction

Every structured log field — and every input/output captured by `@Log` — is scrubbed recursively before formatting:

1. **Built-in sensitive key matching (case-insensitive substring match):** Any dictionary key or keyword argument matching `password`, `passwd`, `token`, `secret`, `api_key`, `apikey`, `authorization`, `cookie`, or `private_key` (including compound keys like `access_token`, `client_secret`, or nested `headers={"Authorization": "..."}`) is replaced with `"********"`.
2. **Pydantic secret types:** Any `Secret` (`SecretStr`) or `SecretBytes` value is masked as `"********"` regardless of its field name.
3. **Custom redaction keys:** Add PII or domain keys globally via `Logging(redact=["email", "phone", "iban"])`.
4. **Cycle-safe traversal:** Self-referential dicts/lists render cleanly as `"{...}"` / `"[...]"` without `RecursionError`.

## Automatic Call-Tree & Dev Flow Tracing (`@Log`)

Apply `@Log` to an entire **class** (wrapping all public methods while skipping `_private` methods), an **async/sync method**, or a **standalone function**:

```python
from eventstack import Log


@Log
class EmailService:
    async def send(self, to: str, api_key: str) -> str:
        return "queued"


@Log(level="INFO", args=True, result=True)
class UsersService:
    def __init__(self, email: EmailService) -> None:
        self.email = email

    async def register(self, name: str, password: str) -> dict[str, str]:
        status = await self.email.send(f"{name}@example.com", api_key="sk-live-secret")
        return {"name": name, "mail": status}
```

Nested `@Log` calls automatically indent into a visual call tree with redacted arguments, outputs, and execution durations:

```text
12:04:10.112  DEBUG    EmailService      └─ ✓ send (2ms)
                                              in:  to='ada@example.com' api_key='********'
                                              out: 'queued'
12:04:10.113  INFO     UsersService      ✓ register (4ms)
                                           in:  name='Ada' password='********'
                                           out: {'name': 'Ada', 'mail': 'queued'}
```

### Line-by-Line Dev Flow Tracing (`@Log(flow=True)`)

When debugging tricky branching logic locally, pass `flow=True`:

```python
@Log(flow=True)
def calculate_discount(subtotal: float, vip: bool) -> float:
    rate = 0.20 if vip else 0.05
    discounted = round(subtotal * (1 - rate), 2)
    return discounted
```

- **In `stage.DEV`:** Traces executed Python source lines inside that function (`│ L42: rate = 0.20 if vip else 0.05`, capped at 50 steps to prevent log floods) followed by the `✓` summary.
- **In `stage.PROD` / `STAGING`:** Automatically disables `sys.settrace` line hooks for **zero production tracing overhead**, emitting only the normal call summary!

## Global `Logging` Configuration & Formatters

Configure global formatting, component thresholds, muted loggers, and error hooks via `EventStackConfig(logging=Logging(...))` (or `Logger.configure(Logging(...))`):

```python
from eventstack import EventStackConfig, Logging

config = EventStackConfig(
    logging=Logging(
        env_prefix="LOG",                        # Reads LOG_LEVEL, LOG_FORMAT, LOG_COLORS, etc.
        level="INFO",
        format="json",                           # "pretty" (default) or "json"
        colors=None,                             # Auto TTY + NO_COLOR / FORCE_COLOR detection
        hide=["HeartbeatWorker"],                # Completely silences noisy logger contexts
        levels={"MQTT": "WARNING", "faststream": "ERROR"},  # Per-component overrides
        redact=["ssn", "credit_card"],           # Extra keys to mask as "********"
        on_error=lambda entry: sentry_capture(entry),
    ),
)
```

- **`PrettyFormatter` (`format="pretty"`):** Aligned columns (`HH:MM:SS.mmm  LEVEL  [req_id] Context  message`), dimmed `key=value` fields, and source-code snippet tracebacks (`▶` highlighting the exact crashing line) in `DEV`/`TEST`.
- **`JsonFormatter` (`format="json"`):** Single-line UTC ISO-8601 JSON records (`timestamp`, `level`, `context`, `request_id`, `message`, structured fields, and `error: {type, message, traceback}`) ready for Datadog, CloudWatch, Loki, or GCP Cloud Logging (also suppresses the ASCII startup banner automatically).
- **`on_error` Callback:** Invoked synchronously for any non-hidden log at `ERROR` (`>= 40`) or higher with `{level, context, message, request_id, fields, error}` — ideal for forwarding 5xx crashes to Sentry or Slack alerts.

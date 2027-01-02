---
title: Message Brokers & Pub/Sub
description: Build resilient event-driven pipelines across MQTT, Kafka, RabbitMQ, Redis, and NATS with @Subscribe, DTO validation, exponential backoff retries, Dead-Letter Queues, @Publish, and Publisher.
---

# Message Brokers & Pub/Sub

<p class="es-lead">
  EventStack treats event-driven messaging as a first-class peer to RPC — supporting <strong>MQTT</strong>, <strong>Kafka</strong>, <strong>RabbitMQ</strong>, <strong>Redis</strong>, and <strong>NATS</strong> (via FastStream) with automatic DTO validation, request-scoped DI, exponential backoff retries, Dead-Letter Queues (DLQ), and declarative publishing.
</p>

## Supported Brokers & Configuration

Every broker inherits common resilience options (`retries: int = 0`, `retry_delay: float = 0.5`, `dlq: str | None = None`, plus `env_prefix`) from `Broker`:

::: code-group

```python [MQTT]
from eventstack import MQTT, env

# Extra: pip install "eventstack[mqtt]" / eventstack add mqtt
mqtt = MQTT(
    host="localhost",
    port=1883,
    username=env("MQTT_USER", default=None),
    password=env("MQTT_PASS", default=None),  # SecretStr (requires username if set!)
    client_id="",
    keepalive=60,                             # 0..65535
    tls=False,                                # Uses mqtts:// and SSL when True
    retries=3,
    retry_delay=0.5,
    dlq="{topic}/dlq",
)
```

```python [Kafka]
from eventstack import Kafka

# Extra: pip install "eventstack[kafka]" / eventstack add kafka
kafka = Kafka(
    bootstrap_servers=["kafka-1:9092", "kafka-2:9092"],
    group_id="orders-consumer-group",
    retries=3,
    retry_delay=1.0,
    dlq="{topic}.dlq",
)
```

```python [RabbitMQ]
from eventstack import RabbitMQ, env

# Extra: pip install "eventstack[rabbit]" / eventstack add rabbit
# Validated for amqp:// or amqps:// scheme + non-empty hostname
rabbit = RabbitMQ(
    url=env("AMQP_URL", default="amqp://guest:guest@localhost:5672/"),
    retries=3,
    dlq="orders.dead_letter",
)
```

```python [Redis]
from eventstack import Redis, env

# Extra: pip install "eventstack[redis]" / eventstack add redis
# Validated for redis:// or rediss:// scheme + non-empty hostname
redis = Redis(
    url=env("REDIS_URL", default="redis://localhost:6379"),
    retries=2,
    dlq="{topic}:dlq",
)
```

```python [NATS]
from eventstack import NATS

# Extra: pip install "eventstack[nats]" / eventstack add nats
nats = NATS(
    servers=["nats://localhost:4222"],
    retries=2,
    dlq="{topic}.failed",
)
```

:::

::: tip Credential Safety
`RabbitMQ.url`, `Redis.url`, and `MQTT.password` are stored as `pydantic.SecretStr` with `repr=False`, ensuring broker credentials never leak into `repr(config)`, startup logs, or validation error messages. Also note that setting `MQTT(password=...)` without `username=...` fails fast at startup with `ValueError("MQTT password requires username")`.
:::

## Single vs. Multi-Broker Routing

EventStack supports connecting multiple brokers simultaneously (for example, bridging edge `MQTT` telemetry into internal `Kafka` streams):

```python
from eventstack import EventStackConfig, Kafka, MQTT

config = EventStackConfig(
    default_broker="events",
    transports={
        "edge_iot": MQTT(host="10.0.0.5", port=1883),
        "factory_iot": MQTT(host="10.0.0.6", port=1883),
        "events": Kafka(bootstrap_servers=["kafka:9092"], group_id="bridge"),
    },
)
```

Every `@Subscribe`, `@Publish`, and `Publisher.publish()` call resolves its target broker(s) using the `broker=` selector:

| `broker=` Argument | Resolution Rule |
| --- | --- |
| `None` *(omitted)* | Uses `config.default_broker` if set; otherwise uses the **sole** configured broker. If 2+ brokers exist and `default_broker` is not set, startup raises a `ValueError` asking you to disambiguate. |
| `"edge_iot"` *(broker name)* | Routes exclusively to the broker registered under `"edge_iot"` in `transports`. |
| `MQTT` *(broker class)* | Fans out to **every** configured broker of that exact class (`"edge_iot"` and `"factory_iot"`). |

## Subscribing to Topics (`@Subscribe`)

Decorate async methods on any `@Controller` with `@Subscribe(...)`:

```python
from eventstack import Controller, Dto, Kafka, MQTT, Subscribe
from eventstack.dto import Email, Field, PositiveInt


class OrderCreatedDto(Dto):
    order_id: str
    customer_email: Email
    quantity: PositiveInt = Field(error="Quantity must be at least 1")


@Controller("orders")
class OrdersSubscriber:
    @Subscribe(
        "orders/created",
        reply="orders/ack",
        broker=Kafka,
        retries=3,
        retry_delay=0.5,
        dlq="{topic}.failed",
    )
    async def on_order_created(self, dto: OrderCreatedDto) -> dict[str, str]:
        """Process newly placed orders."""
        return {"processed": dto.order_id}
```

::: warning Unique Topic per Broker
Registering two `@Subscribe` handlers for the exact same `topic` on the same target broker raises `ValueError: Duplicate topic <topic> on <broker_name>` at startup. You *can* stack multiple `@Subscribe` decorators on a single method for different topics or different brokers.
:::

### Automatic Request Scope & Correlation ID

For every incoming broker message:
- EventStack generates a fresh 8-character correlation `request_id` (`Logger.get_request()`), tagging all logs emitted while processing that message.
- If the controller (or any dependency it injects) uses `Scope.REQUEST`, an isolated request scope opens before invoking the handler and runs `aclose()` / `close()` when message processing completes.

### DTO Validation, Retries & Exponential Backoff

EventStack distinguishes **permanent client/schema failures** from **transient infrastructure failures**:

1. **DTO / Parameter Validation Errors & 4xx Exceptions (`status < 500`):**
   - **Never retried** (`attempts = 1`). Retrying a malformed JSON payload cannot make it valid.
   - Logged at `WARNING`, immediately routed to the DLQ (if configured), and emitted on `reply` (if configured).
2. **5xx `EventStackException`s (or mapped 5xx domain exceptions) & Unexpected Exceptions:**
   - Retried up to `eff_retries` times (`max_attempts = retries + 1`) with **exponential backoff** (`delay = retry_delay * (2 ** (attempt - 1))`).
   - For `retries=3, retry_delay=0.5`: waits `0.5s`, then `1.0s`, then `2.0s`.
   - Decorator-level `retries`, `retry_delay`, and `dlq` override broker-level defaults for that subscription.

### Dead-Letter Queue (`dlq`) Envelopes

Configure `dlq` on a broker (e.g., `MQTT(dlq="{topic}/failed")`) or per handler (`@Subscribe(..., dlq="orders/dead")`):
- The `{topic}` placeholder expands dynamically to the subscribed topic name (and validates that the resolved DLQ topic does not equal the subscribed topic, preventing infinite loops!).
- Pass **`dlq=""`** on `@Subscribe(..., dlq="")` to explicitly opt a single handler **out** of a broker-wide DLQ (allowing unhandled exceptions to propagate to the underlying FastStream driver).

When a message fails validation or exhausts all retries, EventStack publishes a structured diagnostic envelope to the DLQ topic:

```json
{
  "topic": "orders/created",
  "payload": {
    "order_id": "ord_9",
    "customer_email": "ada@example.com",
    "quantity": 0
  },
  "error": "Quantity must be at least 1",
  "code": "BAD_REQUEST",
  "attempts": 1,
  "details": [
    {
      "field": "quantity",
      "message": "Quantity must be at least 1"
    }
  ]
}
```

### Request/Reply Topics (`reply=`)

When `reply="orders/ack"` is set on `@Subscribe("orders/created", reply="orders/ack")` (`reply` must differ from `topic`):
- **On success:** Publishes `{"data": <return_value>}` to `"orders/ack"`.
- **On handled error:** Publishes `{"error": ..., "status": ..., "code": ..., "details"?: ...}` to `"orders/ack"`.

---

## Publishing Messages (`@Publish` & `Publisher`)

EventStack gives you two ways to publish messages: declarative `@Publish` on methods and imperative `Publisher` injection.

### 1. Declarative `@Publish(topic, *, broker=None)`

Decorate any `async def` method on a registered provider or controller (combinable with `@Endpoint`, `@Subscribe`, `@OnStartup`, `@OnShutdown`, `@Interval`, or `@Cron`!):

```python
from eventstack import Controller, Endpoint, Interval, MQTT, Publish, Subscribe


class TelemetryService:
    @Interval(30.0)
    @Publish("system/heartbeat", broker="edge_iot")
    async def heartbeat(self) -> dict[str, str]:
        return {"status": "alive"}


@Controller("sensors")
class SensorsBridgeController:
    # Bridge MQTT -> Kafka declaratively! Return None to skip publishing.
    @Subscribe("sensors/temp", broker=MQTT)
    @Publish("alerts/overheat", broker="events")
    async def check_overheat(self, device_id: str, celsius: float) -> dict | None:
        if celsius < 80.0:
            return None  # Returning None suppresses @Publish!
        return {"device_id": device_id, "celsius": celsius}
```

Key `@Publish` guarantees:
- **Conditional publishing:** If the method returns `None` (or raises an exception), nothing is published. Otherwise, the return value is published and also returned unchanged to the caller!
- **Compile-time self-loop detection:** If a method has both `@Subscribe("x")` and `@Publish("x")` targeting an overlapping broker, EventStack aborts startup immediately with `ValueError: Subscription would publish to its own topic: x`.

### 2. Imperative `Publisher` Injection

When the target topic is dynamic (e.g., `f"devices/{device_id}/cmd"`) or a single method publishes multiple events, inject `Publisher`:

```python
from eventstack import Publisher


class CommandService:
    def __init__(self, publisher: Publisher) -> None:
        self.publisher = publisher

    async def reboot_device(self, device_id: str) -> None:
        await self.publisher.publish(
            f"devices/{device_id}/commands",
            {"cmd": "reboot"},
            broker="edge_iot",
        )
```

### FastStream `Inject(Token)` Helper

If you write custom low-level FastStream handlers using a raw broker client where FastStream's `"container"` context is bound, `from eventstack import Inject` wraps `container.resolve(Token)` in a `faststream.Depends(...)` dependency. For all standard EventStack controllers and services, prefer constructor DI directly.

---
title: Health Checks & Prometheus
description: Expose Kubernetes liveness (/health) and parallel readiness (/ready) probes with @HealthCheck, plus zero-dependency Prometheus metrics (/metrics) via Metrics.
---

# Health Checks & Prometheus

<p class="es-lead">
  EventStack includes built-in liveness and readiness probes alongside a thread-safe, zero-dependency Prometheus <code>0.0.4</code> metrics registry — no external <code>prometheus_client</code> dependency required.
</p>

## Liveness & Readiness Probes (`@HealthCheck`)

When `HTTP(health=True)` is active (the default on `HTTP`), two endpoints are exposed automatically:

| Endpoint | Purpose | Response Codes |
| --- | --- | --- |
| `GET /health` | **Liveness probe:** Confirms the Python event loop is responsive and reports monotonic uptime (`{"status": "ok", "uptime_s": 142.6}`). | Always `200 OK` while process is running. |
| `GET /ready` | **Readiness probe:** Verifies `LifecycleManager.is_ready` is `True` (startup completed and shutdown has not started) and executes all registered `@HealthCheck` methods **in parallel**. | `200 OK` when all checks pass; `503 Service Unavailable` before startup, during shutdown, or if any check fails/times out. |

### Registering `@HealthCheck` Methods

Decorate any **parameterless** sync or async method on a singleton provider or controller using `@HealthCheck("name", timeout=5.0)`, `@HealthCheck()`, or bare `@HealthCheck`:

```python
from eventstack import HealthCheck, Module


class PostgresService:
    @HealthCheck("postgres", timeout=2.0)
    async def check_connection(self) -> bool:
        # Return True (or any non-False value) when healthy;
        # return False or raise an exception when unhealthy.
        await self.pool.execute("SELECT 1")
        return True


class CacheService:
    # Bare @HealthCheck uses the method name ("redis_cache") and default timeout=5.0s
    @HealthCheck
    def redis_cache(self) -> bool:
        return self.is_connected


@Module(providers=[PostgresService, CacheService])
class InfraModule:
    pass
```

### Readiness Response Payloads

All registered checks execute concurrently via `asyncio.gather(...)`, each wrapped in its own `asyncio.wait_for(..., timeout=check.timeout)` budget with per-check `latency_ms`:

::: code-group

```json [200 OK (All Healthy)]
{
  "status": "ok",
  "checks": {
    "postgres": {
      "status": "up",
      "latency_ms": 1.4
    },
    "redis_cache": {
      "status": "up",
      "latency_ms": 0.1
    }
  }
}
```

```json [503 Service Unavailable (Degraded)]
{
  "status": "error",
  "checks": {
    "postgres": {
      "status": "down",
      "error": "Health check timed out after 2.0s",
      "latency_ms": 2001.2
    },
    "redis_cache": {
      "status": "up",
      "latency_ms": 0.1
    }
  }
}
```

:::

::: tip Programmatic Registration & Testing
You can also inject `HealthRegistry` directly and call `health_registry.add("custom", fn, timeout=3.0)`, or assert probes in unit tests via `stack.health()` and `await stack.ready()`. Duplicate check names raise `ValueError: Duplicate health check: <name>` at startup.
:::

---

## Prometheus Metrics (`Metrics`)

Enable `GET /metrics` on your HTTP listener by setting `HTTP(metrics=True)` (opt-in, `False` by default so metrics are never unintentionally exposed on public ports):

```python
from eventstack import EventStackConfig, HTTP

config = EventStackConfig(
    transports={
        "api": HTTP(port=8000),
        "internal": HTTP(host="127.0.0.1", port=9090, metrics=True, health=True),
    }
)
```

### Automatic Framework Instrumentation

Without writing a single line of metrics code, EventStack automatically records:

| Metric Name | Prometheus Type | Labels | Description |
| --- | --- | --- | --- |
| `eventstack_rpc_requests_total` | `counter` | `action`, `status` | Total completed RPC dispatches per endpoint and HTTP/RPC status code (`200`, `400`, `401`, `429`, `500`, etc.). |
| `eventstack_rpc_duration_seconds` | `summary` | `action` | Emits `_sum` and `_count` of RPC execution latency in seconds per endpoint. |
| `eventstack_rpc_in_flight` | `gauge` | *(none)* | Currently executing RPC requests across all transports. |
| `eventstack_subscriptions_total` | `counter` | `topic`, `status` | Total processed `@Subscribe` broker messages (`status="ok"` or `"error"`). |
| `eventstack_sse_connections` | `gauge` *(dynamic)* | *(none)* | Live count of active SSE listener queues (`len(events.listeners)`). |
| `eventstack_ws_connections` | `gauge` *(dynamic)* | *(none)* | Live count of active WebSocket connections (`len(ws_hub.connections)`). |

### Recording Custom Application Metrics

Inject `Metrics` into any service, controller, middleware, or cron job:

```python
from eventstack import Metrics


class CheckoutService:
    def __init__(self, metrics: Metrics) -> None:
        self.metrics = metrics
        # Dynamic gauge evaluated lazily at Prometheus scrape time:
        self.metrics.register_gauge("checkout_pending_queue_depth", lambda: len(self._queue))
        self._queue: list[str] = []

    async def complete_order(self, tier: str, amount_usd: float) -> None:
        # 1) Counter (value must be >= 0; defaults to 1.0)
        self.metrics.inc("orders_completed_total", tier=tier)
        self.metrics.inc("revenue_usd_total", amount_usd, tier=tier)

        # 2) Gauge (set absolute value or adjust by positive/negative delta)
        self.metrics.set("last_order_amount_usd", amount_usd, tier=tier)
        self.metrics.add_gauge("active_checkouts", -1)

        # 3) Summary observation (exports <name>_sum and <name>_count)
        self.metrics.observe("order_basket_value_usd", amount_usd, tier=tier)
```

### Exposition Output & Strict Name Validation

- Metric names are validated against `^[a-zA-Z_:][a-zA-Z0-9_:]*$` and label names against `^[a-zA-Z_][a-zA-Z0-9_]*$`, raising `ValueError` immediately on invalid Prometheus identifiers.
- Label values automatically escape `\`, `\n`, and `"`, and `GET /metrics` responds with `Content-Type: text/plain; charset=utf-8` and `Cache-Control: no-store`:

```text
# TYPE eventstack_rpc_requests_total counter
eventstack_rpc_requests_total{action="orders.create",status="200"} 42
# TYPE orders_completed_total counter
orders_completed_total{tier="pro"} 19
# TYPE eventstack_sse_connections gauge
eventstack_sse_connections 3
# TYPE eventstack_rpc_duration_seconds summary
eventstack_rpc_duration_seconds_sum{action="orders.create"} 0.38412
eventstack_rpc_duration_seconds_count{action="orders.create"} 42
```

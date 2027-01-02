---
title: gRPC Server
description: Expose your EventStack RPC dispatcher over high-performance async gRPC without hand-maintaining .proto codegen pipelines.
---

# gRPC Server

<p class="es-lead">
  The <code>GRPC</code> transport (powered by <code>grpcio.aio</code>) exposes your entire EventStack <code>Dispatcher</code> over a generic unary-unary gRPC service — giving internal microservices HTTP/2 multiplexing and gRPC metadata propagation with zero <code>.proto</code> compilation steps.
</p>

::: info Prerequisite Extra
Install the `grpc` driver extra:
```sh
pip install "eventstack[grpc]"
# or in an EventStack project:
eventstack add grpc
```
:::

## Configuring `GRPC`

```python
from eventstack import EventStackConfig, GRPC, env

config = EventStackConfig(
    transports={
        "grpc": GRPC(
            host="127.0.0.1",
            port=env("GRPC_PORT", default=50051),
            timeout=30.0,
            shutdown_timeout=10.0,
        )
    }
)
```

### Configuration Fields

| Field | Type | Default | Description |
| --- | --- | --- | --- |
| `host` | `Host` | `"127.0.0.1"` | Bind interface (`"0.0.0.0"` inside containers / Kubernetes pods). |
| `port` | `Port` | `50051` | TCP port (`1..65535`). |
| `timeout` | `float \| None` | `30.0` | Maximum execution time (`> 0`) per RPC call before returning `408 REQUEST_TIMEOUT` (`None` disables). |
| `shutdown_timeout` | `float` | `10.0` | Grace period in seconds passed to `server.stop(grace)` on shutdown (`>= 0`). |

::: warning TLS Termination
Like `HTTP` and `WebSocket`, `GRPC` binds an insecure port on loopback (`127.0.0.1`) by default (`server.add_insecure_port`). In production clusters, bind behind an mTLS service mesh (Linkerd, Istio, Envoy) or private VPC network.
:::

## How the Generic gRPC Dispatcher Works

EventStack registers a generic `grpc.aio` handler on:
- **Service:** `eventstack.Dispatcher`
- **Method:** `Call` (`/eventstack.Dispatcher/Call`, unary-unary)

For every incoming call:
1. Validates the raw UTF-8 request bytes as an `ApiRequest` JSON payload (aborting with `grpc.StatusCode.INVALID_ARGUMENT` if the envelope itself is malformed).
2. Extracts gRPC `context.invocation_metadata()` and merges it into `RequestContext.headers` (so `Authorization` and `X-Request-Id` metadata work identically to HTTP!).
3. Runs the full EventStack pipeline (request scope, middleware, guards, `@Roles`, `@Throttle`, DTO validation, and handler).
4. Serializes the resulting `ApiResponse` back to UTF-8 JSON bytes.

## Calling EventStack from a Python `grpc.aio` Client

Because `/eventstack.Dispatcher/Call` exchanges raw bytes over unary-unary gRPC, any service can call it directly using `grpc.aio` without generated stubs:

```python [grpc_client.py]
import asyncio
import json
from uuid import uuid4

import grpc


async def call_eventstack(
    channel: grpc.aio.Channel,
    action: str,
    data: dict | None = None,
    *,
    token: str | None = None,
) -> dict:
    rpc = channel.unary_unary(
        "/eventstack.Dispatcher/Call",
        request_serializer=lambda b: b,
        response_deserializer=lambda b: b,
    )
    request_bytes = json.dumps({
        "id": uuid4().hex[:8],
        "action": action,
        "data": data or {},
    }).encode("utf-8")

    metadata = []
    if token:
        metadata.append(("authorization", f"Bearer {token}"))

    raw_reply = await rpc(request_bytes, metadata=metadata)
    return json.loads(raw_reply)


async def main() -> None:
    async with grpc.aio.insecure_channel("127.0.0.1:50051") as channel:
        response = await call_eventstack(
            channel,
            "users.create",
            {"name": "Ada Lovelace", "email": "ada@example.com"},
            token="service-jwt",
        )
        print(response)


if __name__ == "__main__":
    asyncio.run(main())
```

## Restricting Endpoints to gRPC Only

Use `@Endpoint(..., transport=GRPC)` (or `transport="grpc"` matching your key in `transports`) to expose internal service-to-service endpoints exclusively on gRPC while hiding them from public HTTP and WebSocket listeners:

```python
from eventstack import Controller, Endpoint, GRPC


@Controller("ledger")
class LedgerController:
    @Endpoint("settle_internal", transport=GRPC)
    async def settle_internal(self, batch_id: str) -> dict[str, str]:
        return {"settled": batch_id}
```

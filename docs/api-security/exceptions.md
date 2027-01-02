---
title: Exceptions & Mapping
description: Raise protocol-agnostic typed EventStackException subclasses and map external or domain errors cleanly via EventStackConfig(exceptions={...}).
---

# Exceptions & Mapping

<p class="es-lead">
  Raise a single typed exception anywhere in a service, guard, middleware, validator, endpoint, or broker subscriber — EventStack translates it consistently across HTTP, WebSocket, gRPC, and message brokers while protecting internal stack details.
</p>

## `EventStackException` (`HttpException`)

All framework errors inherit from `EventStackException` (also aliased as `HttpException` for familiarity with NestJS):

```python
from eventstack import EventStackException, HttpException, NotFoundException

# Use default message ("Not Found"), status (404), and code ("NOT_FOUND")
raise NotFoundException()

# Customize message and attach structured details
raise NotFoundException(
    "Invoice inv_402 does not exist",
    details={"invoice_id": "inv_402"},
)

# Define an arbitrary status and error code directly
raise EventStackException(
    "Payment provider quota exceeded",
    429,
    code="PROVIDER_QUOTA_EXCEEDED",
    details={"provider": "stripe", "retry_in_s": 30},
)
```

### Constructor Signature

```python
EventStackException(
    message: str | None = None,
    status: int | None = None,
    *,
    code: str | None = None,
    details: Any = None,
)
```

## All 18 Built-In Exception Subclasses

EventStack provides **18 standard 4xx and 5xx subclasses** in `eventstack.exceptions` (with the 9 most common subclasses also re-exported directly from top-level `eventstack`):

### 4xx Client Exceptions

| Exception Class | Status | `code` | Default Message | Top-Level `eventstack` Export |
| --- | --- | --- | --- | --- |
| `BadRequestException` | `400` | `BAD_REQUEST` | `"Bad Request"` | Yes |
| `UnauthorizedException` | `401` | `UNAUTHORIZED` | `"Unauthorized"` | Yes |
| `ForbiddenException` | `403` | `FORBIDDEN` | `"Forbidden"` | Yes |
| `NotFoundException` | `404` | `NOT_FOUND` | `"Not Found"` | Yes |
| `MethodNotAllowedException` | `405` | `METHOD_NOT_ALLOWED` | `"Method Not Allowed"` | `eventstack.exceptions` |
| `NotAcceptableException` | `406` | `NOT_ACCEPTABLE` | `"Not Acceptable"` | `eventstack.exceptions` |
| `RequestTimeoutException` | `408` | `REQUEST_TIMEOUT` | `"Request Timeout"` | `eventstack.exceptions` |
| `ConflictException` | `409` | `CONFLICT` | `"Conflict"` | Yes |
| `GoneException` | `410` | `GONE` | `"Gone"` | `eventstack.exceptions` |
| `PayloadTooLargeException` | `413` | `PAYLOAD_TOO_LARGE` | `"Payload Too Large"` | `eventstack.exceptions` |
| `UnsupportedMediaTypeException` | `415` | `UNSUPPORTED_MEDIA_TYPE` | `"Unsupported Media Type"` | `eventstack.exceptions` |
| `UnprocessableEntityException` | `422` | `UNPROCESSABLE_ENTITY` | `"Unprocessable Entity"` | Yes |
| `TooManyRequestsException` | `429` | `TOO_MANY_REQUESTS` | `"Too Many Requests"` | Yes |

### 5xx Server Exceptions

| Exception Class | Status | `code` | Default Message | Top-Level `eventstack` Export |
| --- | --- | --- | --- | --- |
| `InternalServerErrorException` | `500` | `INTERNAL_SERVER_ERROR` | `"Internal Server Error"` | Yes |
| `NotImplementedException` | `501` | `NOT_IMPLEMENTED` | `"Not Implemented"` | `eventstack.exceptions` |
| `BadGatewayException` | `502` | `BAD_GATEWAY` | `"Bad Gateway"` | `eventstack.exceptions` |
| `ServiceUnavailableException` | `503` | `SERVICE_UNAVAILABLE` | `"Service Unavailable"` | Yes |
| `GatewayTimeoutException` | `504` | `GATEWAY_TIMEOUT` | `"Gateway Timeout"` | `eventstack.exceptions` |

## Security & Logging Semantics

How the `Dispatcher` and `@Subscribe` runner treat raised exceptions depends on their status range:

1. **4xx Exceptions (`status < 500`):**
   - Returned cleanly to the caller in `ApiResponse` (`HTTP` also sets the matching HTTP status code, e.g. `404`).
   - Logged at **`WARNING`** level (so noisy client errors never trigger `Logging(on_error=...)` PagerDuty/Sentry callbacks!).
   - In `@Subscribe`, 4xx errors **do not trigger retries** — they immediately emit an error reply / DLQ envelope on attempt 1.
2. **5xx `EventStackException`s (`status >= 500`):**
   - Returned with their explicit `message`, `status`, `code`, and `details`.
   - Logged at **`ERROR`** level and forwarded to `Logging(on_error=...)` if configured.
   - In `@Subscribe`, 5xx errors **trigger exponential backoff retries** up to `retries` before routing to DLQ.
3. **Unexpected / Unmapped Exceptions (e.g., `ZeroDivisionError`, `KeyError`):**
   - Logged with full stack trace (`Logger("Router").exception(...)`) and forwarded to `on_error`.
   - Returned to external RPC clients as a sanitized `500 INTERNAL_SERVER_ERROR` with `"Internal server error"` — **never leaking internal exception strings, SQL queries, or file paths**.

## Domain Exception Mapping (`exceptions={...}`)

Keep your domain layer and third-party SDKs (SQLAlchemy, Stripe, httpx, asyncpg) completely free of framework imports by mapping their exceptions centrally in `EventStackConfig(exceptions={...})`:

```python
from eventstack import (
    BadRequestException,
    ConflictException,
    EventStackConfig,
    ServiceUnavailableException,
)
from eventstack.exceptions import BadGatewayException


class EmailAlreadyTakenError(Exception):
    pass


class StripeCardError(Exception):
    def __init__(self, user_message: str, decline_code: str) -> None:
        super().__init__("raw internal stripe error")
        self.user_message = user_message
        self.decline_code = decline_code


config = EventStackConfig(
    exceptions={
        # 1) Direct class mapping -> ConflictException(str(exc))
        EmailAlreadyTakenError: ConflictException,

        # 2) Callable mapper -> full control over message, code, and details
        StripeCardError: lambda exc: BadRequestException(
            exc.user_message,
            code="CARD_DECLINED",
            details={"decline_code": exc.decline_code},
        ),

        # 3) MRO-aware hierarchy: ConnectionRefusedError (subclass of OSError)
        #    matches BadGatewayException (502), while other OSErrors map to 503!
        OSError: ServiceUnavailableException,
        ConnectionRefusedError: BadGatewayException,
    },
)
```

### How MRO Resolution Works

- `ExceptionRegistry.resolve(exc)` walks `type(exc).__mro__` from **most specific to base class**. Because `ConnectionRefusedError.__mro__` visits `ConnectionRefusedError` before `OSError`, dictionary insertion order cannot cause a base class to shadow a more specific subclass.
- Exception mappers apply identically to **both** RPC `@Endpoint` dispatches and `@Subscribe` broker handlers (including retry classification and `@Subscribe(..., reply="...")` error replies).
- If a custom callable mapper itself crashes at runtime, EventStack catches the mapper failure, logs the traceback, and falls back to a safe `500 INTERNAL_SERVER_ERROR`.

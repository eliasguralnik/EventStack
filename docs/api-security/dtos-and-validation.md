---
title: DTOs & Validation
description: Validate and transform RPC and broker payloads with Dto, DtoConfig, Field(..., error=...), Email, NonEmptyStr, PositiveInt, Secret, and validators.
---

# DTOs & Validation

<p class="es-lead">
  EventStack compiles type-annotated handler signatures into cached Pydantic v2 validators, automatically validating both <code>@Endpoint</code> RPC calls and <code>@Subscribe</code> broker messages before your handler code executes.
</p>

## Defining a `Dto`

Subclass `Dto` (exported from `eventstack` and `eventstack.dto`) to model structured payloads:

```python
from enum import Enum

from eventstack import Dto
from eventstack.dto import (
    Email,
    Field,
    NonEmptyStr,
    PositiveInt,
    Secret,
    computed,
    model_validator,
    validator,
)


class Plan(str, Enum):
    FREE = "free"
    PRO = "pro"


class AddressDto(Dto):
    city: NonEmptyStr
    zip_code: str = Field(pattern=r"^\d{5}$", error="ZIP code must be 5 digits")


class RegisterUserDto(Dto):
    name: NonEmptyStr = Field(min_length=2, max_length=50)
    email: Email
    age: PositiveInt = Field(ge=18, le=120)
    password: Secret = Field(min_length=8)
    plan: Plan = Plan.FREE
    address: AddressDto | None = None

    @validator("name")
    def strip_extra_spaces(cls, value: str) -> str:
        return " ".join(value.split())

    @model_validator
    def reject_name_in_password(self) -> "RegisterUserDto":
        if self.name.lower() in self.password.get_secret_value().lower():
            raise ValueError("Password must not contain your name")
        return self

    @computed
    @property
    def display_label(self) -> str:
        return f"{self.name} <{self.email}>"
```

### Safe Defaults & Serialization Helpers

By default, `Dto` configures `ConfigDict(extra="ignore", populate_by_name=True)`:
- **Mass-assignment protection (`extra="ignore"`):** Unknown fields sent by clients (such as `"is_admin": true`) are silently stripped during validation so unexpected keys never reach your domain objects.
- **Strict mode (`DtoConfig`):** To reject unknown fields with a `400 BAD_REQUEST` instead of stripping them, override `model_config` with `DtoConfig(extra="forbid")`:

```python
from eventstack import Dto
from eventstack.dto import DtoConfig, NonEmptyStr


class StrictCouponDto(Dto):
    model_config = DtoConfig(extra="forbid")
    code: NonEmptyStr
```

Every `Dto` instance also provides two convenience serialization methods:
- `dto.to_dict(*, exclude_none: bool = False) -> dict[str, Any]`
- `dto.to_json(*, exclude_none: bool = False) -> str`

## Built-In Validated Types

Import ready-to-use scalar types from `eventstack.dto`:

| Type | Underlying Base | Validation & Normalization Behavior |
| --- | --- | --- |
| `Email` | `str` | Strips whitespace, lowercases (`"  Ada@Example.COM "` -> `"ada@example.com"`), and validates `^[^@\s]+@[^@\s]+\.[^@\s]+$` (`"Invalid email address"`). |
| `NonEmptyStr` | `str` | Strips leading/trailing whitespace and rejects empty or whitespace-only strings (`"String must not be empty"`). |
| `PositiveInt` | `int` | Coerces integer inputs (e.g., `"12"` -> `12`) and enforces `> 0`. |
| `Secret` | `pydantic.SecretStr` | Masks sensitive strings in `repr()`, tracebacks, and `Logger` / `@Log` output (`"********"`). Access raw text via `.get_secret_value()`. |

## Custom Field Errors (`Field(..., error=...)`)

`eventstack.dto.Field` wraps Pydantic's `Field` with an additional `error=` parameter that lets you override error messages — or even change the HTTP/RPC exception status code — per field without writing custom try/except boilerplate:

1. **`error="Custom message"` (`str`):** Keeps the default `400 BAD_REQUEST` response while replacing Pydantic's technical message with your user-facing string (works on nested `Dto` fields too, such as `address.zip_code`).
2. **`error=UnprocessableEntityException("...")` or `error=UnprocessableEntityException`:** Raises that typed `EventStackException` status and code (e.g., `422 UNPROCESSABLE_ENTITY`) while still attaching the structured `details` array!

```python
from eventstack import Dto, ForbiddenException, UnprocessableEntityException
from eventstack.dto import Email, Field, Secret, validator


class SignupDto(Dto):
    email: Email = Field(error="Please enter a valid work email")
    password: Secret = Field(
        min_length=10,
        error=UnprocessableEntityException("Password must be at least 10 characters"),
    )

    @validator("email")
    def block_disposable_domains(cls, value: str) -> str:
        if value.endswith("@disposable.test"):
            # Raising any EventStackException inside a validator propagates directly!
            raise ForbiddenException("Disposable email domains are not permitted")
        return value
```

## Validators & Computed Fields

- `@validator(*fields, mode="after", check_fields=None)` — Field-level validator wrapping Pydantic's `@field_validator`. Raising `ValueError("reason")` automatically strips Pydantic's `"Value error, "` prefix so clients receive `"reason"` cleanly.
- `@model_validator` or `@model_validator(mode="before" | "after")` — Cross-field model validator supporting both bare `@model_validator` and parameterized `@model_validator(mode="before")` syntax.
- `@computed` — Wraps `@computed_field`; combine with `@property` to include derived attributes in `.to_dict()`, `.to_json()`, and JSON schemas.

## Handler Signature Modes

EventStack's `_compile_handler_spec` compiler supports **four** flexible handler signatures on both `@Endpoint` and `@Subscribe`:

### 1. Single DTO Parameter (Flat or Wrapped Payloads)

When a handler declares a single `Dto` (or `pydantic.BaseModel`) payload parameter (plus optional `ctx: RequestContext`), clients can pass **flat JSON** directly — or wrap it under the parameter name:

```python
@Endpoint("create")
async def create(self, data: RegisterUserDto, ctx: RequestContext) -> dict:
    ...
```

Both payloads validate identically:
- Flat: `{"name": "Elias", "email": "elias@example.com", ...}`
- Wrapped: `{"data": {"name": "Elias", "email": "elias@example.com", ...}}` (unwrapped automatically as long as `"data"` is not itself a field on `RegisterUserDto`).

### 2. Multiple Typed Parameters, Primitives & Dataclasses

For lightweight endpoints, skip creating a `Dto` class and annotate parameters directly with `UUID`, `int`, `bool`, `PositiveInt`, `Enum`, `list[str]`, or `@dataclass` types:

```python
from dataclasses import dataclass
from uuid import UUID
from eventstack.dto import PositiveInt


@dataclass
class FilterSpec:
    tag: str
    limit: int = 10


@Controller("items")
class ItemsController:
    @Endpoint("search")
    async def search(
        self,
        tenant_id: UUID,
        limit: PositiveInt = 20,
        include_archived: bool = False,
        filter: FilterSpec | None = None,
    ) -> dict:
        ...
```

EventStack compiles a `TypeAdapter` per parameter, coerces compatible types (`"20"` -> `20`, `"false"` -> `False`, string -> `UUID`), marks parameters without defaults as required (`{"field": "tenant_id", "message": "Field required"}`), and aggregates **all** parameter errors in one pass.

### 3. Arbitrary Keyword Passthrough (`**kwargs`)

If a handler accepts `**kwargs`, extra keys in `data` not matching named parameters are passed straight through into `kwargs`.

## Structured Validation Error Format

Whenever validation fails (and no custom `EventStackException` override was specified), EventStack raises `BadRequestException("Validation failed", details=[...])`:

```json
{
  "id": "req-9",
  "success": false,
  "data": null,
  "error": "Validation failed",
  "status": 400,
  "code": "BAD_REQUEST",
  "details": [
    { "field": "email", "message": "Invalid email address" },
    { "field": "address.zip_code", "message": "ZIP code must be 5 digits" }
  ]
}
```

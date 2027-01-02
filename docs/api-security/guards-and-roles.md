---
title: Guards, Auth & Roles
description: Protect endpoints, SSE streams, and WebSocket connections with DI-powered Guards, @UseGuards, @Public, @Roles, and RolesGuard.
---

# Guards, Auth & Roles

<p class="es-lead">
  Guards determine whether an incoming request is authorized to proceed — running <strong>before</strong> rate-limit buckets are consumed or DTO validation parses untrusted payloads.
</p>

## Writing a `Guard`

Subclass `Guard` and implement `can_activate(self, ctx: RequestContext) -> bool` (either `async def` or synchronous `def`):

- Return `True` to allow execution to continue.
- Return `False` to reject the request with `403 FORBIDDEN` (`ForbiddenException`).
- Or raise a specific `EventStackException` — such as `UnauthorizedException("Missing token")` (`401`) — for precise error messages and status codes.

Because guards are resolved through the DI container, they can inject any registered service (including `Scope.REQUEST` providers shared with the controller!):

```python
from eventstack import (
    Controller,
    Endpoint,
    Guard,
    Module,
    Public,
    RequestContext,
    UnauthorizedException,
    UseGuards,
)


class TokenVerifier:
    async def verify_bearer(self, header: str) -> dict[str, object]:
        if not header.startswith("Bearer "):
            raise UnauthorizedException("Expected Bearer token")
        token = header.removeprefix("Bearer ").strip()
        # Verify JWT / session token...
        return {"id": "usr_42", "name": "Ada", "roles": ["editor"]}


class AuthGuard(Guard):
    def __init__(self, verifier: TokenVerifier) -> None:
        self.verifier = verifier

    async def can_activate(self, ctx: RequestContext) -> bool:
        raw = ctx.headers.get("Authorization")  # Case-insensitive lookup
        if not raw:
            raise UnauthorizedException("Missing Authorization header")
        ctx.user = await self.verifier.verify_bearer(raw)
        return True
```

::: info Auto-Instantiation vs Explicit Registration
You do **not** have to list `AuthGuard` in `@Module(providers=[...])` unless you want to configure a custom scope or override the guard in `TestStack.use(AuthGuard, ...)`. If a guard class isn't explicitly registered, `GuardRegistry` automatically inspects its `__init__` and resolves its registered dependencies (`TokenVerifier`) from the container!
:::

## Applying Guards & `@Public()`

Guards can be attached at **three** levels and execute in outer-to-inner order:

`Global Guards -> Controller @UseGuards -> Endpoint @UseGuards`

```python
@Controller("articles")
@UseGuards(AuthGuard)
class ArticlesController:
    @Endpoint("list")
    @Public()
    async def list_public(self) -> list[dict]:
        # @Public() skips global guards, controller guards, AND @Roles!
        return []

    @Endpoint("create")
    async def create(self, title: str, ctx: RequestContext) -> dict:
        # Protected by AuthGuard; ctx.user is populated
        return {"title": title, "author_id": ctx.user["id"]}

    @Endpoint("purge")
    @UseGuards(IpAllowlistGuard)
    async def purge(self) -> dict:
        # Runs Global Guards -> AuthGuard -> IpAllowlistGuard
        return {"purged": True}
```

To protect **every** endpoint in your application by default (opt-out security), configure `AuthGuard` globally in `EventStackConfig` and mark only open endpoints (like login or public webhooks) with `@Public()`:

```python
config = EventStackConfig(
    guards=[AuthGuard],
    transports={"api": HTTP(port=8000)},
)
```

::: tip Stacking Multiple `@UseGuards` Decorators
You can pass multiple guards to a single decorator (`@UseGuards(FirstGuard, SecondGuard)`) or stack decorators vertically — both execute top-to-bottom in declaration order. If an `@Public()` endpoint explicitly carries its own endpoint-level `@UseGuards(WebhookSignatureGuard)`, global and controller guards are skipped while `WebhookSignatureGuard` still runs!
:::

## Role-Based Access Control (`@Roles` & `RolesGuard`)

Decorate any `@Controller` or `@Endpoint` with `@Roles(*roles)` using string names or `Enum` members:

```python
from enum import Enum
from eventstack import Controller, Endpoint, Public, RequestContext, Roles, UseGuards


class Role(str, Enum):
    ADMIN = "admin"
    MODERATOR = "moderator"
    MEMBER = "member"


@Controller("moderation")
@UseGuards(AuthGuard)
@Roles(Role.ADMIN)  # Default for all endpoints in this controller
class ModerationController:
    @Endpoint("delete_account")
    async def delete_account(self, user_id: str) -> dict[str, str]:
        # Requires Role.ADMIN
        return {"deleted": user_id}

    @Endpoint("review_flag")
    @Roles(Role.ADMIN, Role.MODERATOR)
    async def review_flag(self, flag_id: str, ctx: RequestContext) -> dict:
        # Overrides controller @Roles -> allows ADMIN OR MODERATOR
        return {"flag_id": flag_id, "allowed_roles": list(ctx.roles)}

    @Endpoint("guidelines")
    @Public()
    async def guidelines(self) -> str:
        # @Public() clears required roles too
        return "Community guidelines..."
```

### How Automatic Role Enforcement Works

You do **not** need to add `RolesGuard` to `@UseGuards(...)` manually! Whenever an active route has `@Roles(...)` (and is not `@Public()`):

1. All configured global, controller, and endpoint guards run first (allowing your `AuthGuard` to populate `ctx.user`).
2. `GuardRegistry` automatically executes `RolesGuard` afterward:
   - If `ctx.user is None` -> raises `UnauthorizedException("Authentication required")` (`401`).
   - Extracts roles from `ctx.user` supporting **all** common shapes:
     - `dict` / `Mapping`: `user["role"]` and/or `user["roles"]`
     - Custom objects / dataclasses / ORM models: `user.role` and/or `user.roles`
     - Values can be a single `str`, an `Enum`, or any iterable (`list`, `set`, `tuple`) of strings/`Enum`s.
   - Checks whether the user holds **at least one** of `ctx.roles` (`OR` semantics). If not -> raises `ForbiddenException("Insufficient role")` (`403`).

### Customizing or Subclassing `RolesGuard`

If you need custom RBAC logic (such as superuser wildcards, hierarchical permissions, or audit logging on role checks), subclass `RolesGuard` and register it either in `EventStackConfig(guards=[...])` or via `provide(RolesGuard, use_class=CustomRolesGuard)`:

```python
from eventstack import EventStackConfig, RequestContext, RolesGuard


class HierarchicalRolesGuard(RolesGuard):
    def can_activate(self, ctx: RequestContext) -> bool:
        # Superadmins bypass every @Roles(...) requirement automatically
        if isinstance(ctx.user, dict) and ctx.user.get("is_superadmin"):
            return True
        return super().can_activate(ctx)


config = EventStackConfig(
    guards=[AuthGuard, HierarchicalRolesGuard()],
)
```

::: info Single-Execution Guarantee
When a `RolesGuard` (or any subclass of `RolesGuard`) is present anywhere in your explicit guard chain, `GuardRegistry` tracks `roles_checked = True` and guarantees `RolesGuard` runs **exactly once** — never double-checking after the chain completes.
:::

## Transport-Level Guards (SSE & WebSocket)

Guards also protect long-lived streaming connections before the stream opens:
- **Server-Sent Events:** `HTTP(sse=True, sse_guards=[AuthGuard, ChannelGuard])` runs before opening `GET /events` (`ctx.action == "sse.events"`, `ctx.data == {"channels": [...], "query": {...}}`).
- **WebSocket Handshakes:** `WebSocket(guards=[WsAuthGuard])` runs on connection establishment (`ctx.action == "ws.connect"`, `ctx.state["ws"] == connection`), closing unauthorized connections with WebSocket code `4401` (`401`) or `4403` (`403`).

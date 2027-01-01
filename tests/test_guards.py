from dataclasses import dataclass
from enum import Enum
import unittest

from pydantic import ValidationError

from eventstack import (
    Dto,
    EventStackConfig,
    Guard,
    Module,
    Public,
    RequestContext,
    Roles,
    RolesGuard,
    Scope,
    UnauthorizedException,
    UseGuards,
    provide,
)
from eventstack.api import Controller, Endpoint
from eventstack.dto import NonEmptyStr
from eventstack.testing import TestStack, expect


class TokenService:
    async def verify(self, raw_header: str) -> dict[str, str]:
        if raw_header == "Bearer admin-token":
            return {"id": "1", "name": "Elias", "role": "admin"}
        if raw_header == "Bearer user-token":
            return {"id": "2", "name": "Ada", "role": "member"}
        raise UnauthorizedException("Invalid token")


class AuthGuard(Guard):
    def __init__(self, tokens: TokenService) -> None:
        self.tokens = tokens

    async def can_activate(self, ctx: RequestContext) -> bool:
        token = ctx.headers.get("Authorization")
        if not token:
            raise UnauthorizedException("Missing token")
        ctx.user = await self.tokens.verify(token)
        return True


class AdminGuard(Guard):
    def can_activate(self, ctx: RequestContext) -> bool:
        return bool(ctx.user and ctx.user.get("role") == "admin")


class UpdateBioDto(Dto):
    bio: NonEmptyStr


class GuardsTests(unittest.IsolatedAsyncioTestCase):
    async def test_controller_endpoint_guards_public_and_context_injection(self) -> None:
        @Controller("users")
        @UseGuards(AuthGuard)
        class UsersController:
            @Endpoint("me")
            async def me(self, ctx: RequestContext) -> dict[str, object]:
                return {
                    "user": ctx.user,
                    "action": ctx.action,
                    "transport": ctx.transport,
                    "has_req_id": bool(ctx.request_id),
                }

            @Endpoint("update_bio")
            async def update_bio(self, data: UpdateBioDto, ctx: RequestContext) -> dict[str, str]:
                return {"user": ctx.user["name"], "bio": data.bio}

            @Endpoint("delete")
            @UseGuards(AdminGuard)
            async def delete(self, user_id: str) -> dict[str, str]:
                return {"deleted": user_id}

            @Endpoint("health")
            @Public()
            async def health(self) -> str:
                return "ok"

        @Module(providers=[TokenService], controllers=[UsersController])
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            # Missing token -> 401
            r1 = await stack.call("users.me")
            expect(r1).error("Missing token", status=401, code="UNAUTHORIZED")

            # Valid user token (case-insensitive header) -> 200 with ctx.user
            r2 = await stack.call("users.me", headers={"authorization": "Bearer user-token"})
            expect(r2).ok()
            expect(r2.data["user"]).equal({"id": "2", "name": "Ada", "role": "member"})
            expect(r2.data["action"]).equal("users.me")
            expect(r2.data["transport"]).equal("test")
            expect(r2.data["has_req_id"]).is_true()

            # Single DTO + RequestContext side by side
            r3 = await stack.call(
                "users.update_bio",
                bio="  Building EventStack  ",
                headers={"Authorization": "Bearer user-token"},
            )
            expect(r3).ok({"user": "Ada", "bio": "Building EventStack"})

            # Guard runs BEFORE DTO validation (missing token -> 401, not 400)
            r4 = await stack.call("users.update_bio", bio="   ")
            expect(r4).error("Missing token", status=401, code="UNAUTHORIZED")

            # Endpoint-level AdminGuard returns False -> 403 FORBIDDEN
            r5 = await stack.call(
                "users.delete",
                user_id="99",
                headers={"authorization": "Bearer user-token"},
            )
            expect(r5).error("Forbidden", status=403, code="FORBIDDEN")

            # Admin token passes both AuthGuard and AdminGuard
            r6 = await stack.call(
                "users.delete",
                user_id="99",
                headers={"authorization": "Bearer admin-token"},
            )
            expect(r6).ok({"deleted": "99"})

            # @Public() skips controller-level AuthGuard
            r7 = await stack.call("users.health")
            expect(r7).ok("ok")

    async def test_global_guards_order_and_public_override(self) -> None:
        order: list[str] = []

        class GlobalGuard(Guard):
            async def can_activate(self, ctx: RequestContext) -> bool:
                order.append("global")
                ctx.state["trace"] = ["global"]
                return True

        class ControllerGuard(Guard):
            async def can_activate(self, ctx: RequestContext) -> bool:
                order.append("controller")
                ctx.state.setdefault("trace", []).append("controller")
                return True

        class EndpointGuard(Guard):
            async def can_activate(self, ctx: RequestContext) -> bool:
                order.append("endpoint")
                ctx.state.setdefault("trace", []).append("endpoint")
                return True

        @Controller("orders")
        @UseGuards(ControllerGuard)
        class OrdersController:
            @Endpoint("create")
            @UseGuards(EndpointGuard)
            async def create(self, ctx: RequestContext) -> list[str]:
                order.append("handler")
                return ctx.state["trace"]

            @Endpoint("public_status")
            @Public()
            async def public_status(self) -> str:
                order.append("public_handler")
                return "open"

        @Module(controllers=[OrdersController])
        class AppModule:
            pass

        config = EventStackConfig(guards=[GlobalGuard])
        async with TestStack(AppModule, config=config) as stack:
            r1 = await stack.call("orders.create")
            expect(r1).ok(["global", "controller", "endpoint"])
            expect(order).equal(["global", "controller", "endpoint", "handler"])

            order.clear()
            r2 = await stack.call("orders.public_status")
            expect(r2).ok("open")
            expect(order).equal(["public_handler"])

    async def test_guard_shares_request_scope_and_can_be_overridden_in_tests(self) -> None:
        class RequestTracker:
            def __init__(self) -> None:
                self.marks: list[str] = []

        class ScopedGuard(Guard):
            def __init__(self, tracker: RequestTracker) -> None:
                self.tracker = tracker

            async def can_activate(self, ctx: RequestContext) -> bool:
                self.tracker.marks.append("guard")
                return True

        @Controller("scoped")
        @UseGuards(ScopedGuard)
        class ScopedController:
            def __init__(self, tracker: RequestTracker) -> None:
                self.tracker = tracker

            @Endpoint("check")
            async def check(self) -> list[str]:
                self.tracker.marks.append("controller")
                return list(self.tracker.marks)

        @Module(
            providers=[
                provide(RequestTracker, use_class=RequestTracker, scope=Scope.REQUEST),
                ScopedGuard,
            ],
            controllers=[ScopedController],
        )
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            r1 = await stack.call("scoped.check")
            expect(r1).ok(["guard", "controller"])
            # Second request gets a fresh RequestTracker
            r2 = await stack.call("scoped.check")
            expect(r2).ok(["guard", "controller"])

        # Override guard in TestStack
        class DenyGuard(Guard):
            async def can_activate(self, ctx: RequestContext) -> bool:
                return False

        async with TestStack(AppModule).use(ScopedGuard, DenyGuard()) as stack:
            r3 = await stack.call("scoped.check")
            expect(r3).error("Forbidden", status=403, code="FORBIDDEN")

    def test_invalid_guards_rejected_early(self) -> None:
        with self.assertRaises(TypeError):
            UseGuards("not-a-guard")  # type: ignore[arg-type]

        with self.assertRaises(ValueError):
            UseGuards()

        with self.assertRaises(ValidationError):
            EventStackConfig(guards=["not-a-guard"])

    async def test_roles_auto_check_multiple_roles_enums_and_override(self) -> None:
        class Role(str, Enum):
            ADMIN = "admin"
            MOD = "moderator"
            USER = "user"

        class MultiRoleTokenService:
            async def verify(self, raw_header: str) -> object:
                if raw_header == "Bearer admin":
                    return {"id": "1", "role": "admin"}
                if raw_header == "Bearer mod":
                    return {"id": "2", "roles": ["member", "moderator"]}
                if raw_header == "Bearer user":
                    return {"id": "3", "role": Role.USER}
                if raw_header == "Bearer obj":
                    @dataclass
                    class UserObj:
                        roles: list[str]
                    return UserObj(roles=["moderator"])
                raise UnauthorizedException("Invalid token")

        class MultiAuthGuard(Guard):
            def __init__(self, tokens: MultiRoleTokenService) -> None:
                self.tokens = tokens

            async def can_activate(self, ctx: RequestContext) -> bool:
                token = ctx.headers.get("authorization")
                if not token:
                    return True  # intentionally leave ctx.user=None to test 401 from Roles
                ctx.user = await self.tokens.verify(token)
                return True

        @Controller("admin")
        @UseGuards(MultiAuthGuard)
        @Roles(Role.ADMIN)
        class AdminController:
            @Endpoint("nuke")
            async def nuke(self) -> str:
                return "nuked"

            @Endpoint("moderate")
            @Roles("admin", "moderator")
            async def moderate(self, ctx: RequestContext) -> list[str]:
                return list(ctx.roles)

            @Endpoint("open")
            @Public()
            async def open(self) -> str:
                return "open"

        @Module(providers=[MultiRoleTokenService], controllers=[AdminController])
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            # No ctx.user -> 401 automatically
            r_unauth = await stack.call("admin.nuke")
            expect(r_unauth).error("Authentication required", status=401, code="UNAUTHORIZED")

            # Wrong role -> 403 automatically
            r_user = await stack.call("admin.nuke", headers={"authorization": "Bearer user"})
            expect(r_user).error("Insufficient role", status=403, code="FORBIDDEN")

            # Controller @Roles(Role.ADMIN) allows admin
            r_admin = await stack.call("admin.nuke", headers={"authorization": "Bearer admin"})
            expect(r_admin).ok("nuked")

            # Endpoint @Roles("admin", "moderator") overrides controller @Roles(Role.ADMIN)
            r_mod_list = await stack.call("admin.moderate", headers={"authorization": "Bearer mod"})
            expect(r_mod_list).ok(["admin", "moderator"])

            r_mod_obj = await stack.call("admin.moderate", headers={"authorization": "Bearer obj"})
            expect(r_mod_obj).ok(["admin", "moderator"])

            r_mod_denied = await stack.call("admin.moderate", headers={"authorization": "Bearer user"})
            expect(r_mod_denied).error("Insufficient role", status=403, code="FORBIDDEN")

            # @Public() skips both guards and @Roles
            r_open = await stack.call("admin.open")
            expect(r_open).ok("open")

    async def test_roles_explicit_guard_and_custom_subclass_no_double_run(self) -> None:
        calls: list[str] = []

        class CountingRolesGuard(RolesGuard):
            def can_activate(self, ctx: RequestContext) -> bool:
                calls.append(f"roles:{','.join(ctx.roles)}")
                return super().can_activate(ctx)

        class FakeAuth(Guard):
            def can_activate(self, ctx: RequestContext) -> bool:
                calls.append("auth")
                ctx.user = {"role": ctx.headers.get("x-role", "member")}
                return True

        @Controller("posts")
        @UseGuards(FakeAuth)
        class PostsController:
            @Endpoint("publish")
            @Roles("editor", "admin")
            async def publish(self, ctx: RequestContext) -> list[str]:
                return list(ctx.roles)

            @Endpoint("read")
            async def read(self) -> str:
                return "ok"

        @Module(controllers=[PostsController])
        class AppModule:
            pass

        # Explicit global order: FakeAuth -> CountingRolesGuard (must run only once!)
        config = EventStackConfig(guards=[FakeAuth, CountingRolesGuard()])
        async with TestStack(AppModule, config=config) as stack:
            r1 = await stack.call("posts.publish", headers={"x-role": "editor"})
            expect(r1).ok(["editor", "admin"])
            # FakeAuth runs via global + controller; CountingRolesGuard must run exactly once
            expect(calls.count("roles:editor,admin")).equal(1)

            calls.clear()
            r2 = await stack.call("posts.publish", headers={"x-role": "member"})
            expect(r2).error("Insufficient role", status=403, code="FORBIDDEN")
            expect(calls.count("roles:editor,admin")).equal(1)

            # Endpoint without @Roles still succeeds with explicit RolesGuard
            r3 = await stack.call("posts.read", headers={"x-role": "member"})
            expect(r3).ok("ok")

        # Test overriding RolesGuard via TestStack.use()
        class AllowAllRoles(RolesGuard):
            def can_activate(self, ctx: RequestContext) -> bool:
                return True

        @Module(providers=[RolesGuard], controllers=[PostsController])
        class OverrideModule:
            pass

        async with TestStack(OverrideModule).use(RolesGuard, AllowAllRoles()) as stack:
            r4 = await stack.call("posts.publish", headers={"x-role": "member"})
            expect(r4).ok(["editor", "admin"])

    def test_invalid_roles_rejected_early(self) -> None:
        with self.assertRaises(ValueError):
            Roles()
        with self.assertRaises(ValueError):
            Roles("   ")
        with self.assertRaises(ValueError):
            Roles(123)  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()

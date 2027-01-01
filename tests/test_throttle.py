import unittest

from eventstack import (
    Controller,
    Endpoint,
    EventStackConfig,
    GRPC,
    Guard,
    HTTP,
    MemoryThrottleStore,
    Module,
    Public,
    RequestContext,
    Throttle,
    ThrottleConfig,
    ThrottleStore,
    UseGuards,
    provide,
)
from eventstack.api import ApiRequest, Dispatcher
from eventstack.testing import TestStack, expect


class ThrottleTests(unittest.IsolatedAsyncioTestCase):
    async def test_endpoint_and_public_throttle_with_sliding_window(self) -> None:
        now = 100.0
        store = MemoryThrottleStore(clock=lambda: now)

        @Controller("auth")
        class AuthController:
            @Endpoint("login")
            @Public()
            @Throttle(limit=2, window=10.0, message="Too many login attempts")
            async def login(self, email: str) -> dict[str, str]:
                return {"ok": email}

        @Module(
            providers=[provide(ThrottleStore, use_value=store)],
            controllers=[AuthController],
        )
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            # First 2 calls pass
            expect(await stack.call("auth.login", email="a@b.com")).ok({"ok": "a@b.com"})
            expect(await stack.call("auth.login", email="a@b.com")).ok({"ok": "a@b.com"})

            # 3rd call hits 429 TOO_MANY_REQUESTS
            blocked = await stack.call("auth.login", email="a@b.com")
            expect(blocked).error(
                "Too many login attempts",
                status=429,
                code="TOO_MANY_REQUESTS",
            )
            assert isinstance(blocked.details, dict)
            expect(blocked.details["limit"]).equal(2)
            expect(blocked.details["window_s"]).equal(10.0)

            # Advance clock past the 10s window -> allowed again
            now += 10.1
            expect(await stack.call("auth.login", email="a@b.com")).ok({"ok": "a@b.com"})

    async def test_per_user_per_ip_and_custom_key_throttling(self) -> None:
        class FakeAuth(Guard):
            def can_activate(self, ctx: RequestContext) -> bool:
                uid = ctx.headers.get("x-user")
                if uid:
                    ctx.user = {"id": uid}
                return True

        @Controller("api")
        @UseGuards(FakeAuth)
        @Throttle(limit=1, window=60.0)
        class ApiController:
            @Endpoint("search")
            async def search(self) -> str:
                return "results"

            @Endpoint("reset")
            @Throttle(limit=1, window=60.0, key=lambda ctx: f"email:{ctx.data.get('email')}")
            async def reset(self, email: str) -> str:
                return f"sent:{email}"

        @Module(controllers=[ApiController])
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            # User 1 and User 2 have separate buckets
            expect(await stack.call("api.search", headers={"x-user": "1"})).ok("results")
            expect(await stack.call("api.search", headers={"x-user": "2"})).ok("results")
            # User 1 second call -> 429
            expect(await stack.call("api.search", headers={"x-user": "1"})).error(
                "Too many requests", status=429, code="TOO_MANY_REQUESTS"
            )

            # Different IPs via X-Forwarded-For have separate buckets
            expect(await stack.call("api.search", headers={"x-forwarded-for": "1.1.1.1"})).ok("results")
            expect(await stack.call("api.search", headers={"x-forwarded-for": "2.2.2.2"})).ok("results")
            expect(await stack.call("api.search", headers={"x-forwarded-for": "1.1.1.1"})).error(
                "Too many requests", status=429, code="TOO_MANY_REQUESTS"
            )

            # Custom key per email overrides controller throttle
            expect(await stack.call("api.reset", email="a@test.com")).ok("sent:a@test.com")
            expect(await stack.call("api.reset", email="b@test.com")).ok("sent:b@test.com")
            expect(await stack.call("api.reset", email="a@test.com")).error(
                "Too many requests", status=429, code="TOO_MANY_REQUESTS"
            )

            # Schema exposes throttle metadata
            schema = stack.schema()
            expect(schema["actions"]["api.search"]["throttle"]).equal(
                {"limit": 1, "window": 60.0}
            )

    def test_invalid_throttle_arguments_rejected(self) -> None:
        with self.assertRaises(ValueError):
            Throttle(0)
        with self.assertRaises(ValueError):
            Throttle(5, window=0)
        with self.assertRaises(TypeError):
            Throttle(5, key="not-callable")  # type: ignore[arg-type]

    async def test_global_config_throttle_overridden_or_disabled_by_decorator(self) -> None:
        @Controller("shop")
        class ShopController:
            @Endpoint("list")
            async def list_items(self) -> str:
                return "items"

            @Endpoint("checkout")
            @Throttle(limit=1, window=60)
            async def checkout(self) -> str:
                return "paid"

            @Endpoint("health_ping")
            @Throttle(False)
            async def health_ping(self) -> str:
                return "ok"

        @Module(controllers=[ShopController])
        class AppModule:
            pass

        config = EventStackConfig(throttle=ThrottleConfig(limit=2, window=60))
        async with TestStack(AppModule, config=config) as stack:
            # Global limit=2 applies to shop.list
            expect(await stack.call("shop.list")).ok("items")
            expect(await stack.call("shop.list")).ok("items")
            expect(await stack.call("shop.list")).error(
                "Too many requests", status=429, code="TOO_MANY_REQUESTS"
            )

            # @Throttle(limit=1) overrides global limit=2 on shop.checkout
            expect(await stack.call("shop.checkout")).ok("paid")
            expect(await stack.call("shop.checkout")).error(
                "Too many requests", status=429, code="TOO_MANY_REQUESTS"
            )

            # @Throttle(False) disables global throttling on shop.health_ping
            for _ in range(5):
                expect(await stack.call("shop.health_ping")).ok("ok")

            # Schema reflects global, overridden, and disabled throttle
            schema = stack.schema()
            expect(schema["actions"]["shop.list"]["throttle"]).equal({"limit": 2, "window": 60.0})
            expect(schema["actions"]["shop.checkout"]["throttle"]).equal({"limit": 1, "window": 60.0})
            expect(schema["actions"]["shop.health_ping"]["throttle"]).is_none()

    async def test_request_id_rate_limit_headers_and_shutdown_timeout(self) -> None:
        expect(HTTP().shutdown_timeout).equal(10.0)
        expect(GRPC(shutdown_timeout=5.0).shutdown_timeout).equal(5.0)

        @Controller("trace")
        class TraceController:
            @Endpoint("ping")
            @Throttle(limit=1, window=30)
            async def ping(self, ctx: RequestContext) -> str:
                return ctx.request_id

        @Module(controllers=[TraceController])
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            dispatcher = stack.get(Dispatcher)
            hdrs_ok: dict[str, str] = {}
            res1 = await dispatcher.dispatch(
                ApiRequest(id="req-1", action="trace.ping", data={}),
                headers={"X-Request-Id": "gw-trace-99"},
                response_headers=hdrs_ok,
            )
            expect(res1).ok("gw-trace-99")
            expect(hdrs_ok["X-Request-Id"]).equal("gw-trace-99")
            expect(hdrs_ok["X-RateLimit-Limit"]).equal("1")
            expect(hdrs_ok["X-RateLimit-Remaining"]).equal("0")

            hdrs_429: dict[str, str] = {}
            res2 = await dispatcher.dispatch(
                ApiRequest(id="req-2", action="trace.ping", data={}),
                headers={"X-Request-Id": "gw-trace-100"},
                response_headers=hdrs_429,
            )
            expect(res2).error("Too many requests", status=429, code="TOO_MANY_REQUESTS")
            expect(hdrs_429["X-Request-Id"]).equal("gw-trace-100")
            expect(hdrs_429["X-RateLimit-Remaining"]).equal("0")
            self.assertGreaterEqual(int(hdrs_429["Retry-After"]), 1)


if __name__ == "__main__":
    unittest.main()

import unittest

from pydantic import ValidationError

from eventstack import (
    EventStackConfig,
    ForbiddenException,
    Guard,
    Middleware,
    Module,
    RequestContext,
    Scope,
    UseGuards,
    UseMiddleware,
    provide,
)
from eventstack.api import Controller, Endpoint
from eventstack.testing import TestStack, expect


class MiddlewareTests(unittest.IsolatedAsyncioTestCase):
    async def test_onion_order_across_global_controller_endpoint_and_guards(self) -> None:
        events: list[str] = []

        class GlobalMw(Middleware):
            async def handle(self, ctx: RequestContext, next):
                events.append("global:before")
                result = await next()
                events.append("global:after")
                return result

        class ControllerMw(Middleware):
            async def handle(self, ctx: RequestContext, next):
                events.append("controller:before")
                result = await next()
                events.append("controller:after")
                return result

        class EndpointMw(Middleware):
            async def handle(self, ctx: RequestContext, next):
                events.append("endpoint:before")
                result = await next()
                events.append("endpoint:after")
                return {"wrapped": result}

        class TraceGuard(Guard):
            def can_activate(self, ctx: RequestContext) -> bool:
                events.append("guard")
                return True

        @Controller("demo")
        @UseMiddleware(ControllerMw)
        @UseGuards(TraceGuard)
        class DemoController:
            @Endpoint("run")
            @UseMiddleware(EndpointMw)
            async def run(self, name: str) -> str:
                events.append("handler")
                return f"hello {name}"

        @Module(controllers=[DemoController])
        class AppModule:
            pass

        config = EventStackConfig(middleware=[GlobalMw])
        async with TestStack(AppModule, config=config) as stack:
            res = await stack.call("demo.run", name="Elias")
            expect(res).ok({"wrapped": "hello Elias"})
            expect(events).equal(
                [
                    "global:before",
                    "controller:before",
                    "endpoint:before",
                    "guard",
                    "handler",
                    "endpoint:after",
                    "controller:after",
                    "global:after",
                ]
            )

    async def test_middleware_can_short_circuit_cache_and_enrich_context_for_guards(self) -> None:
        calls = 0

        class CacheStore:
            def __init__(self) -> None:
                self.items: dict[str, object] = {}

        class CacheMiddleware(Middleware):
            def __init__(self, cache: CacheStore) -> None:
                self.cache = cache

            async def handle(self, ctx: RequestContext, next):
                key = f"{ctx.action}:{ctx.data.get('id')}"
                if key in self.cache.items:
                    return self.cache.items[key]
                result = await next()
                self.cache.items[key] = result
                return result

        class TenantMiddleware(Middleware):
            async def handle(self, ctx: RequestContext, next):
                ctx.state["tenant"] = ctx.headers.get("x-tenant")
                return await next()

        class TenantGuard(Guard):
            def can_activate(self, ctx: RequestContext) -> bool:
                if ctx.state.get("tenant") != "acme":
                    raise ForbiddenException("Wrong tenant")
                return True

        @Controller("products")
        @UseMiddleware(TenantMiddleware)
        @UseGuards(TenantGuard)
        class ProductsController:
            @Endpoint("get")
            @UseMiddleware(CacheMiddleware)
            async def get(self, id: int, ctx: RequestContext) -> dict[str, object]:
                nonlocal calls
                calls += 1
                return {"id": id, "tenant": ctx.state["tenant"], "calls": calls}

        @Module(providers=[CacheStore], controllers=[ProductsController])
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            # Guard sees tenant set by TenantMiddleware
            denied = await stack.call("products.get", id=1, headers={"x-tenant": "other"})
            expect(denied).error("Wrong tenant", status=403, code="FORBIDDEN")

            # First call executes handler and populates cache
            r1 = await stack.call("products.get", id=1, headers={"x-tenant": "acme"})
            expect(r1).ok({"id": 1, "tenant": "acme", "calls": 1})

            # Second call short-circuits in CacheMiddleware (handler not called again)
            r2 = await stack.call("products.get", id=1, headers={"x-tenant": "acme"})
            expect(r2).ok({"id": 1, "tenant": "acme", "calls": 1})
            expect(calls).equal(1)

    async def test_middleware_finally_runs_on_exception_and_shares_request_scope(self) -> None:
        recorded: list[tuple[str, bool]] = []

        class RequestBag:
            def __init__(self) -> None:
                self.items: list[str] = []

        class MetricsMiddleware(Middleware):
            def __init__(self, bag: RequestBag) -> None:
                self.bag = bag

            async def handle(self, ctx: RequestContext, next):
                self.bag.items.append("mw")
                failed = False
                try:
                    return await next()
                except Exception:
                    failed = True
                    raise
                finally:
                    recorded.append((ctx.action, failed))

        @Controller("ops")
        @UseMiddleware(MetricsMiddleware)
        class OpsController:
            def __init__(self, bag: RequestBag) -> None:
                self.bag = bag

            @Endpoint("ok")
            async def ok_ep(self) -> list[str]:
                self.bag.items.append("handler")
                return list(self.bag.items)

            @Endpoint("fail")
            async def fail_ep(self) -> None:
                raise ForbiddenException("Nope")

        @Module(
            providers=[
                provide(RequestBag, use_class=RequestBag, scope=Scope.REQUEST),
                MetricsMiddleware,
            ],
            controllers=[OpsController],
        )
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            r1 = await stack.call("ops.ok")
            expect(r1).ok(["mw", "handler"])

            r2 = await stack.call("ops.fail")
            expect(r2).error("Nope", status=403, code="FORBIDDEN")

            expect(recorded).equal([("ops.ok", False), ("ops.fail", True)])

    def test_invalid_middleware_rejected_early(self) -> None:
        with self.assertRaises(ValueError):
            UseMiddleware()
        with self.assertRaises(TypeError):
            UseMiddleware("not-middleware")  # type: ignore[arg-type]
        with self.assertRaises(ValidationError):
            EventStackConfig(middleware=["not-middleware"])


if __name__ == "__main__":
    unittest.main()

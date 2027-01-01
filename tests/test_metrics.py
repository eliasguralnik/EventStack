import unittest

from eventstack import (
    BadRequestException,
    HTTP,
    Metrics,
    Module,
    Subscribe,
)
from eventstack.api import Controller, Endpoint
from eventstack.testing import TestStack, expect


class MetricsTests(unittest.IsolatedAsyncioTestCase):
    async def test_automatic_rpc_subscription_and_custom_metrics(self) -> None:
        class OrdersService:
            def __init__(self, metrics: Metrics) -> None:
                self.metrics = metrics

            def record_sale(self, tier: str) -> None:
                self.metrics.inc("orders_created_total", tier=tier)
                self.metrics.set("active_carts", 7)

        @Controller("orders")
        class OrdersController:
            def __init__(self, service: OrdersService) -> None:
                self.service = service

            @Endpoint("create")
            async def create(self, tier: str) -> dict[str, str]:
                if tier == "bad":
                    raise BadRequestException("Bad tier")
                self.service.record_sale(tier)
                return {"tier": tier}

            @Subscribe("orders/synced")
            async def on_sync(self, count: int) -> int:
                return count

        @Module(providers=[OrdersService], controllers=[OrdersController])
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            expect(await stack.call("orders.create", tier="pro")).ok({"tier": "pro"})
            expect(await stack.call("orders.create", tier="bad")).error("Bad tier", status=400)
            await stack.emit("orders/synced", count=3)

            text = stack.metrics()
            expect(text).contains('eventstack_rpc_requests_total{action="orders.create",status="200"} 1')
            expect(text).contains('eventstack_rpc_requests_total{action="orders.create",status="400"} 1')
            expect(text).contains('eventstack_rpc_duration_seconds_count{action="orders.create"} 2')
            expect(text).contains("eventstack_rpc_in_flight 0")
            expect(text).contains('eventstack_subscriptions_total{status="ok",topic="orders/synced"} 1')
            expect(text).contains("eventstack_sse_connections 0")
            expect(text).contains("eventstack_ws_connections 0")
            expect(text).contains('orders_created_total{tier="pro"} 1')
            expect(text).contains("active_carts 7")

    def test_metrics_validation_and_http_opt_in(self) -> None:
        expect(HTTP().metrics).is_false()
        expect(HTTP(metrics=True).metrics).is_true()

        m = Metrics()
        with self.assertRaises(ValueError):
            m.inc("123-invalid")
        with self.assertRaises(ValueError):
            m.inc("valid_name", -1)
        with self.assertRaises(ValueError):
            m.inc("valid_name", **{"bad-label": "x"})


if __name__ == "__main__":
    unittest.main()

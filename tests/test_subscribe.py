import unittest

from pydantic import ValidationError

from eventstack import (
    Dto,
    EventStackConfig,
    MQTT,
    Module,
    ServiceUnavailableException,
    Subscribe,
    UnprocessableEntityException,
)
from eventstack.api import Controller
from eventstack.dto import Email, Field, PositiveInt
from eventstack.testing import TestStack, expect


class CreateOrderDto(Dto):
    email: Email = Field(error="Invalid customer email")
    quantity: PositiveInt = Field(
        error=UnprocessableEntityException("Quantity must be positive")
    )


class SubscribeDtoRetriesDlqTests(unittest.IsolatedAsyncioTestCase):
    async def test_subscribe_validates_dto_and_routes_validation_error_to_dlq(self) -> None:
        received: list[CreateOrderDto] = []

        @Controller("orders")
        class OrdersController:
            @Subscribe("orders/created")
            async def on_order(self, data: CreateOrderDto) -> dict[str, object]:
                received.append(data)
                return {"email": data.email, "quantity": data.quantity}

        @Module(controllers=[OrdersController])
        class AppModule:
            pass

        config = EventStackConfig(
            transports={"broker": MQTT(retries=3, retry_delay=0.0, dlq="{topic}/failed")}
        )
        async with TestStack(AppModule, config=config) as stack:
            # Valid flat JSON coerced into CreateOrderDto
            ok_res = await stack.emit(
                "orders/created",
                email="  Elias@Example.com ",
                quantity="4",
            )
            expect(ok_res).equal([{"email": "elias@example.com", "quantity": 4}])
            expect(len(received)).equal(1)
            expect(stack.published).equal([])

            # Invalid DTO -> 422 custom Field error, NO retries (attempts=1), sent to DLQ
            bad_res = await stack.emit(
                "orders/created",
                email="elias@example.com",
                quantity=0,
            )
            expect(bad_res[0]["status"]).equal(422)
            expect(bad_res[0]["code"]).equal("UNPROCESSABLE_ENTITY")
            expect(stack).published(
                "orders/created/failed",
                {
                    "topic": "orders/created",
                    "payload": {"email": "elias@example.com", "quantity": 0},
                    "error": "Quantity must be positive",
                    "code": "UNPROCESSABLE_ENTITY",
                    "attempts": 1,
                    "details": [
                        {"field": "quantity", "message": "Quantity must be positive"}
                    ],
                },
            )

    async def test_broker_level_retries_succeed_on_transient_failure(self) -> None:
        attempts = 0

        @Controller("jobs")
        class JobsController:
            @Subscribe("jobs/run")
            async def on_job(self, job_id: int) -> str:
                nonlocal attempts
                attempts += 1
                if attempts < 3:
                    raise ServiceUnavailableException("DB briefly down")
                return f"ok:{job_id}"

        @Module(controllers=[JobsController])
        class AppModule:
            pass

        config = EventStackConfig(
            transports={"broker": MQTT(retries=3, retry_delay=0.0, dlq="jobs/dlq")}
        )
        async with TestStack(AppModule, config=config) as stack:
            res = await stack.emit("jobs/run", job_id="7")
            expect(res).equal(["ok:7"])
            expect(attempts).equal(3)
            expect(stack.published).equal([])

    async def test_exhausted_retries_send_to_dlq_and_per_subscribe_overrides_broker(self) -> None:
        calls_default = 0
        calls_override = 0

        @Controller("tasks")
        class TasksController:
            @Subscribe("tasks/default")
            async def on_default(self, x: int) -> None:
                nonlocal calls_default
                calls_default += 1
                raise RuntimeError("boom")

            @Subscribe("tasks/custom", retries=1, retry_delay=0.0, dlq="custom/dead")
            async def on_custom(self, x: int) -> None:
                nonlocal calls_override
                calls_override += 1
                raise RuntimeError("custom-boom")

            @Subscribe("tasks/no_dlq", retries=0, dlq="")
            async def on_no_dlq(self, x: int) -> None:
                raise RuntimeError("unhandled")

        @Module(controllers=[TasksController])
        class AppModule:
            pass

        config = EventStackConfig(
            transports={"broker": MQTT(retries=2, retry_delay=0.0, dlq="{topic}.dlq")}
        )
        async with TestStack(AppModule, config=config) as stack:
            # Uses broker default: retries=2 (3 attempts), dlq="tasks/default.dlq"
            res1 = await stack.emit("tasks/default", x=1)
            expect(calls_default).equal(3)
            expect(res1[0]["status"]).equal(500)
            expect(stack).published(
                "tasks/default.dlq",
                {
                    "topic": "tasks/default",
                    "payload": {"x": 1},
                    "error": "boom",
                    "code": "INTERNAL_SERVER_ERROR",
                    "attempts": 3,
                },
            )

            # Uses per-subscribe override: retries=1 (2 attempts), dlq="custom/dead"
            await stack.emit("tasks/custom", x=2)
            expect(calls_override).equal(2)
            expect(stack).published(
                "custom/dead",
                {
                    "topic": "tasks/custom",
                    "payload": {"x": 2},
                    "error": "custom-boom",
                    "code": "INTERNAL_SERVER_ERROR",
                    "attempts": 2,
                },
            )

            # dlq="" disables broker DLQ -> unexpected error propagates
            with self.assertRaises(RuntimeError):
                await stack.emit("tasks/no_dlq", x=3)

    def test_invalid_subscribe_and_broker_retry_options(self) -> None:
        with self.assertRaises(ValueError):
            Subscribe("a", retries=-1)
        with self.assertRaises(ValueError):
            Subscribe("a", retry_delay=-0.1)
        with self.assertRaises(ValueError):
            Subscribe("a", dlq="a")
        with self.assertRaises(ValidationError):
            MQTT(retries=-1)
        with self.assertRaises(ValidationError):
            MQTT(retry_delay=-1.0)


if __name__ == "__main__":
    unittest.main()

import asyncio
import unittest

from eventstack import Container, Module, Publish, Scope, Subscribe, provide
from eventstack.api import Controller, Endpoint
from eventstack.testing import TestStack, expect


class ScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_transient_creates_fresh_instance_each_time(self) -> None:
        created = 0

        class TokenGenerator:
            def __init__(self) -> None:
                nonlocal created
                created += 1
                self.id = created

        container = Container()
        container.register_class(TokenGenerator, TokenGenerator, scope=Scope.TRANSIENT)

        first = container.resolve(TokenGenerator)
        second = container.resolve(TokenGenerator)

        expect(first.id).equal(1)
        expect(second.id).equal(2)
        expect(first is second).is_false()

    async def test_request_scope_shares_within_scope_and_closes_on_exit(self) -> None:
        closed: list[str] = []

        class DbSession:
            counter = 0

            def __init__(self) -> None:
                type(self).counter += 1
                self.id = type(self).counter

            async def aclose(self) -> None:
                closed.append(f"db:{self.id}")

        class AuditLog:
            def __init__(self, db: DbSession) -> None:
                self.db = db

            def close(self) -> None:
                closed.append(f"audit:{self.db.id}")

        container = Container()
        container.register_class(DbSession, DbSession, scope=Scope.REQUEST)
        container.register_provider(AuditLog)

        with expect.raises(RuntimeError, "outside of a request scope"):
            container.resolve(DbSession)

        async with container.scope():
            db1 = container.resolve(DbSession)
            audit1 = container.resolve(AuditLog)
            expect(audit1.db is db1).is_true()
            expect(db1.id).equal(1)

        # Closed in reverse creation order
        expect(closed).equal(["audit:1", "db:1"])

        async with container.scope():
            db2 = container.resolve(DbSession)
            expect(db2.id).equal(2)

        expect(closed).equal(["audit:1", "db:1", "db:2"])

    async def test_parallel_requests_are_isolated_and_propagate_to_controller(self) -> None:
        closed_sessions: list[int] = []

        class DbSession:
            counter = 0

            def __init__(self) -> None:
                type(self).counter += 1
                self.id = type(self).counter
                self.owner: str | None = None

            async def aclose(self) -> None:
                closed_sessions.append(self.id)

        class OrdersService:
            def __init__(self, db: DbSession) -> None:
                self.db = db

            async def create(self, user: str) -> dict[str, object]:
                self.db.owner = user
                await asyncio.sleep(0.02)
                return {"user": user, "session_owner": self.db.owner, "session_id": self.db.id}

        @Controller("orders")
        class OrdersController:
            def __init__(self, service: OrdersService, db: DbSession) -> None:
                self.service = service
                self.db = db

            @Endpoint("create")
            async def create(self, user: str) -> dict[str, object]:
                result = await self.service.create(user)
                result["same_session"] = self.service.db is self.db
                return result

        @Module(
            providers=[
                provide(DbSession, use_class=DbSession, scope=Scope.REQUEST),
                OrdersService,
            ],
            controllers=[OrdersController],
        )
        class OrdersModule:
            pass

        stack = TestStack(OrdersModule)

        res_a, res_b = await asyncio.gather(
            stack.call(OrdersController.create, user="Elias"),
            stack.call(OrdersController.create, user="Ada"),
        )

        expect(res_a).ok()
        expect(res_b).ok()
        expect(res_a.data).matches({"user": "Elias", "session_owner": "Elias", "same_session": True})
        expect(res_b.data).matches({"user": "Ada", "session_owner": "Ada", "same_session": True})
        expect(res_a.data["session_id"]).not_equal(res_b.data["session_id"])
        expect(closed_sessions).length(2)

    def test_use_value_rejects_non_singleton_scope(self) -> None:
        class Config:
            pass

        with expect.raises(ValueError, "Scope.SINGLETON"):
            provide(Config, use_value=Config(), scope=Scope.REQUEST)

    async def test_scope_cleanup_closes_all_resources_even_on_error(self) -> None:
        closed: list[str] = []

        class DbSession:
            async def aclose(self) -> None:
                closed.append("db")

        class BrokenAudit:
            def __init__(self, db: DbSession) -> None:
                self.db = db

            async def aclose(self) -> None:
                closed.append("audit")
                raise RuntimeError("audit close failed")

        container = Container()
        container.register_class(DbSession, DbSession, scope=Scope.REQUEST)
        container.register_provider(BrokenAudit)

        with expect.raises(RuntimeError, "audit close failed"):
            async with container.scope():
                container.resolve(BrokenAudit)

        expect(closed).equal(["audit", "db"])

    async def test_subscribe_works_on_request_scoped_controller(self) -> None:
        closed: list[int] = []

        class DbSession:
            counter = 0

            def __init__(self) -> None:
                type(self).counter += 1
                self.id = type(self).counter

            async def aclose(self) -> None:
                closed.append(self.id)

        @Controller("devices")
        class DevicesController:
            def __init__(self, db: DbSession) -> None:
                self.db = db

            @Subscribe("devices/temp")
            @Publish("devices/processed")
            async def on_temp(self, value: float) -> dict[str, object]:
                return {"value": value, "session_id": self.db.id}

        @Module(
            providers=[provide(DbSession, use_class=DbSession, scope=Scope.REQUEST)],
            controllers=[DevicesController],
        )
        class DevicesModule:
            pass

        stack = TestStack(DevicesModule)
        res1 = await stack.emit("devices/temp", value=21.5)
        res2 = await stack.emit("devices/temp", value=22.5)

        expect(res1).equal([{"value": 21.5, "session_id": 1}])
        expect(res2).equal([{"value": 22.5, "session_id": 2}])
        expect(stack).published("devices/processed", {"value": 21.5, "session_id": 1})
        expect(stack).published("devices/processed", {"value": 22.5, "session_id": 2})
        expect(closed).equal([1, 2])

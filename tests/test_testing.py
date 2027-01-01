import io
import tempfile
import unittest
from pathlib import Path

from pydantic import ValidationError

from eventstack import EventStack, EventStackConfig, Events, HTTP, MQTT, Module, Publish, Subscribe
from eventstack.api import Controller, Endpoint
from eventstack.lifecycle import OnShutdown, OnStartup
from eventstack.testing import PublishedMessage, TestStack, describe, expect, run_tests, should


class EmailService:
    created = 0
    started = 0

    def __init__(self) -> None:
        type(self).created += 1

    @OnStartup()
    async def connect(self) -> None:
        type(self).started += 1

    def format_address(self, name: str) -> str:
        return f"{name}@example.com"

    async def send(self, to: str, text: str) -> str:
        return f"real:{to}:{text}"


class LifecycleTracker:
    def __init__(self) -> None:
        self.started = False
        self.stopped = False

    @OnStartup()
    async def on_start(self) -> None:
        self.started = True

    @OnShutdown()
    async def on_stop(self) -> None:
        self.stopped = True


class UsersService:
    def __init__(self, email: EmailService) -> None:
        self.email = email

    async def welcome(self, name: str) -> str:
        address = self.email.format_address(name)
        return await self.email.send(address, "Welcome")


@Controller("users")
class UsersController:
    def __init__(self, service: UsersService) -> None:
        self.service = service

    @Endpoint("welcome")
    async def welcome(self, name: str) -> str:
        return await self.service.welcome(name)

    @Endpoint("create")
    async def create(self, name: str, age: int, role: str = "member") -> dict[str, object]:
        greeting = await self.service.welcome(name)
        return {"name": name, "age": age, "role": role, "greeting": greeting}


@Module(
    providers=[EmailService, LifecycleTracker, UsersService],
    controllers=[UsersController],
)
class AppModule:
    pass


class TestStackTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        EmailService.created = 0
        EmailService.started = 0

    async def test_minimal_creation_and_get(self) -> None:
        stack = TestStack(AppModule)
        users = stack.get(UsersService)

        result = await users.welcome("Elias")
        self.assertEqual(result, "real:Elias@example.com:Welcome")

    async def test_eventstack_test_shortcut(self) -> None:
        stack = EventStack.test(AppModule)
        self.assertIsInstance(stack, TestStack)
        self.assertIsInstance(stack.get(UsersService), UsersService)

    async def test_use_instance_and_class_overrides(self) -> None:
        class FakeEmail:
            def __init__(self, events: Events) -> None:
                self.events = events

            def format_address(self, name: str) -> str:
                return f"{name}@test.local"

            async def send(self, to: str, text: str) -> str:
                return f"fake:{isinstance(self.events, Events)}:{to}"

        stack = TestStack(AppModule).use(EmailService, FakeEmail)
        result = await stack.get(UsersService).welcome("Ada")

        self.assertEqual(result, "fake:True:Ada@test.local")
        self.assertEqual(EmailService.created, 0)

    async def test_mock_autospec_handles_sync_and_async_methods(self) -> None:
        stack = TestStack(AppModule).mock(
            EmailService,
            format_address="elias@mock.local",
            send="mock-sent",
        )

        async with stack:
            result = await stack.get(UsersService).welcome("Elias")

        self.assertEqual(result, "mock-sent")
        email_mock = stack.get(EmailService)
        email_mock.format_address.assert_called_once_with("Elias")
        email_mock.send.assert_awaited_once_with("elias@mock.local", "Welcome")
        self.assertEqual(EmailService.created, 0)
        self.assertEqual(EmailService.started, 0)

    async def test_async_context_runs_lifecycle_without_starting_transports(self) -> None:
        # Even with an HTTP transport configured, TestStack only runs lifecycle hooks.
        config = EventStackConfig(transports={"http": HTTP(port=1)})
        stack = TestStack(AppModule, config=config).mock(EmailService)

        async with stack:
            tracker = stack.get(LifecycleTracker)
            self.assertTrue(tracker.started)
            self.assertFalse(tracker.stopped)

        self.assertTrue(tracker.stopped)

    def test_cannot_modify_overrides_after_build(self) -> None:
        stack = TestStack(AppModule)
        stack.get(UsersService)

        with self.assertRaises(RuntimeError):
            stack.use(EmailService, object())

        with self.assertRaises(RuntimeError):
            stack.mock(EmailService)

    def test_unknown_override_still_fails(self) -> None:
        class Unknown:
            pass

        stack = TestStack(AppModule).mock(Unknown)
        with self.assertRaisesRegex(ValueError, "Cannot override unregistered provider: Unknown"):
            stack.get(UsersService)

    async def test_call_by_endpoint_method_with_kwargs_and_positional(self) -> None:
        stack = TestStack(AppModule).mock(
            EmailService,
            format_address="elias@test.local",
            send="sent",
        )

        res = await stack.call(UsersController.create, name="Elias", age=25)
        self.assertTrue(res.success)
        self.assertEqual(
            res.data,
            {"name": "Elias", "age": 25, "role": "member", "greeting": "sent"},
        )

        res_pos = await stack.call(UsersController.create, "Ada", 30, "admin")
        self.assertTrue(res_pos.success)
        self.assertEqual(res_pos.data["role"], "admin")

    async def test_call_by_string_and_dict_payload(self) -> None:
        stack = TestStack(AppModule).mock(
            EmailService,
            format_address="elias@test.local",
            send="ok",
        )

        res1 = await stack.call("users.welcome", name="Elias")
        self.assertTrue(res1.success)
        self.assertEqual(res1.data, "ok")

        res2 = await stack.call("users.create", {"name": "Elias", "age": 25})
        self.assertTrue(res2.success)
        self.assertEqual(res2.data["age"], 25)

    async def test_call_unknown_string_returns_not_found(self) -> None:
        stack = TestStack(AppModule)
        res = await stack.call("users.does_not_exist")
        self.assertFalse(res.success)
        self.assertEqual(res.error, "Endpoint not found")

    async def test_call_rejects_non_endpoint_method(self) -> None:
        stack = TestStack(AppModule)
        with self.assertRaisesRegex(ValueError, "missing @Endpoint"):
            await stack.call(UsersService.welcome, name="Elias")

    async def test_emit_triggers_subscribe_publish_and_reply(self) -> None:
        @Controller("devices")
        class DevicesController:
            @Subscribe("devices/temp", reply="devices/status")
            @Publish("alerts/high_temp")
            async def on_temp(self, value: float) -> dict[str, object] | None:
                if value > 30:
                    return {"temp": value, "alert": True}
                return None

        @Module(controllers=[DevicesController])
        class DevicesModule:
            pass

        stack = TestStack(DevicesModule)
        results = await stack.emit("devices/temp", {"value": 35.5})

        self.assertEqual(results, [{"temp": 35.5, "alert": True}])
        self.assertEqual(
            stack.published,
            [
                PublishedMessage(
                    topic="alerts/high_temp",
                    payload={"temp": 35.5, "alert": True},
                    broker="default",
                ),
                PublishedMessage(
                    topic="devices/status",
                    payload={"data": {"temp": 35.5, "alert": True}},
                    broker="default",
                ),
            ],
        )

        stack.clear_published()
        self.assertEqual(stack.published, [])

    async def test_emit_supports_kwargs_and_named_brokers(self) -> None:
        @Controller("sensors")
        class SensorsController:
            @Subscribe("sensors/ping", broker="emqx")
            async def on_emqx(self, device: str) -> str:
                return f"emqx:{device}"

            @Subscribe("sensors/ping", broker="local")
            async def on_local(self, device: str) -> str:
                return f"local:{device}"

        @Module(controllers=[SensorsController])
        class SensorsModule:
            pass

        config = EventStackConfig(transports={"emqx": MQTT(), "local": MQTT()})
        stack = TestStack(SensorsModule, config=config)

        res_emqx = await stack.emit("sensors/ping", device="esp-1", broker="emqx")
        self.assertEqual(res_emqx, ["emqx:esp-1"])

        res_all = await stack.emit("sensors/ping", device="esp-2")
        self.assertEqual(res_all, ["emqx:esp-2", "local:esp-2"])

    async def test_emit_validates_payload_and_unknown_topic(self) -> None:
        @Controller("devices")
        class DevicesController:
            @Subscribe("devices/temp")
            async def on_temp(self, value: float) -> float:
                return value

        @Module(controllers=[DevicesController])
        class DevicesModule:
            pass

        stack = TestStack(DevicesModule)
        res = await stack.emit("devices/temp", value="not-a-float")
        self.assertEqual(res[0]["status"], 400)
        self.assertEqual(res[0]["code"], "BAD_REQUEST")

        with self.assertRaisesRegex(ValueError, "No subscriber registered for topic: unknown/topic"):
            await stack.emit("unknown/topic", {"a": 1})


class SpecRunnerTests(unittest.TestCase):
    def test_describe_should_setup_teardown_and_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tests_dir = Path(tmp) / "tests"
            tests_dir.mkdir()
            (tests_dir / "test_users_spec.py").write_text(
                """
from eventstack.testing import describe, should

events = []

@describe("Users")
class UsersSpec:
    async def setup(self):
        self.items = []
        events.append("setup")

    async def teardown(self):
        events.append("teardown")

    @should("start with empty list")
    async def first(self):
        self.items.append("a")
        assert self.items == ["a"]

    @should("isolate state between tests")
    def second(self):
        assert self.items == []

@should("run standalone function")
async def standalone():
    assert True
""",
                encoding="utf-8",
            )
            buf = io.StringIO()
            code = run_tests(tests_dir, stream=buf)
            output = buf.getvalue()

        self.assertEqual(code, 0, output)
        self.assertIn("Users", output)
        self.assertIn("should start with empty list", output)
        self.assertIn("should isolate state between tests", output)
        self.assertIn("should run standalone function", output)
        self.assertIn("3 passed", output)

    def test_failing_spec_runs_teardown_and_returns_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tests_dir = Path(tmp) / "tests"
            tests_dir.mkdir()
            marker = Path(tmp) / "torn_down.txt"
            (tests_dir / "test_fail_spec.py").write_text(
                f"""
from pathlib import Path
from eventstack.testing import describe, should

@describe("Broken")
class BrokenSpec:
    def teardown(self):
        Path({str(marker)!r}).write_text("yes", encoding="utf-8")

    @should("report failure clearly")
    async def boom(self):
        assert 1 == 2
""",
                encoding="utf-8",
            )
            buf = io.StringIO()
            code = run_tests(tests_dir, stream=buf)
            output = buf.getvalue()
            self.assertTrue(marker.exists())

        self.assertEqual(code, 1)
        self.assertIn("FAILED: Broken > should report failure clearly", output)
        self.assertIn("0 passed, 1 failed", output)

    def test_describe_and_should_validate_inputs(self) -> None:
        with self.assertRaises(ValueError):
            describe("   ")
        with self.assertRaises(ValueError):
            should("")


class ExpectTests(unittest.IsolatedAsyncioTestCase):
    async def test_expect_response_ok_and_error(self) -> None:
        stack = TestStack(AppModule).mock(
            EmailService,
            format_address="elias@test.local",
            send="ok",
        )
        ok_res = await stack.call(UsersController.welcome, name="Elias")
        expect(ok_res).ok()
        expect(ok_res).ok("ok")

        with self.assertRaisesRegex(AssertionError, "Expected response data"):
            expect(ok_res).ok("wrong")
        with self.assertRaisesRegex(AssertionError, "Expected response to fail"):
            expect(ok_res).error()

        err_res = await stack.call("users.missing")
        expect(err_res).error()
        expect(err_res).error("Endpoint not found")

        with self.assertRaisesRegex(AssertionError, "Endpoint not found"):
            expect(err_res).ok()
        with self.assertRaisesRegex(AssertionError, "Expected response error"):
            expect(err_res).error("Other error")

    async def test_expect_stack_published_and_not_published(self) -> None:
        @Controller("alerts")
        class AlertsController:
            @Subscribe("sensors/temp", broker="emqx")
            @Publish("alerts/high", broker="emqx")
            async def on_temp(self, value: float) -> dict[str, float]:
                return {"temp": value}

        @Module(controllers=[AlertsController])
        class AlertsModule:
            pass

        stack = TestStack(AlertsModule, config=EventStackConfig(transports={"emqx": MQTT()}))
        await stack.emit("sensors/temp", value=42.0)

        expect(stack).published("alerts/high")
        expect(stack).published("alerts/high", {"temp": 42.0})
        expect(stack).published("alerts/high", broker="emqx")
        expect(stack).not_published("alerts/low")

        with self.assertRaisesRegex(AssertionError, "Expected published message"):
            expect(stack).published("alerts/low")
        with self.assertRaisesRegex(AssertionError, "not to be published"):
            expect(stack).not_published("alerts/high")

    async def test_expect_mock_sync_and_async(self) -> None:
        stack = TestStack(AppModule).mock(
            EmailService,
            format_address="elias@test.local",
            send="ok",
        )
        email = stack.get(EmailService)
        expect(email.send).not_called()

        await stack.call(UsersController.welcome, name="Elias")

        expect(email.format_address).called()
        expect(email.format_address).called(1)
        expect(email.format_address).called_with("Elias")

        expect(email.send).called()
        expect(email.send).called(1)
        expect(email.send).called_with("elias@test.local", "Welcome")

        with self.assertRaises(AssertionError):
            expect(email.send).called(2)
        with self.assertRaises(AssertionError):
            expect(email.send).called_with("other@test.local", "Welcome")
        with self.assertRaises(AssertionError):
            expect(email.send).not_called()

    def test_expect_values(self) -> None:
        expect(42).equal(42).not_equal(0)
        expect(["Elias", "Ada"]).contains("Elias").not_contains("Bob").length(2)
        expect(True).is_true()
        expect(False).is_false()
        expect(None).is_none()
        expect("ok").not_none()

        with self.assertRaises(AssertionError):
            expect(1).equal(2)
        with self.assertRaises(AssertionError):
            expect([1, 2]).length(3)
        with self.assertRaises(AssertionError):
            expect(1).is_true()
        with self.assertRaises(AssertionError):
            expect(None).not_none()

    def test_expect_extended_value_helpers(self) -> None:
        expect({"id": "abc", "name": "Elias", "age": 25}).matches({"name": "Elias", "age": 25})
        expect(10).gt(5).gte(10).lt(20).lte(10)
        expect([]).empty()
        expect("").empty()
        expect([1]).not_empty()
        expect({"a": 1}).not_empty()
        expect("hello").instance_of(str)

        with self.assertRaisesRegex(AssertionError, "Expected key 'role'"):
            expect({"name": "Elias"}).matches({"role": "admin"})
        with self.assertRaises(AssertionError):
            expect(5).gt(5)
        with self.assertRaises(AssertionError):
            expect(5).lt(5)
        with self.assertRaises(AssertionError):
            expect([1]).empty()
        with self.assertRaises(AssertionError):
            expect([]).not_empty()
        with self.assertRaises(AssertionError):
            expect(123).instance_of(str)

    async def test_expect_raises_sync_and_async(self) -> None:
        async def fail_async() -> None:
            raise ValueError("invalid email address")

        with expect.raises(ValueError, "invalid email") as exc:
            await fail_async()
        expect(exc.value).instance_of(ValueError)
        expect(str(exc.value)).contains("invalid email")

        with self.assertRaisesRegex(AssertionError, "no exception occurred"):
            with expect.raises(ValueError):
                pass

        with self.assertRaisesRegex(AssertionError, "to contain 'other'"):
            with expect.raises(ValueError, "other"):
                await fail_async()

        with self.assertRaises(RuntimeError):
            with expect.raises(ValueError):
                raise RuntimeError("different error")





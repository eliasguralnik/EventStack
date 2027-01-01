import asyncio
import json
import logging
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from pydantic import SecretStr, ValidationError

from eventstack import EventStack, EventStackConfig, Logger as TopLevelLogger, Logging, Module, Subscribe
from eventstack.api import Controller, Endpoint
from eventstack.env import stage
from eventstack.logger import JsonFormatter, Log, Logger, PrettyFormatter, SUCCESS_LEVEL
from eventstack.testing import TestStack, expect


class _ListHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


class LoggerCoreTests(unittest.TestCase):
    def setUp(self) -> None:
        stage.reset()
        stage.set(stage.DEV)
        self.root = logging.getLogger("eventstack.app")
        self._old_handlers = list(self.root.handlers)
        self._old_level = self.root.level
        self.capture = _ListHandler()
        self.root.handlers = [self.capture]
        self.root.setLevel(logging.DEBUG)

    def tearDown(self) -> None:
        Logger.clear_request()
        Logger.reset_config()
        Logger.reset_levels()
        self.root.handlers = self._old_handlers
        self.root.setLevel(self._old_level)
        stage.reset()

    def test_imports_and_name_resolution(self) -> None:
        expect(TopLevelLogger is Logger).is_true()

        auto = Logger()
        expect(auto.name).equal(__name__)

        named = Logger("PaymentService")
        expect(named.name).equal("PaymentService")

    def test_all_log_levels_and_structured_fields(self) -> None:
        log = Logger("UsersService")
        log.debug("debug msg", step=1)
        log.info("info msg", user="Elias")
        log.success("success msg")
        log.warning("warn msg")
        log.error("error msg")
        log.critical("critical msg")
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            log.exception("failed")

        levels = [r.levelno for r in self.capture.records]
        expect(levels).equal([
            logging.DEBUG,
            logging.INFO,
            SUCCESS_LEVEL,
            logging.WARNING,
            logging.ERROR,
            logging.CRITICAL,
            logging.ERROR,
        ])
        expect(self.capture.records[0].eventstack_context).equal("UsersService")
        expect(self.capture.records[1].eventstack_fields).equal({"user": "Elias"})
        expect(self.capture.records[-1].exc_info).not_none()

    def test_stage_filtering_on_log_calls(self) -> None:
        log = Logger("DebugService")
        stage.set(stage.PROD)
        stage.unset(stage.DEV)

        log.info("only in dev", stage=stage.DEV)
        expect(self.capture.records).empty()

        log.info("in prod or staging", stage=[stage.PROD, stage.STAGING])
        expect(self.capture.records).length(1)

        with expect.raises(ValueError, "Unknown stage 'dve'"):
            log.info("typo", stage="dve")

    def test_logger_default_stage_filter(self) -> None:
        dev_log = Logger("MqttDebug", stage=stage.DEV)
        stage.set(stage.PROD)
        stage.unset(stage.DEV)

        dev_log.info("hidden in prod")
        expect(self.capture.records).empty()

        # Per-call stage overrides logger default
        dev_log.error("visible in prod", stage=stage.PROD)
        expect(self.capture.records).length(1)

        stage.set(stage.DEV)
        dev_log.info("visible in dev")
        expect(self.capture.records).length(2)

        with expect.raises(ValueError, "Unknown stage 'dve'"):
            Logger("Bad", stage="dve")

    def test_dependency_injection_sets_class_name_and_allows_mocking(self) -> None:
        class UsersService:
            def __init__(self, logger: Logger) -> None:
                self.logger = logger

        class AuthService:
            def __init__(self, logger: Logger) -> None:
                self.logger = logger

        @Module(providers=[UsersService, AuthService])
        class AppModule:
            pass

        stack = TestStack(AppModule)
        users = stack.get(UsersService)
        auth = stack.get(AuthService)

        expect(users.logger).instance_of(Logger)
        expect(users.logger.name).equal("UsersService")
        expect(auth.logger.name).equal("AuthService")
        expect(users.logger is auth.logger).is_false()

        # Mocking Logger in tests works seamlessly
        mocked_stack = TestStack(AppModule).mock(Logger)
        mocked_users = mocked_stack.get(UsersService)
        mocked_users.logger.info("hello")
        expect(mocked_stack.get(Logger).info).called_with("hello")

    def test_eventstack_config_applies_logging_level(self) -> None:
        stage.set(stage.PROD)
        stage.unset(stage.DEV)

        @Module()
        class AppModule:
            pass

        config = EventStackConfig(logging=Logging(level="DEBUG"))
        EventStack(AppModule, config)
        self.capture.records.clear()

        log = Logger("ConfigTest")
        log.debug("debug enabled in prod via config")
        expect(self.capture.records).length(1)
        expect(self.capture.records[0].levelno).equal(logging.DEBUG)

        config_warn = EventStackConfig(logging=Logging(level="warning"))
        EventStack(AppModule, config_warn)

        log.info("filtered out")
        log.warning("allowed")
        expect(self.capture.records).length(2)
        expect(self.capture.records[1].levelno).equal(logging.WARNING)

    def test_logging_env_prefix_and_validation(self) -> None:
        with patch.dict(os.environ, {"LOG_LEVEL": "error"}, clear=False):
            cfg = Logging(env_prefix="LOG")
            expect(cfg.level).equal("ERROR")

        with expect.raises(ValidationError, "Unknown log level"):
            Logging(level="NOPE")

    def test_add_level_with_relative_named_and_numeric_levels(self) -> None:
        audit_num = Logger.add_level("audit", color="cyan")
        sec_num = Logger.add_level("security", above=Logger.WARNING, color="magenta")
        trace_num = Logger.add_level("trace", below=Logger.DEBUG, color="gray")
        custom_num = Logger.add_level("metric", level=22, color="green")

        expect(audit_num).equal(Logger.INFO)
        expect(sec_num).gt(Logger.WARNING).lt(Logger.ERROR)
        expect(trace_num).lt(Logger.DEBUG).gt(0)
        expect(custom_num).equal(22)
        expect(Logger.SECURITY).equal(sec_num)
        expect(Logger.get_color("audit")).equal("cyan")

        log = Logger("AuthService")
        log.info("normal info")
        log.audit("role changed", user_id=42)
        log.security("suspicious login", ip="1.2.3.4")

        # AUDIT at level 20 does not overwrite INFO label
        expect(self.capture.records[0].eventstack_level_name).equal("INFO")
        expect(self.capture.records[1].eventstack_level_name).equal("AUDIT")
        expect(self.capture.records[2].eventstack_level_name).equal("SECURITY")

        # Logging config recognizes custom levels by name
        Logger.configure(Logging(level="SECURITY"))
        log.warning("filtered warning")
        log.security("passes security threshold")
        expect(self.capture.records).length(4)
        expect(self.capture.records[3].eventstack_level_name).equal("SECURITY")

    def test_add_level_and_set_color_validation(self) -> None:
        Logger.set_color("info", "cyan")
        expect(Logger.get_color("info")).equal("cyan")

        with expect.raises(ValueError, "Cannot overwrite built-in"):
            Logger.add_level("info", color="blue")

        with expect.raises(ValueError, "Specify at most one"):
            Logger.add_level("bad", level=20, above=Logger.INFO)

        with expect.raises(ValueError, "Unknown color"):
            Logger.add_level("bad", color="rainbow")

        with expect.raises(ValueError, "Invalid log level method name"):
            Logger.add_level("bad name")


class LoggerRequestIdTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        stage.reset()
        stage.set(stage.DEV)
        Logger.clear_request()
        self.root = logging.getLogger("eventstack.app")
        self._old_handlers = list(self.root.handlers)
        self._old_level = self.root.level
        self.capture = _ListHandler()
        self.root.handlers = [self.capture]
        self.root.setLevel(logging.DEBUG)

    def tearDown(self) -> None:
        Logger.clear_request()
        Logger.reset_config()
        self.root.handlers = self._old_handlers
        self.root.setLevel(self._old_level)
        stage.reset()

    def test_get_set_and_with_request_id(self) -> None:
        log = Logger("Jobs")
        expect(log.get_request()).is_none()

        auto_id = log.set_request()
        expect(auto_id).instance_of(str).length(8)
        expect(log.get_request()).equal(auto_id)

        with log.set_request("job-42") as req_id:
            expect(req_id).equal("job-42")
            expect(log.get_request()).equal("job-42")
            log.info("inside job")

        # Restores previous ID after `with` block
        expect(log.get_request()).equal(auto_id)
        expect(self.capture.records[0].eventstack_request_id).equal("job-42")

        log.clear_request()
        expect(log.get_request()).is_none()

    async def test_parallel_rpc_requests_keep_isolated_request_ids(self) -> None:
        class UsersService:
            def __init__(self, logger: Logger) -> None:
                self.logger = logger

            async def create(self, name: str) -> str:
                self.logger.info("creating", name=name)
                await asyncio.sleep(0.02)
                self.logger.info("created", name=name)
                return self.logger.get_request() or ""

        @Controller("users")
        class UsersController:
            def __init__(self, service: UsersService) -> None:
                self.service = service

            @Endpoint("create")
            async def create(self, name: str) -> str:
                return await self.service.create(name)

        @Module(providers=[UsersService], controllers=[UsersController])
        class UsersModule:
            pass

        stack = TestStack(UsersModule)
        res_a, res_b = await asyncio.gather(
            stack.call(UsersController.create, name="Elias"),
            stack.call(UsersController.create, name="Ada"),
        )

        expect(res_a).ok()
        expect(res_b).ok()
        expect(res_a.data).not_empty()
        expect(res_b.data).not_empty()
        expect(res_a.data).not_equal(res_b.data)

        elias_ids = {
            r.eventstack_request_id
            for r in self.capture.records
            if r.eventstack_context == "UsersService" and r.eventstack_fields.get("name") == "Elias"
        }
        ada_ids = {
            r.eventstack_request_id
            for r in self.capture.records
            if r.eventstack_context == "UsersService" and r.eventstack_fields.get("name") == "Ada"
        }
        expect(elias_ids).equal({res_a.data})
        expect(ada_ids).equal({res_b.data})
        expect(Logger.get_request()).is_none()

    async def test_subscribe_emit_sets_automatic_request_id(self) -> None:
        @Controller("devices")
        class DevicesController:
            def __init__(self, logger: Logger) -> None:
                self.logger = logger

            @Subscribe("devices/ping")
            async def on_ping(self, device: str) -> str:
                self.logger.info("ping", device=device)
                return self.logger.get_request() or ""

        @Module(controllers=[DevicesController])
        class DevicesModule:
            pass

        stack = TestStack(DevicesModule)
        results = await stack.emit("devices/ping", device="esp-1")

        expect(results[0]).length(8)
        device_records = [r for r in self.capture.records if r.eventstack_context == "DevicesController"]
        expect(device_records).length(1)
        expect(device_records[0].eventstack_request_id).equal(results[0])
        expect(Logger.get_request()).is_none()

    async def test_context_attaches_nested_and_isolated_fields(self) -> None:
        orders_log = Logger("OrdersService")
        payment_log = Logger("PaymentService")

        with orders_log.context(order_id=99, user_id=42):
            orders_log.info("checking stock")
            with orders_log.context(step="charge"):
                payment_log.info("charging card", user_id=7)  # call-level overrides context
            orders_log.success("done")

        orders_log.info("outside context")

        expect(self.capture.records[0].eventstack_fields).equal({"order_id": 99, "user_id": 42})
        expect(self.capture.records[1].eventstack_fields).equal({"order_id": 99, "user_id": 7, "step": "charge"})
        expect(self.capture.records[2].eventstack_fields).equal({"order_id": 99, "user_id": 42})
        expect(self.capture.records[3].eventstack_fields).equal({})

        self.capture.records.clear()

        async def worker(user: str) -> None:
            with orders_log.context(user=user):
                await asyncio.sleep(0.01)
                orders_log.info("tick")

        await asyncio.gather(worker("Elias"), worker("Ada"))
        seen = {r.eventstack_fields["user"] for r in self.capture.records}
        expect(seen).equal({"Elias", "Ada"})

    async def test_timer_logs_duration_on_success_and_failure(self) -> None:
        log = Logger("DbService")

        with log.timer("Database query", table="users"):
            await asyncio.sleep(0.01)

        expect(self.capture.records).length(1)
        rec = self.capture.records[0]
        expect(rec.levelno).equal(SUCCESS_LEVEL)
        expect(rec.eventstack_level_name).equal("SUCCESS")
        expect(rec.eventstack_message).contains("Database query completed in")
        expect(rec.eventstack_fields["table"]).equal("users")
        expect(rec.eventstack_fields["duration_ms"]).gte(0)

        with expect.raises(RuntimeError, "db down"):
            with log.timer("Broken query", level="DEBUG"):
                raise RuntimeError("db down")

        expect(self.capture.records).length(2)
        err_rec = self.capture.records[1]
        expect(err_rec.levelno).equal(logging.ERROR)
        expect(err_rec.eventstack_message).contains("Broken query failed after")
        expect(err_rec.exc_info).not_none()

    def test_secret_redaction_nested_pydantic_and_custom_keys(self) -> None:
        log = Logger("AuthService")
        log.info(
            "Login attempt",
            username="elias",
            password="123456",
            access_token="tok-abc",
            nested={
                "api_key": "sk-live",
                "headers": {"Authorization": "Bearer xyz", "ok": "yes"},
                "items": [{"client_secret": "s3cr3t", "name": "app"}],
            },
            vault=SecretStr("super-secret"),
        )

        fields = self.capture.records[0].eventstack_fields
        expect(fields["username"]).equal("elias")
        expect(fields["password"]).equal("********")
        expect(fields["access_token"]).equal("********")
        expect(fields["vault"]).equal("********")
        expect(fields["nested"]["api_key"]).equal("********")
        expect(fields["nested"]["headers"]).equal({"Authorization": "********", "ok": "yes"})
        expect(fields["nested"]["items"]).equal([{"client_secret": "********", "name": "app"}])
        expect(self.capture.records[0].getMessage()).not_contains("123456").not_contains("sk-live")

        # Custom redact keys via Logging(redact=[...])
        Logger.configure(Logging(level="DEBUG", redact=["email", "phone"]))
        log.info("Contact", email="elias@example.com", phone="+972-50", name="Elias")
        custom_fields = self.capture.records[1].eventstack_fields
        expect(custom_fields).equal({"email": "********", "phone": "********", "name": "Elias"})

        # Circular dict does not crash
        cyclic: dict[str, object] = {"user": "elias"}
        cyclic["self"] = cyclic
        log.info("Cyclic", data=cyclic)
        expect(self.capture.records[2].eventstack_fields["data"]["self"]).equal("{...}")

    async def test_log_decorator_on_class_masks_secrets_and_logs_tree(self) -> None:
        @Log
        class EmailService:
            async def send(self, to: str, token: str) -> str:
                return "sent"

        @Log
        class UsersService:
            def __init__(self, email: EmailService) -> None:
                self.email = email

            def _internal(self) -> str:
                return "ignored"

            async def create_user(self, name: str, password: str) -> dict[str, str]:
                self._internal()
                status = await self.email.send(f"{name}@example.com", token="secret-tok")
                return {"name": name, "status": status, "api_key": "sk-123"}

        @Module(providers=[EmailService, UsersService])
        class AppModule:
            pass

        stack = TestStack(AppModule)
        users = stack.get(UsersService)
        self.capture.records.clear()
        res = await users.create_user("Elias", password="my-password")
        expect(res["name"]).equal("Elias")

        # _internal was ignored; inner EmailService.send is indented under create_user
        expect(self.capture.records).length(2)
        inner_msg = self.capture.records[0].eventstack_message
        outer_msg = self.capture.records[1].eventstack_message

        expect(inner_msg).contains("└─ ✓ send").contains("token='********'").not_contains("secret-tok")
        expect(outer_msg).contains("✓ create_user").contains("password='********'").not_contains("my-password")
        expect(outer_msg).contains("'api_key': '********'").not_contains("sk-123")

    async def test_log_decorator_logs_errors_and_works_with_endpoint(self) -> None:
        @Controller("auth")
        class AuthController:
            @Endpoint("login")
            @Log(level="INFO")
            async def login(self, username: str, password: str) -> dict[str, str]:
                if password != "ok":
                    raise ValueError("bad credentials")
                return {"user": username}

        @Module(controllers=[AuthController])
        class AuthModule:
            pass

        stack = TestStack(AuthModule)
        self.capture.records.clear()
        ok_res = await stack.call(AuthController.login, username="elias", password="ok")
        expect(ok_res).ok({"user": "elias"})

        err_res = await stack.call(AuthController.login, username="elias", password="wrong")
        expect(err_res).error("Internal server error")

        auth_records = [r for r in self.capture.records if r.eventstack_context == "AuthController"]
        expect(auth_records).length(2)
        expect(auth_records[0].levelno).equal(logging.INFO)
        expect(auth_records[0].eventstack_message).contains("✓ login")
        expect(auth_records[1].levelno).equal(logging.ERROR)
        expect(auth_records[1].eventstack_message).contains("✗ login").contains("ValueError")
        expect(auth_records[1].eventstack_message).not_contains("wrong")

    def test_log_flow_traces_lines_only_in_dev(self) -> None:
        @Log(flow=True)
        def compute(x: int) -> int:
            doubled = x * 2
            final = doubled + 1
            return final

        # Active stage is DEV (set in setUp) -> line flow is logged
        expect(compute(5)).equal(11)
        messages = [r.eventstack_message for r in self.capture.records]
        expect(any("doubled = x * 2" in m for m in messages)).is_true()
        expect(any("final = doubled + 1" in m for m in messages)).is_true()
        expect(messages[-1]).contains("✓ compute").contains("out: 11")

        # In PROD -> no line-by-line flow, only summary when level allows
        self.capture.records.clear()
        stage.set(stage.PROD)
        stage.unset(stage.DEV)
        Logger.configure(Logging(level="DEBUG"))

        expect(compute(5)).equal(11)
        prod_messages = [r.eventstack_message for r in self.capture.records]
        expect(prod_messages).length(1)
        expect(prod_messages[0]).contains("✓ compute")

    def test_pretty_and_json_formatters(self) -> None:
        log = Logger("UsersService")
        with log.set_request("a82f"):
            log.info("User created", user_id=42, path=Path("a/b"))
            try:
                raise ConnectionRefusedError("Connection refused")
            except ConnectionRefusedError:
                log.exception("Database failed")

        info_rec, err_rec = self.capture.records[0], self.capture.records[1]

        # Pretty without colors
        pretty_plain = PrettyFormatter(use_colors=False, unicode_box=True, show_tracebacks=True)
        rendered_info = pretty_plain.format(info_rec)
        expect(rendered_info).contains("INFO").contains("[a82f]").contains("UsersService").contains("User created")
        expect(rendered_info).contains("user_id=42").not_contains("\033[")

        rendered_err = pretty_plain.format(err_rec)
        expect(rendered_err).contains("ConnectionRefusedError").contains("Connection refused").contains("▶")

        # Pretty with colors
        pretty_color = PrettyFormatter(use_colors=True)
        expect(pretty_color.format(info_rec)).contains("\033[34m")

        # JSON formatter
        json_fmt = JsonFormatter()
        parsed_info = json.loads(json_fmt.format(info_rec))
        expect(parsed_info).matches({
            "level": "INFO",
            "context": "UsersService",
            "request_id": "a82f",
            "message": "User created",
            "user_id": 42,
        })
        expect(parsed_info["timestamp"].endswith("Z")).is_true()

        parsed_err = json.loads(json_fmt.format(err_rec))
        expect(parsed_err["error"]).matches({
            "type": "ConnectionRefusedError",
            "message": "Connection refused",
        })
        expect(parsed_err["error"]["traceback"]).contains("ConnectionRefusedError")

    def test_logging_hide_levels_on_error_and_env_prefix(self) -> None:
        alerts: list[dict[str, object]] = []

        def on_error(entry: dict[str, object]) -> None:
            alerts.append(entry)

        Logger.configure(
            Logging(
                level="DEBUG",
                format="json",
                colors=False,
                hide=["HeartbeatService"],
                levels={"MQTT": "WARNING", "faststream": "ERROR"},
                on_error=on_error,
            )
        )

        hb = Logger("HeartbeatService")
        mqtt = Logger("MQTT")
        users = Logger("UsersService")

        hb.error("should be hidden")
        mqtt.info("filtered out by per-component level")
        mqtt.warning("mqtt warning allowed")
        users.error("db crashed", code=500)

        expect(self.capture.records).length(2)
        expect(self.capture.records[0].eventstack_context).equal("MQTT")
        expect(self.capture.records[1].eventstack_context).equal("UsersService")
        expect(logging.getLogger("faststream").level).equal(logging.ERROR)

        # on_error fired only for UsersService.error (not for hidden Heartbeat or MQTT warning)
        expect(alerts).length(1)
        expect(alerts[0]).matches({"level": "ERROR", "context": "UsersService", "message": "db crashed"})

        # env_prefix supports format & colors
        with patch.dict(os.environ, {"LOG_LEVEL": "INFO", "LOG_FORMAT": "json", "LOG_COLORS": "false"}, clear=False):
            cfg = Logging(env_prefix="LOG")
            expect(cfg.level).equal("INFO")
            expect(cfg.format).equal("json")
            expect(cfg.colors).is_false()

    async def test_automatic_framework_logging_covers_modules_router_and_lifespan(self) -> None:
        @Controller("ping")
        class PingController:
            @Endpoint("now")
            async def now(self) -> str:
                return "pong"

        @Module(controllers=[PingController])
        class PingModule:
            pass

        app = EventStack(PingModule, EventStackConfig())
        async with app.lifespan():
            res = await TestStack(PingModule).call(PingController.now)
            expect(res).ok("pong")

        contexts = {r.eventstack_context for r in self.capture.records}
        messages = [r.eventstack_message for r in self.capture.records]

        expect(contexts).contains("ModuleLoader").contains("Router").contains("Application")
        expect(any("PingModule initialized" in m for m in messages)).is_true()
        expect(any("ping.now registered" in m for m in messages)).is_true()
        expect(any("Starting application" in m for m in messages)).is_true()
        expect(any("Application stopped" in m for m in messages)).is_true()
        expect(any("← ping.now" in m for m in messages)).is_true()

import logging
import unittest

from pydantic import ValidationError

from eventstack import (
    BadRequestException,
    ConflictException,
    EventStackConfig,
    EventStackException,
    ForbiddenException,
    HttpException,
    Logger,
    Logging,
    Module,
    NotFoundException,
    ServiceUnavailableException,
    Subscribe,
    TooManyRequestsException,
    UnauthorizedException,
)
from eventstack.api import Controller, Endpoint
from eventstack.env import stage
from eventstack.exceptions import (
    BadGatewayException,
    GatewayTimeoutException,
    GoneException,
    InternalServerErrorException,
    MethodNotAllowedException,
    NotAcceptableException,
    NotImplementedException,
    PayloadTooLargeException,
    RequestTimeoutException,
    UnprocessableEntityException,
    UnsupportedMediaTypeException,
)
from eventstack.testing import TestStack, expect


class _CaptureHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


class ExceptionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        stage.reset()
        stage.set(stage.DEV)
        self.root = logging.getLogger("eventstack.app")
        self._old_handlers = list(self.root.handlers)
        self._old_level = self.root.level
        self.capture = _CaptureHandler()
        self.root.handlers = [self.capture]
        self.root.setLevel(logging.DEBUG)

    def tearDown(self) -> None:
        Logger.reset_config()
        self.root.handlers = self._old_handlers
        self.root.setLevel(self._old_level)
        stage.reset()

    def test_all_builtin_exceptions_have_expected_status_and_code(self) -> None:
        expect(HttpException is EventStackException).is_true()

        cases = [
            (BadRequestException, 400, "BAD_REQUEST"),
            (UnauthorizedException, 401, "UNAUTHORIZED"),
            (ForbiddenException, 403, "FORBIDDEN"),
            (NotFoundException, 404, "NOT_FOUND"),
            (MethodNotAllowedException, 405, "METHOD_NOT_ALLOWED"),
            (NotAcceptableException, 406, "NOT_ACCEPTABLE"),
            (RequestTimeoutException, 408, "REQUEST_TIMEOUT"),
            (ConflictException, 409, "CONFLICT"),
            (GoneException, 410, "GONE"),
            (PayloadTooLargeException, 413, "PAYLOAD_TOO_LARGE"),
            (UnsupportedMediaTypeException, 415, "UNSUPPORTED_MEDIA_TYPE"),
            (UnprocessableEntityException, 422, "UNPROCESSABLE_ENTITY"),
            (TooManyRequestsException, 429, "TOO_MANY_REQUESTS"),
            (InternalServerErrorException, 500, "INTERNAL_SERVER_ERROR"),
            (NotImplementedException, 501, "NOT_IMPLEMENTED"),
            (BadGatewayException, 502, "BAD_GATEWAY"),
            (ServiceUnavailableException, 503, "SERVICE_UNAVAILABLE"),
            (GatewayTimeoutException, 504, "GATEWAY_TIMEOUT"),
        ]
        for exc_cls, expected_status, expected_code in cases:
            err = exc_cls()
            expect(err.status).equal(expected_status)
            expect(err.code).equal(expected_code)
            expect(err.message).not_empty()

        custom = HttpException("I'm a teapot", 418, code="TEAPOT", details={"cup": True})
        expect(custom.status).equal(418)
        expect(custom.code).equal("TEAPOT")
        expect(custom.details).equal({"cup": True})

    async def test_dispatcher_maps_typed_and_unexpected_exceptions(self) -> None:
        alerts: list[dict[str, object]] = []
        Logger.configure(Logging(level="DEBUG", on_error=alerts.append))

        @Controller("users")
        class UsersController:
            @Endpoint("get")
            async def get(self, user_id: int) -> dict[str, int]:
                if user_id == 404:
                    raise NotFoundException(f"User {user_id} not found")
                if user_id == 400:
                    raise BadRequestException("Invalid ID", details={"field": "user_id"})
                if user_id == 503:
                    raise ServiceUnavailableException("Database offline")
                if user_id == 500:
                    raise ZeroDivisionError("secret internal math failure")
                return {"id": user_id}

        @Module(controllers=[UsersController])
        class UsersModule:
            pass

        stack = TestStack(UsersModule)

        # 404 NotFoundException -> WARNING, does NOT trigger on_error
        res_404 = await stack.call(UsersController.get, user_id=404)
        expect(res_404).error("User 404 not found", status=404, code="NOT_FOUND")
        expect(alerts).empty()

        # 400 BadRequestException with details -> WARNING, does NOT trigger on_error
        res_400 = await stack.call(UsersController.get, user_id=400)
        expect(res_400).error("Invalid ID", status=400, code="BAD_REQUEST")
        expect(res_400.details).equal({"field": "user_id"})
        expect(alerts).empty()

        # 503 ServiceUnavailableException -> ERROR, triggers on_error
        res_503 = await stack.call(UsersController.get, user_id=503)
        expect(res_503).error("Database offline", status=503, code="SERVICE_UNAVAILABLE")
        expect(alerts).length(1)

        # Unexpected crash -> safe 500 without leaking internal details, triggers on_error
        res_500 = await stack.call(UsersController.get, user_id=500)
        expect(res_500).error("Internal server error", status=500, code="INTERNAL_SERVER_ERROR")
        expect(res_500.error).not_contains("secret internal")
        expect(alerts).length(2)

        # Unknown endpoint also returns structured 404
        res_missing = await stack.call("users.unknown")
        expect(res_missing).error("Endpoint not found", status=404, code="NOT_FOUND")

    async def test_config_exception_mappers_support_classes_lambdas_and_mro(self) -> None:
        class UserAlreadyExists(Exception):
            pass

        class FakeStripeError(Exception):
            def __init__(self, user_message: str, stripe_code: str) -> None:
                super().__init__("internal stripe detail")
                self.user_message = user_message
                self.stripe_code = stripe_code

        @Controller("billing")
        class BillingController:
            @Endpoint("run")
            async def run(self, mode: str) -> str:
                if mode == "exists":
                    raise UserAlreadyExists("Email already registered")
                if mode == "stripe":
                    raise FakeStripeError("Your card has expired", "expired_card")
                if mode == "conn":
                    raise ConnectionRefusedError("broker down")
                if mode == "os":
                    raise OSError("disk full")
                return "ok"

        @Module(controllers=[BillingController])
        class BillingModule:
            pass

        config = EventStackConfig(
            exceptions={
                UserAlreadyExists: ConflictException,
                FakeStripeError: lambda exc: BadRequestException(
                    exc.user_message,
                    details={"stripe_code": exc.stripe_code},
                ),
                OSError: ServiceUnavailableException,
                ConnectionRefusedError: BadGatewayException,
            },
        )
        stack = TestStack(BillingModule, config=config)

        res_exists = await stack.call(BillingController.run, mode="exists")
        expect(res_exists).error("Email already registered", status=409, code="CONFLICT")

        res_stripe = await stack.call(BillingController.run, mode="stripe")
        expect(res_stripe).error("Your card has expired", status=400, code="BAD_REQUEST")
        expect(res_stripe.details).equal({"stripe_code": "expired_card"})

        # MRO specificity: ConnectionRefusedError (502) beats general OSError (503)
        res_conn = await stack.call(BillingController.run, mode="conn")
        expect(res_conn).error("broker down", status=502, code="BAD_GATEWAY")

        res_os = await stack.call(BillingController.run, mode="os")
        expect(res_os).error("disk full", status=503, code="SERVICE_UNAVAILABLE")

        with expect.raises(ValidationError, "must be an exception class"):
            EventStackConfig(exceptions={"not-a-class": BadRequestException})  # type: ignore[dict-item]

        with expect.raises(ValidationError, "must be an EventStackException subclass or callable"):
            EventStackConfig(exceptions={ValueError: "not-callable"})

    async def test_broken_exception_mapper_returns_safe_500(self) -> None:
        class WeirdError(Exception):
            pass

        @Controller("broken")
        class BrokenController:
            @Endpoint("go")
            async def go(self) -> str:
                raise WeirdError("raw")

        @Module(controllers=[BrokenController])
        class BrokenModule:
            pass

        config = EventStackConfig(
            exceptions={
                WeirdError: lambda exc: BadRequestException(exc.nonexistent_attr),
            },
        )
        stack = TestStack(BrokenModule, config=config)
        res = await stack.call(BrokenController.go)
        expect(res).error("Internal server error", status=500, code="INTERNAL_SERVER_ERROR")

    async def test_subscribe_handles_typed_and_mapped_exceptions_with_reply(self) -> None:
        class DeviceOffline(Exception):
            pass

        @Controller("devices")
        class DevicesController:
            @Subscribe("devices/cmd", reply="devices/reply")
            async def on_cmd(self, device_id: str) -> str:
                if device_id == "missing":
                    raise NotFoundException("Device not found")
                if device_id == "offline":
                    raise DeviceOffline("ESP unreachable")
                return "ok"

        @Module(controllers=[DevicesController])
        class DevicesModule:
            pass

        config = EventStackConfig(
            exceptions={DeviceOffline: ServiceUnavailableException},
            transports={"mqtt": __import__("eventstack").MQTT()},
        )
        stack = TestStack(DevicesModule, config=config)

        await stack.emit("devices/cmd", device_id="missing")
        expect(stack).published(
            "devices/reply",
            {"error": "Device not found", "status": 404, "code": "NOT_FOUND"},
        )

        await stack.emit("devices/cmd", device_id="offline")
        expect(stack).published(
            "devices/reply",
            {"error": "ESP unreachable", "status": 503, "code": "SERVICE_UNAVAILABLE"},
        )

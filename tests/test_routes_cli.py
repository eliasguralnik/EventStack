import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from eventstack import (
    Dto,
    EventStack,
    EventStackConfig,
    Guard,
    HTTP,
    MQTT,
    Middleware,
    Module,
    Public,
    RequestContext,
    Roles,
    Subscribe,
    UseGuards,
    UseMiddleware,
)
from eventstack.api import Controller, Endpoint
from eventstack.cli import main
from eventstack.cli.routes import format_routes, inspect_routes
from eventstack.cli.scaffold import create_project, generate_module
from eventstack.testing import expect


class RoutesCliTests(unittest.TestCase):
    def test_inspect_and_format_routes(self) -> None:
        class AuthGuard(Guard):
            def can_activate(self, ctx: RequestContext) -> bool:
                return True

        class TimingMw(Middleware):
            async def handle(self, ctx: RequestContext, next):
                return await next()

        class CreateUserDto(Dto):
            name: str

        @Controller("users")
        @UseGuards(AuthGuard)
        class UsersController:
            @Endpoint("login")
            @Public()
            async def login(self) -> str:
                return "tok"

            @Endpoint("create", transport="api")
            @Roles("admin", "moderator")
            @UseMiddleware(TimingMw)
            async def create(self, data: CreateUserDto) -> str:
                return data.name

            @Subscribe("orders/created", reply="orders/ack")
            async def on_order(self, order_id: int) -> dict[str, int]:
                return {"id": order_id}

        @Module(controllers=[UsersController])
        class AppModule:
            pass

        config = EventStackConfig(
            transports={
                "api": HTTP(port=8000, sse=True, cors=True),
                "broker": MQTT(retries=3, dlq="{topic}.dlq"),
            }
        )
        app = EventStack(AppModule, config)
        info = inspect_routes(app)

        expect(len(info["endpoints"])).equal(2)
        create_ep = next(e for e in info["endpoints"] if e["action"] == "users.create")
        expect(create_ep["dto"]).equal("CreateUserDto")
        expect(create_ep["guards"]).equal(["AuthGuard"])
        expect(create_ep["roles"]).equal(["admin", "moderator"])
        expect(create_ep["middleware"]).equal(["TimingMw"])
        expect(create_ep["transport"]).equal("api")

        login_ep = next(e for e in info["endpoints"] if e["action"] == "users.login")
        expect(login_ep["public"]).is_true()

        expect(info["subscriptions"]).equal(
            [
                {
                    "topic": "orders/created",
                    "broker": "broker",
                    "reply": "orders/ack",
                    "retries": 3,
                    "dlq": "orders/created.dlq",
                }
            ]
        )

        rendered = format_routes(info)
        expect(rendered).contains("RPC Endpoints (2)")
        expect(rendered).contains("users.create")
        expect(rendered).contains("dto=CreateUserDto")
        expect(rendered).contains("roles=admin,moderator")
        expect(rendered).contains("[PUBLIC]")
        expect(rendered).contains("Subscriptions (1)")
        expect(rendered).contains("dlq=orders/created.dlq")
        expect(rendered).contains("HTTP Listeners (1)")

    def test_cli_routes_command_in_generated_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            create_project(root)
            generate_module(root, "users")

            prev_cwd = os.getcwd()
            os.chdir(root)
            try:
                buf_text = io.StringIO()
                with redirect_stdout(buf_text):
                    main(["routes"])
                output = buf_text.getvalue()
                expect(output).contains("RPC Endpoints (1)")
                expect(output).contains("users.hello")

                buf_json = io.StringIO()
                with redirect_stdout(buf_json):
                    main(["routes", "--json"])
                parsed = json.loads(buf_json.getvalue())
                expect(parsed["endpoints"][0]["action"]).equal("users.hello")
            finally:
                os.chdir(prev_cwd)


if __name__ == "__main__":
    unittest.main()

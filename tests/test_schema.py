import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from uuid import UUID

from eventstack import (
    Dto,
    EventStackConfig,
    Guard,
    HTTP,
    MQTT,
    Module,
    Public,
    RequestContext,
    Roles,
    Subscribe,
    UseGuards,
)
from eventstack.api import Controller, Endpoint
from eventstack.cli import main
from eventstack.cli.scaffold import create_project, generate_module
from eventstack.dto import Email, Field, NonEmptyStr, PositiveInt
from eventstack.env import stage
from eventstack.testing import TestStack, expect


class CreateUserDto(Dto):
    name: NonEmptyStr = Field(description="Display name")
    email: Email
    age: PositiveInt = Field(ge=18)


class UserOutDto(Dto):
    id: str
    email: str


class OrderEventDto(Dto):
    order_id: int
    total: float


class SchemaTests(unittest.TestCase):
    def tearDown(self) -> None:
        stage.reset()

    def test_build_schema_covers_dto_primitives_subscriptions_and_transports(self) -> None:
        class AuthGuard(Guard):
            def can_activate(self, ctx: RequestContext) -> bool:
                return True

        @Controller("users")
        @UseGuards(AuthGuard)
        class UsersController:
            @Endpoint("create")
            @Roles("admin")
            async def create(self, data: CreateUserDto, ctx: RequestContext) -> UserOutDto:
                """Create a new user account."""
                return UserOutDto(id="1", email=data.email)

            @Endpoint("get")
            @Public()
            async def get(self, user_id: UUID, include_roles: bool = False) -> dict[str, str]:
                return {"id": str(user_id)}

            @Subscribe("orders/created", reply="orders/ack")
            async def on_order(self, data: OrderEventDto) -> dict[str, int]:
                """Handle newly created orders."""
                return {"id": data.order_id}

        @Module(controllers=[UsersController])
        class AppModule:
            pass

        config = EventStackConfig(
            transports={
                "api": HTTP(port=8000, sse=True, cors=True),
                "broker": MQTT(retries=3, dlq="{topic}.dlq"),
            }
        )
        stack = TestStack(AppModule, config=config)
        schema = stack.schema()

        # 1) DTO endpoint
        create_action = schema["actions"]["users.create"]
        expect(create_action["description"]).equal("Create a new user account.")
        expect(create_action["public"]).is_false()
        expect(create_action["guards"]).equal(["AuthGuard"])
        expect(create_action["roles"]).equal(["admin"])
        expect(create_action["input"]["properties"]).contains("name")
        expect(create_action["input"]["properties"]).contains("email")
        expect(create_action["input"]["properties"]["name"]["description"]).equal("Display name")
        expect(create_action["input"]["properties"]["age"]["minimum"]).equal(18)
        expect(create_action["output"]["properties"]).contains("id")
        expect(create_action["output"]["properties"]).contains("email")

        # 2) Typed-parameter endpoint (RequestContext not leaked, defaults not in required)
        get_action = schema["actions"]["users.get"]
        expect(get_action["public"]).is_true()
        expect(get_action["input"]["properties"]).contains("user_id")
        expect(get_action["input"]["properties"]).contains("include_roles")
        expect(get_action["input"]["required"]).equal(["user_id"])

        # 3) Subscription schema
        expect(len(schema["subscriptions"])).equal(1)
        sub = schema["subscriptions"][0]
        expect(sub["topic"]).equal("orders/created")
        expect(sub["broker"]).equal("broker")
        expect(sub["broker_type"]).equal("MQTT")
        expect(sub["description"]).equal("Handle newly created orders.")
        expect(sub["reply"]).equal("orders/ack")
        expect(sub["retries"]).equal(3)
        expect(sub["dlq"]).equal("orders/created.dlq")
        expect(sub["input"]["properties"]).contains("order_id")

        # 4) Transports summary
        expect(schema["transports"]["api"]["type"]).equal("HTTP")
        expect(schema["transports"]["api"]["sse"]).is_true()
        expect(schema["transports"]["api"]["cors"]).is_true()

    def test_http_schema_enabled_defaults_to_dev_stage_only(self) -> None:
        http_auto = HTTP()
        stage.unset_all()
        stage.set(stage.PROD)
        expect(http_auto.schema_enabled()).is_false()

        stage.unset_all()
        stage.set(stage.DEV)
        expect(http_auto.schema_enabled()).is_true()

        expect(HTTP(expose_schema=True).schema_enabled()).is_true()
        expect(HTTP(expose_schema=False).schema_enabled()).is_false()

    def test_cli_schema_command_exports_valid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            create_project(root)
            generate_module(root, "users")

            prev_cwd = os.getcwd()
            os.chdir(root)
            try:
                buf = io.StringIO()
                with redirect_stdout(buf):
                    main(["schema"])
                parsed = json.loads(buf.getvalue())
                expect(parsed["actions"]).contains("users.hello")
                expect(parsed["actions"]["users.hello"]["input"]["required"]).equal(["name"])
            finally:
                os.chdir(prev_cwd)


if __name__ == "__main__":
    unittest.main()

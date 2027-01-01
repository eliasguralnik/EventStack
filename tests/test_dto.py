import unittest
from dataclasses import dataclass
from enum import Enum
from uuid import UUID

from pydantic import BaseModel

from eventstack import (
    Dto,
    ForbiddenException,
    Module,
    Scope,
    UnprocessableEntityException,
    provide,
)
from eventstack.api import Controller, Endpoint
from eventstack.dto import (
    DtoConfig,
    Email,
    Field,
    NonEmptyStr,
    PositiveInt,
    Secret,
    computed,
    model_validator,
    validator,
)
from eventstack.testing import TestStack, expect


class Role(str, Enum):
    ADMIN = "admin"
    MEMBER = "member"


class AddressDto(Dto):
    city: NonEmptyStr
    zip_code: str = Field(pattern=r"^\d{5}$")


class CreateUserDto(Dto):
    name: NonEmptyStr = Field(min_length=2, max_length=50)
    email: Email
    age: PositiveInt = Field(ge=18, le=120)
    password: Secret
    role: Role = Role.MEMBER
    address: AddressDto | None = None

    @validator("name")
    def normalize_name(cls, value: str) -> str:
        return value.strip()

    @model_validator
    def check_password_not_name(self) -> "CreateUserDto":
        if self.name.lower() in self.password.get_secret_value().lower():
            raise ValueError("Password must not contain the user's name")
        return self

    @computed
    @property
    def label(self) -> str:
        return f"{self.name} <{self.email}>"


class StrictDto(Dto):
    model_config = DtoConfig(extra="forbid")
    code: NonEmptyStr


class NativePydanticModel(BaseModel):
    title: str
    count: int


@dataclass
class FilterData:
    tag: str
    limit: int = 10


class DtoValidationTests(unittest.IsolatedAsyncioTestCase):
    async def test_dto_endpoint_validates_coerces_and_strips_unknown_fields(self) -> None:
        @Controller("users")
        class UsersController:
            @Endpoint("create")
            async def create(self, data: CreateUserDto) -> dict[str, object]:
                return {
                    "name": data.name,
                    "email": data.email,
                    "age": data.age,
                    "role": data.role.value,
                    "label": data.label,
                    "city": data.address.city if data.address else None,
                    "has_extra": hasattr(data, "is_admin"),
                }

        @Module(controllers=[UsersController])
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            res = await stack.call(
                "users.create",
                name="  Elias  ",
                email="  Elias@Example.COM ",
                age="25",
                password="very-strong-password",
                role="admin",
                address={"city": "  Tel Aviv ", "zip_code": "12345"},
                is_admin=True,  # unknown field must be stripped silently
            )
            expect(res).ok(
                {
                    "name": "Elias",
                    "email": "elias@example.com",
                    "age": 25,
                    "role": "admin",
                    "label": "Elias <elias@example.com>",
                    "city": "Tel Aviv",
                    "has_extra": False,
                }
            )

    async def test_dto_endpoint_accepts_wrapped_payload_and_dto_instance(self) -> None:
        @Controller("users")
        class UsersController:
            @Endpoint("create")
            async def create(self, data: CreateUserDto) -> dict[str, object]:
                return data.to_dict(exclude_none=True)

        @Module(controllers=[UsersController])
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            wrapped = await stack.call(
                "users.create",
                data={
                    "name": "Ada",
                    "email": "ada@example.com",
                    "age": 30,
                    "password": "secure-password",
                },
            )
            expect(wrapped).ok()
            expect(wrapped.data["email"]).equal("ada@example.com")

            instance = CreateUserDto(
                name="Grace",
                email="grace@example.com",
                age=35,
                password="secure-password",
            )
            direct = await stack.call("users.create", data=instance)
            expect(direct).ok()
            expect(direct.data["name"]).equal("Grace")

    async def test_dto_validation_errors_return_400_with_clean_details(self) -> None:
        executed = False

        @Controller("users")
        class UsersController:
            @Endpoint("create")
            async def create(self, data: CreateUserDto) -> dict[str, object]:
                nonlocal executed
                executed = True
                return {"ok": True}

        @Module(controllers=[UsersController])
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            res = await stack.call(
                "users.create",
                name="   ",
                email="not-an-email",
                age=12,
                address={"city": "Berlin", "zip_code": "abc"},
            )
            expect(executed).is_false()
            expect(res).error("Validation failed", status=400, code="BAD_REQUEST")
            assert isinstance(res.details, list)
            fields = {item["field"]: item["message"] for item in res.details}
            expect(fields).contains("name")
            expect(fields).contains("email")
            expect(fields).contains("age")
            expect(fields).contains("password")
            expect(fields).contains("address.zip_code")
            expect(fields["email"]).equal("Invalid email address")
            expect(fields["name"]).equal("String must not be empty")

            # Model validator error
            res2 = await stack.call(
                "users.create",
                name="Elias",
                email="elias@example.com",
                age=25,
                password="my-elias-password",
            )
            expect(res2).error("Validation failed", status=400, code="BAD_REQUEST")
            assert isinstance(res2.details, list)
            expect(res2.details[0]["message"]).equal(
                "Password must not contain the user's name"
            )

    async def test_strict_dto_rejects_unknown_fields(self) -> None:
        @Controller("codes")
        class CodesController:
            @Endpoint("verify")
            async def verify(self, data: StrictDto) -> str:
                return data.code

        @Module(controllers=[CodesController])
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            res = await stack.call("codes.verify", code="ABC", extra_field=123)
            expect(res).error("Validation failed", status=400, code="BAD_REQUEST")
            assert isinstance(res.details, list)
            expect(res.details[0]["field"]).equal("extra_field")

    async def test_native_pydantic_dataclass_and_typed_primitives_work(self) -> None:
        @Controller("items")
        class ItemsController:
            @Endpoint("pydantic")
            async def pydantic_ep(self, payload: NativePydanticModel) -> dict[str, object]:
                return {"title": payload.title, "count": payload.count}

            @Endpoint("get")
            async def get(
                self,
                item_id: UUID,
                limit: PositiveInt = 5,
                active: bool = True,
                filter: FilterData | None = None,
            ) -> dict[str, object]:
                return {
                    "id": str(item_id),
                    "is_uuid": isinstance(item_id, UUID),
                    "limit": limit,
                    "active": active,
                    "filter_tag": filter.tag if filter else None,
                }

            @Endpoint("raw")
            async def raw(self, **kwargs) -> dict[str, object]:
                return kwargs

        @Module(controllers=[ItemsController])
        class AppModule:
            pass

        uid = "550e8400-e29b-41d4-a716-446655440000"
        async with TestStack(AppModule) as stack:
            # Native pydantic.BaseModel still works seamlessly
            r1 = await stack.call("items.pydantic", title="Book", count="3")
            expect(r1).ok({"title": "Book", "count": 3})

            # Typed primitive params coerce automatically
            r2 = await stack.call(
                "items.get",
                item_id=uid,
                limit="12",
                active="false",
                filter={"tag": "new", "limit": "20"},
            )
            expect(r2).ok(
                {
                    "id": uid,
                    "is_uuid": True,
                    "limit": 12,
                    "active": False,
                    "filter_tag": "new",
                }
            )

            # Invalid UUID + missing required param return 400
            r3 = await stack.call("items.get", item_id="not-a-uuid", limit=0)
            expect(r3).error("Validation failed", status=400, code="BAD_REQUEST")
            assert isinstance(r3.details, list)
            err_fields = {e["field"] for e in r3.details}
            expect(err_fields).equal({"item_id", "limit"})

            r4 = await stack.call("items.get")
            expect(r4).error("Validation failed", status=400, code="BAD_REQUEST")
            assert isinstance(r4.details, list)
            expect(r4.details[0]).equal({"field": "item_id", "message": "Field required"})

            # **kwargs passthrough stays untouched
            r5 = await stack.call("items.raw", anything=1, nested={"x": True})
            expect(r5).ok({"anything": 1, "nested": {"x": True}})

    async def test_request_scoped_controller_validates_dto(self) -> None:
        class PingDto(Dto):
            text: NonEmptyStr

        class RequestDep:
            pass

        @Controller("scoped")
        class ScopedController:
            def __init__(self, dep: RequestDep) -> None:
                self.dep = dep

            @Endpoint("ping")
            async def ping(self, data: PingDto) -> str:
                return f"pong:{data.text}"

        @Module(
            providers=[provide(RequestDep, use_class=RequestDep, scope=Scope.REQUEST)],
            controllers=[ScopedController],
        )
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            ok = await stack.call("scoped.ping", text="  hello  ")
            expect(ok).ok("pong:hello")

            bad = await stack.call("scoped.ping", text="   ")
            expect(bad).error("Validation failed", status=400, code="BAD_REQUEST")

    async def test_field_custom_error_string_and_exception(self) -> None:
        class ProfileDto(Dto):
            zip_code: str = Field(pattern=r"^\d{5}$", error="ZIP code must be 5 digits")

        class RegisterDto(Dto):
            email: Email = Field(error="Please enter a valid email")
            password: Secret = Field(
                min_length=8,
                error=UnprocessableEntityException("Password must be at least 8 characters"),
            )
            profile: ProfileDto | None = None

            @validator("email")
            def block_domains(cls, value: str) -> str:
                if value.endswith("@blocked.com"):
                    raise ForbiddenException("Email domain is blocked")
                return value

        # Ensure JSON schema generation still works with _FieldError metadata
        schema = RegisterDto.model_json_schema()
        expect(schema["properties"]).contains("password")

        @Controller("auth")
        class AuthController:
            @Endpoint("register")
            async def register(self, data: RegisterDto) -> dict[str, str]:
                return {"email": data.email}

        @Module(controllers=[AuthController])
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            # 1) Custom string error on top-level and nested field -> 400 BAD_REQUEST
            r1 = await stack.call(
                "auth.register",
                email="not-valid",
                password="long-enough-password",
                profile={"zip_code": "abc"},
            )
            expect(r1).error("Validation failed", status=400, code="BAD_REQUEST")
            assert isinstance(r1.details, list)
            by_field = {d["field"]: d["message"] for d in r1.details}
            expect(by_field["email"]).equal("Please enter a valid email")
            expect(by_field["profile.zip_code"]).equal("ZIP code must be 5 digits")

            # 2) Custom EventStackException on Field -> 422 UNPROCESSABLE_ENTITY
            r2 = await stack.call(
                "auth.register",
                email="elias@example.com",
                password="123",
            )
            expect(r2).error(
                "Password must be at least 8 characters",
                status=422,
                code="UNPROCESSABLE_ENTITY",
            )
            expect(r2.details).equal(
                [
                    {
                        "field": "password",
                        "message": "Password must be at least 8 characters",
                    }
                ]
            )

            # 3) EventStackException raised directly inside @validator -> 403 FORBIDDEN
            r3 = await stack.call(
                "auth.register",
                email="elias@blocked.com",
                password="long-enough-password",
            )
            expect(r3).error("Email domain is blocked", status=403, code="FORBIDDEN")


if __name__ == "__main__":
    unittest.main()


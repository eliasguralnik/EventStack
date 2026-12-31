import unittest

from eventstack import Module, Scope, provide
from eventstack.api import Controller, Endpoint
from eventstack.testing import TestStack, expect


class PasswordHasher:
    def hash(self, raw: str) -> str:
        return f"hashed:{raw}"


class AuthService:
    def __init__(self, hasher: PasswordHasher) -> None:
        self.hasher = hasher

    def verify(self, raw: str) -> str:
        return self.hasher.hash(raw)


class ModuleEncapsulationTests(unittest.IsolatedAsyncioTestCase):
    async def test_exported_provider_is_accessible_across_modules(self) -> None:
        @Module(
            providers=[PasswordHasher, AuthService],
            exports=[AuthService],
        )
        class AuthModule:
            pass

        class BillingService:
            def __init__(self, auth: AuthService) -> None:
                self.auth = auth

            def charge(self, token: str) -> str:
                return f"charged:{self.auth.verify(token)}"

        @Controller("billing")
        class BillingController:
            def __init__(self, billing: BillingService) -> None:
                self.billing = billing

            @Endpoint("charge")
            async def charge(self, token: str) -> str:
                return self.billing.charge(token)

        @Module(
            imports=[AuthModule],
            providers=[BillingService],
            controllers=[BillingController],
        )
        class BillingModule:
            pass

        stack = TestStack(BillingModule)
        res = await stack.call(BillingController.charge, token="abc")
        expect(res).ok("charged:hashed:abc")

    def test_private_provider_cannot_be_injected_by_other_module(self) -> None:
        @Module(
            providers=[PasswordHasher, AuthService],
            exports=[AuthService],
        )
        class AuthModule:
            pass

        class BillingService:
            def __init__(self, hasher: PasswordHasher) -> None:
                self.hasher = hasher

        @Module(
            imports=[AuthModule],
            providers=[BillingService],
        )
        class BillingModule:
            pass

        with expect.raises(
            ValueError,
            "BillingService (in BillingModule) cannot inject private provider "
            "PasswordHasher from AuthModule. Export it in AuthModule to share it.",
        ):
            TestStack(BillingModule).get(BillingService)

    def test_empty_exports_keeps_all_providers_private(self) -> None:
        class InternalHelper:
            pass

        @Module(providers=[InternalHelper], exports=[])
        class SecretModule:
            pass

        class ConsumerService:
            def __init__(self, helper: InternalHelper) -> None:
                self.helper = helper

        @Module(imports=[SecretModule], providers=[ConsumerService])
        class AppModule:
            pass

        with expect.raises(ValueError, "cannot inject private provider InternalHelper"):
            TestStack(AppModule).get(ConsumerService)

    def test_omitting_exports_keeps_all_providers_public(self) -> None:
        class SharedHelper:
            pass

        @Module(providers=[SharedHelper])
        class LegacyModule:
            pass

        class ConsumerService:
            def __init__(self, helper: SharedHelper) -> None:
                self.helper = helper

        @Module(imports=[LegacyModule], providers=[ConsumerService])
        class AppModule:
            pass

        consumer = TestStack(AppModule).get(ConsumerService)
        expect(consumer.helper).instance_of(SharedHelper)

    def test_private_request_scoped_provider_is_also_blocked(self) -> None:
        class InternalSession:
            pass

        @Module(
            providers=[provide(InternalSession, use_class=InternalSession, scope=Scope.REQUEST)],
            exports=[],
        )
        class DbModule:
            pass

        class LeakService:
            def __init__(self, session: InternalSession) -> None:
                self.session = session

        @Module(imports=[DbModule], providers=[LeakService])
        class AppModule:
            pass

        with expect.raises(ValueError, "cannot inject private provider InternalSession"):
            TestStack(AppModule).get(LeakService)

    def test_exporting_unknown_provider_raises_error(self) -> None:
        class NotRegistered:
            pass

        @Module(providers=[PasswordHasher], exports=[NotRegistered])
        class BadModule:
            pass

        with expect.raises(
            ValueError,
            "BadModule exports NotRegistered, which is not provided or imported by BadModule",
        ):
            TestStack(BadModule).get(PasswordHasher)

    def test_re_exporting_from_imported_module_works(self) -> None:
        @Module(providers=[PasswordHasher, AuthService], exports=[AuthService])
        class AuthModule:
            pass

        @Module(imports=[AuthModule], exports=[AuthService])
        class SharedModule:
            pass

        class OrdersService:
            def __init__(self, auth: AuthService) -> None:
                self.auth = auth

        @Module(imports=[SharedModule], providers=[OrdersService])
        class OrdersModule:
            pass

        service = TestStack(OrdersModule).get(OrdersService)
        expect(service.auth.verify("ok")).equal("hashed:ok")

    def test_missing_module_decorator_raises_clear_error(self) -> None:
        class NotAModule:
            pass

        @Module(imports=[NotAModule])
        class AppModule:
            pass

        with expect.raises(ValueError, "NotAModule is missing @Module"):
            TestStack(AppModule).get(NotAModule)

    def test_non_global_exported_provider_requires_import(self) -> None:
        @Module(providers=[PasswordHasher, AuthService], exports=[AuthService])
        class AuthModule:
            pass

        class BillingService:
            def __init__(self, auth: AuthService) -> None:
                self.auth = auth

        @Module(providers=[BillingService])
        class BillingModule:
            pass

        @Module(imports=[AuthModule, BillingModule])
        class AppModule:
            pass

        with expect.raises(
            ValueError,
            "BillingService (in BillingModule) cannot inject AuthService from AuthModule. "
            "Import AuthModule in BillingModule or mark AuthModule with global_=True.",
        ):
            TestStack(AppModule).get(BillingService)

    def test_global_module_exports_are_available_everywhere_while_privates_stay_hidden(self) -> None:
        @Module(
            providers=[PasswordHasher, AuthService],
            exports=[AuthService],
            global_=True,
        )
        class GlobalAuthModule:
            pass

        class BillingService:
            def __init__(self, auth: AuthService) -> None:
                self.auth = auth

        @Module(providers=[BillingService])
        class BillingModule:
            pass

        @Module(imports=[GlobalAuthModule, BillingModule])
        class AppModule:
            pass

        billing = TestStack(AppModule).get(BillingService)
        expect(billing.auth.verify("secret")).equal("hashed:secret")

        # Private provider in global module still stays private
        class SneakyService:
            def __init__(self, hasher: PasswordHasher) -> None:
                self.hasher = hasher

        @Module(providers=[SneakyService])
        class SneakyModule:
            pass

        @Module(imports=[GlobalAuthModule, SneakyModule])
        class BadAppModule:
            pass

        with expect.raises(ValueError, "cannot inject private provider PasswordHasher"):
            TestStack(BadAppModule).get(SneakyService)

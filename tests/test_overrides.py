import unittest
from unittest.mock import AsyncMock, MagicMock

from eventstack import Container, EventStack, EventStackConfig, Events, Module, Publisher
from eventstack.api import ApiRequest, Controller, Dispatcher, Endpoint
from eventstack.lifecycle import OnStartup


class EmailService:
    created = 0
    started = 0

    def __init__(self) -> None:
        type(self).created += 1

    @OnStartup()
    async def connect(self) -> None:
        type(self).started += 1

    async def send(self, to: str, text: str) -> str:
        return f"real:{to}:{text}"


class UsersService:
    def __init__(self, email: EmailService) -> None:
        self.email = email

    async def welcome(self, name: str) -> str:
        return await self.email.send(f"{name}@example.com", "Welcome")


@Controller("users")
class UsersController:
    def __init__(self, service: UsersService) -> None:
        self.service = service

    @Endpoint("welcome")
    async def welcome(self, name: str) -> str:
        return await self.service.welcome(name)


@Module(providers=[EmailService, UsersService], controllers=[UsersController])
class AppModule:
    pass


class OverrideTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        EmailService.created = 0
        EmailService.started = 0

    async def test_instance_override_skips_original_init_and_lifecycle(self) -> None:
        class FakeEmail:
            def __init__(self) -> None:
                self.sent: list[tuple[str, str]] = []

            async def send(self, to: str, text: str) -> str:
                self.sent.append((to, text))
                return "fake-ok"

        fake = FakeEmail()
        app = EventStack(AppModule, EventStackConfig(), overrides={EmailService: fake})

        async with app.lifespan():
            dispatcher = app.container.resolve(Dispatcher)
            response = await dispatcher.dispatch(
                ApiRequest(id="1", action="users.welcome", data={"name": "Elias"})
            )

        self.assertTrue(response.success)
        self.assertEqual(response.data, "fake-ok")
        self.assertEqual(fake.sent, [("Elias@example.com", "Welcome")])
        self.assertEqual(EmailService.created, 0)
        self.assertEqual(EmailService.started, 0)

    async def test_class_override_resolves_its_own_dependencies(self) -> None:
        class EventAwareEmail:
            def __init__(self, events: Events) -> None:
                self.events = events

            async def send(self, to: str, text: str) -> str:
                return f"class-override:{isinstance(self.events, Events)}:{to}"

        app = EventStack(
            AppModule,
            EventStackConfig(),
            overrides={EmailService: EventAwareEmail},
        )
        service = app.container.resolve(UsersService)
        result = await service.welcome("Ada")

        self.assertEqual(result, "class-override:True:Ada@example.com")
        self.assertEqual(EmailService.created, 0)

    async def test_async_and_magic_mock_overrides_work_safely(self) -> None:
        mock_email = MagicMock()
        mock_email.send = AsyncMock(return_value="mocked")

        app = EventStack(
            AppModule,
            EventStackConfig(),
            overrides={EmailService: mock_email},
        )
        async with app.lifespan():
            service = app.container.resolve(UsersService)
            result = await service.welcome("Elias")

        self.assertEqual(result, "mocked")
        mock_email.send.assert_awaited_once_with("Elias@example.com", "Welcome")

    async def test_override_framework_service(self) -> None:
        class Notifier:
            def __init__(self, publisher: Publisher) -> None:
                self.publisher = publisher

        @Module(providers=[Notifier])
        class NotifyModule:
            pass

        fake_publisher = AsyncMock()
        app = EventStack(
            NotifyModule,
            EventStackConfig(),
            overrides={Publisher: fake_publisher},
        )
        notifier = app.container.resolve(Notifier)
        self.assertIs(notifier.publisher, fake_publisher)

    def test_unknown_override_raises_error(self) -> None:
        class UnregisteredService:
            pass

        with self.assertRaisesRegex(ValueError, "Cannot override unregistered provider: UnregisteredService"):
            EventStack(
                AppModule,
                EventStackConfig(),
                overrides={UnregisteredService: object()},
            )

    def test_standalone_container_override_replaces_cached_instance(self) -> None:
        class Counter:
            pass

        container = Container()
        container.register_provider(Counter)
        original = container.resolve(Counter)

        replacement = object()
        container.override(Counter, replacement)
        self.assertIs(container.resolve(Counter), replacement)
        self.assertIsNot(container.resolve(Counter), original)

    def test_override_requires_type_token(self) -> None:
        container = Container()
        with self.assertRaises(TypeError):
            container.override("not-a-type", object())  # type: ignore[arg-type]

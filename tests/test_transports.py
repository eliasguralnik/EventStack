import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from pydantic import ValidationError

from eventstack import EventStack, EventStackConfig, Module, MQTT, Subscribe, WebSocket
from eventstack.api import Controller


@Controller("demo")
class Demo:
    @Subscribe("all")
    async def hello(self, name: str):
        return name

    @Subscribe("private", broker="a")
    async def private(self):
        pass


@Module(controllers=[Demo])
class Root:
    pass


class TransportTests(unittest.IsolatedAsyncioTestCase):
    def test_invalid(self):
        for args in ({"prot": 1}, {"port": "1"}, {"port": 0}, {"host": " "},
                     {"port": 65536}, {"tls": "yes"}, {"password": "test"}):
            with self.subTest(args=args), self.assertRaises(ValidationError):
                MQTT(**args)
        with self.assertRaises(ValidationError):
            EventStackConfig(transports={"a": WebSocket(), "b": WebSocket()})
        with self.assertRaisesRegex(ValueError, "No broker configured"):
            EventStack(Root, EventStackConfig())

    def test_default_selection(self):
        transports = {"a": MQTT(), "b": MQTT(port=1884), "ws": WebSocket()}
        with self.assertRaisesRegex(ValueError, "default_broker"):
            EventStack(Root, EventStackConfig(transports=transports))
        for invalid in ("ws", "missing"):
            with self.assertRaisesRegex(ValidationError, "default_broker"):
                EventStackConfig(transports=transports, default_broker=invalid)
        app = EventStack(Root, EventStackConfig(transports=transports, default_broker="b"))
        self.assertEqual([r[0] for r in app.subscriptions["b"]], ["all"])
        self.assertEqual([r[0] for r in app.subscriptions["a"]], ["private"])
        app = EventStack(Root, EventStackConfig(transports={"a": MQTT(), "ws": WebSocket()}))
        self.assertEqual(len(app.subscriptions["a"]), 2)

    def test_routing(self):
        for count in (1, 2, 5):
            config = EventStackConfig(default_broker="a", transports={
                key: MQTT(port=1883+i) for i, key in enumerate("abcde"[:count])
            })
            app = EventStack(Root, config)
            for key, routes in app.subscriptions.items():
                self.assertEqual(len(routes), 2 if key == "a" else 0)

    async def test_cleanup_on_failure(self):
        config = EventStackConfig(default_broker="a", transports={"a": MQTT(), "b": MQTT(port=1884)})
        with patch.object(MQTT, "client") as factory:
            first, second = MagicMock(), MagicMock()
            factory.side_effect = [first, second]
            for client in (first, second):
                client.start = AsyncMock()
                client.stop = AsyncMock()
            second.start.side_effect = OSError()
            with self.assertRaises(OSError):
                async with EventStack(Root, config).lifespan():
                    self.fail()
            first.stop.assert_awaited_once()
            second.stop.assert_awaited_once()

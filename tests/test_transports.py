import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from pydantic import ValidationError

from eventstack import EventStack, EventStackConfig, HTTP, Module, MQTT, Subscribe, WebSocket
from eventstack.api import ApiRequest, Controller, Dispatcher, Endpoint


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

    async def test_endpoint_transport_filtering(self):
        @Controller("devices")
        class Devices:
            @Endpoint("any")
            async def any_transport(self):
                return "any"

            @Endpoint("http_only", transport="http")
            async def http_only(self):
                return "http"

            @Endpoint("ws_only", transport=WebSocket)
            async def ws_only(self):
                return "ws"

        @Module(controllers=[Devices])
        class Root:
            pass

        dispatcher = EventStack(Root, EventStackConfig()).container.resolve(Dispatcher)

        # Unrestricted endpoint works on all transports
        self.assertTrue((await dispatcher.dispatch(ApiRequest(id="1", action="devices.any"), transport="http", transport_type=HTTP)).success)
        self.assertTrue((await dispatcher.dispatch(ApiRequest(id="2", action="devices.any"), transport="ws", transport_type=WebSocket)).success)

        # Name-restricted endpoint ("http")
        res_ok = await dispatcher.dispatch(ApiRequest(id="3", action="devices.http_only"), transport="http", transport_type=HTTP)
        res_blocked = await dispatcher.dispatch(ApiRequest(id="4", action="devices.http_only"), transport="ws", transport_type=WebSocket)
        self.assertTrue(res_ok.success)
        self.assertEqual(res_ok.data, "http")
        self.assertFalse(res_blocked.success)
        self.assertEqual(res_blocked.error, "Endpoint not found")

        # Type-restricted endpoint (WebSocket)
        res_ws = await dispatcher.dispatch(ApiRequest(id="5", action="devices.ws_only"), transport="live_ws", transport_type=WebSocket)
        res_http = await dispatcher.dispatch(ApiRequest(id="6", action="devices.ws_only"), transport="http", transport_type=HTTP)
        self.assertTrue(res_ws.success)
        self.assertEqual(res_ws.data, "ws")
        self.assertFalse(res_http.success)
        self.assertEqual(res_http.error, "Endpoint not found")

        with self.assertRaises(ValueError):
            Endpoint("bad", transport="  ")

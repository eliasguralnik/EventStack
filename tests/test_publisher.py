import asyncio
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from eventstack import EventStack, EventStackConfig, Module, MQTT, Publish, Publisher, Subscribe
from eventstack.api import ApiRequest, Controller, Dispatcher, Endpoint
from eventstack.lifecycle import Interval, OnShutdown, OnStartup


class Service:
    def __init__(self, publisher: Publisher):
        self.publisher = publisher

    @Publish("direct")
    async def direct(self, value):
        if value == "error":
            raise ValueError("failure")
        return value

    @OnStartup()
    @Publish("started")
    async def start(self):
        return True

    @Publish("stopped")
    @OnShutdown()
    async def stop(self):
        return False

    @Interval(60, immediate=True)
    @Publish("ticks")
    async def tick(self):
        return 0


@Controller("test")
class Demo:
    @Endpoint("send")
    @Publish("output")
    @Subscribe("input")
    async def send(self, value: int):
        return {"value": value}


@Module(providers=[Service], controllers=[Demo])
class Root:
    pass


@Module()
class Empty:
    pass


def client():
    mock = MagicMock()
    mock.start = AsyncMock()
    mock.stop = AsyncMock()
    mock.publish = AsyncMock()
    return mock


class PublishingTests(unittest.IsolatedAsyncioTestCase):
    async def test_publish(self):
        broker = client()
        handlers = {}
        broker.subscriber.side_effect = lambda topic: lambda fn: handlers.setdefault(topic, fn)
        app = EventStack(Root, EventStackConfig(transports={"one": MQTT()}))
        service = app.container.resolve(Service)
        self.assertIs(service.publisher, app.publisher)
        with self.assertRaises(RuntimeError):
            await app.publisher.publish("topic", {})
        with patch.object(MQTT, "client", return_value=broker):
            async with app.lifespan():
                await asyncio.sleep(0)
                broker.publish.assert_any_await(True, "started")
                broker.publish.assert_any_await(0, "ticks")
                await service.publisher.publish("dynamic", {"id": 1})
                broker.publish.assert_awaited_with({"id": 1}, "dynamic")
                self.assertEqual(await service.direct(42), 42)
                broker.publish.assert_awaited_with(42, "direct")
                broker.publish.reset_mock()
                await service.direct(None)
                with self.assertRaises(ValueError):
                    await service.direct("error")
                broker.publish.assert_not_awaited()
                await handlers["input"]({"value": 2})
                broker.publish.assert_awaited_once_with({"value": 2}, "output")
                result = await app.container.resolve(Dispatcher).dispatch(
                    ApiRequest(id="1", action="test.send", data={"value": 3})
                )
                self.assertEqual(result.data, {"value": 3})
                broker.publish.assert_awaited_with({"value": 3}, "output")
                broker.publish.side_effect = OSError("offline")
                with self.assertRaises(OSError):
                    await service.direct(1)
                broker.publish.side_effect = None
        broker.publish.assert_awaited_with(False, "stopped")
        with self.assertRaises(RuntimeError):
            await service.publisher.publish("direct", 1)

    async def test_routing(self):
        config = EventStackConfig(transports={"a": MQTT(), "b": MQTT(port=1884)})
        with self.assertRaisesRegex(ValueError, "default_broker"):
            EventStack(Root, config)
        app = EventStack(Empty, config)
        first, second = client(), client()
        with patch.object(MQTT, "client", side_effect=[first, second]):
            async with app.lifespan():
                await app.publisher.publish("one", 1, broker="a")
                first.publish.assert_awaited_once_with(1, "one")
                second.publish.assert_not_awaited()
                await app.publisher.publish("two", 2, broker=MQTT)
                for target in (first, second):
                    target.publish.assert_awaited_with(2, "two")
                with self.assertRaises(ValueError):
                    await app.publisher.publish("one", 1, broker="missing")

    async def test_default_publish(self):
        config = EventStackConfig(default_broker="b", transports={"a": MQTT(), "b": MQTT(port=1884)})
        app = EventStack(Root, config)
        first, second = client(), client()
        with patch.object(MQTT, "client", side_effect=[first, second]):
            async with app.lifespan():
                await app.publisher.publish("manual", 1)
                second.publish.assert_awaited_with(1, "manual")
                await app.container.resolve(Service).direct(2)
                second.publish.assert_awaited_with(2, "direct")
                first.publish.assert_not_awaited()
                await app.publisher.publish("override", 3, broker="a")
                first.publish.assert_awaited_once_with(3, "override")

    async def test_bridge(self):
        @Controller("bridge")
        class Bridge:
            @Subscribe("event")
            @Publish("event", broker="b")
            async def forward(self, value: int):
                return {"value": value}

        @Module(controllers=[Bridge])
        class BridgeRoot:
            pass

        app = EventStack(BridgeRoot, EventStackConfig(default_broker="a", transports={"a": MQTT(), "b": MQTT(port=1884)}))
        first, second = client(), client()
        handlers = {}
        first.subscriber.side_effect = lambda topic: lambda fn: handlers.setdefault(topic, fn)
        with patch.object(MQTT, "client", side_effect=[first, second]):
            async with app.lifespan():
                await handlers["event"]({"value": 7})
                first.publish.assert_not_awaited()
                second.publish.assert_awaited_once_with({"value": 7}, "event")

    def test_reject_loop(self):
        @Controller("loop")
        class Loop:
            @Subscribe("same")
            @Publish("same")
            async def send(self):
                return True

        @Module(controllers=[Loop])
        class LoopRoot:
            pass

        with self.assertRaisesRegex(ValueError, "own topic"):
            EventStack(LoopRoot, EventStackConfig(transports={"a": MQTT()}))

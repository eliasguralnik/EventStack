import asyncio
import importlib
import json
import socket
import unittest
from importlib.util import find_spec

from eventstack import (
    EventStack, EventStackConfig, Events, GRPC, HTTP, Kafka, Module,
    MQTT, NATS, RabbitMQ, Redis, Subscribe, WebSocket,
)
from eventstack.api import Controller, Endpoint
from eventstack.application import bind


@Controller("users")
class ApiUsers:
    @Endpoint("hello")
    async def hello(self, name: str):
        return f"Hello, {name}!"


@Module(controllers=[ApiUsers])
class ApiRoot:
    pass


@Controller("users")
class Users:
    @Endpoint("hello")
    @Subscribe("hello", reply="result")
    async def hello(self, name: str):
        return f"Hello, {name}!"


@Module(controllers=[Users])
class Root:
    pass


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


request = {"id": "1", "action": "users.hello", "data": {"name": "Ada"}}


class Integrations(unittest.IsolatedAsyncioTestCase):
    def test_named_and_typed(self):
        @Controller("mixed")
        class Mixed:
            @Subscribe("hello", broker="jobs")
            @Subscribe("users/hello", broker=MQTT)
            async def hello(self):
                pass

        @Module(controllers=[Mixed])
        class MixedRoot:
            pass

        app = EventStack(MixedRoot, EventStackConfig(transports={
            "jobs": Kafka(), "a": MQTT(), "b": MQTT(), "other": Redis(),
        }))
        self.assertEqual({k: [r[0] for r in v] for k, v in app.subscriptions.items()},
                         {"jobs": ["hello"], "a": ["users/hello"], "b": ["users/hello"], "other": []})
        with self.assertRaises(ValueError):
            EventStackConfig(transports={"oops": {"port": 1883}})
        with self.assertRaises(ValueError):
            Redis(url="amqp://localhost")

    def test_mixed(self):
        with self.assertRaisesRegex(ValueError, "Specify broker"):
            EventStack(Root, EventStackConfig(transports={"a": MQTT(), "b": Redis()}))
        with self.assertRaises(ValueError):
            EventStackConfig(transports={"ws": WebSocket(), "http": HTTP(port=8765)})

    @unittest.skipUnless(find_spec("aiohttp"), "requires http")
    async def test_http_sse(self):
        from aiohttp import ClientSession
        port = free_port()
        app = EventStack(ApiRoot, EventStackConfig(transports={"api": HTTP(port=port, sse=True)}))
        async with app.lifespan(), ClientSession(base_url=f"http://127.0.0.1:{port}") as client:
            async with client.post("/rpc", json=request) as response:
                self.assertEqual((await response.json())["data"], "Hello, Ada!")
            async with client.post("/rpc", json={}) as response:
                self.assertEqual(response.status, 400)
            async with client.get("/events") as stream:
                await app.container.resolve(Events).emit({"ok": True})
                self.assertEqual(await asyncio.wait_for(stream.content.readline(), 2), b'data: {"ok": true}\n')

    @unittest.skipUnless(find_spec("grpc"), "requires grpc")
    async def test_grpc(self):
        import grpc
        port = free_port()
        app = EventStack(ApiRoot, EventStackConfig(transports={"rpc": GRPC(port=port)}))
        async with app.lifespan(), grpc.aio.insecure_channel(f"127.0.0.1:{port}") as channel:
            call = channel.unary_unary("/eventstack.Dispatcher/Call")
            reply = await call(json.dumps(request).encode(), timeout=3)
            self.assertEqual(json.loads(reply)["data"], "Hello, Ada!")

    async def test_brokers(self):
        for settings, mod, prefix, driver in [
            (Kafka(), "kafka", "Kafka", "aiokafka"),
            (RabbitMQ(), "rabbit", "Rabbit", "aio_pika"),
            (Redis(), "redis", "Redis", "redis"),
            (NATS(), "nats", "Nats", "nats"),
        ]:
            with self.subTest(mod=mod):
                if not find_spec(driver):
                    self.skipTest(driver)
                test = getattr(importlib.import_module("faststream." + mod), "Test" + prefix + "Broker")
                app = EventStack(Root, EventStackConfig(transports={"a": settings}))
                client = settings.client()
                bind(settings, client, *app.subscriptions["a"][0])
                results = []

                @client.subscriber("result")
                async def receive(payload: dict):
                    results.append(payload)

                async with test(client):
                    await client.publish({"name": "Ada"}, "hello")
                    self.assertEqual(results, [{"data": "Hello, Ada!"}])

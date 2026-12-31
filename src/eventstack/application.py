import asyncio
import inspect
import logging
import os
import signal
import threading
from contextlib import AsyncExitStack, asynccontextmanager
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator, validate_call

from .api import Dispatcher, WebSocketServer
from .container import Container
from .servers import Events
from .publisher import Publisher
from .environment import EnvironmentSettings
from .lifecycle import LifecycleManager
from .module_loader import register_modules


class Settings(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, hide_input_in_errors=True)


Port = Annotated[int, Field(ge=1, le=65535)]
Name = Annotated[str, Field(pattern=r"^\S+$")]


Host = Annotated[str, Field(pattern=r"^[^\s/@?#:]+$")]


class Server(EnvironmentSettings):
    host: Host = "127.0.0.1"


class HTTP(Server):
    port: Port = 8000
    sse: bool = False

    @asynccontextmanager
    async def open(self, app, name):
        from .servers import http_server
        async with http_server(self, app.container) as runner:
            yield runner


class GRPC(Server):
    port: Port = 50051

    @asynccontextmanager
    async def open(self, app, name):
        from .servers import grpc_server
        async with grpc_server(self, app.container) as server:
            yield server


class WebSocket(Server):
    port: Port = 8765

    @asynccontextmanager
    async def open(self, app, name):
        server = WebSocketServer(app.container.resolve(Dispatcher))
        await server.start(self.host, self.port)
        try:
            yield server
        finally:
            await server.stop()


def Subscribe(topic: str, *, reply: str | None = None, broker: "str | type[Broker] | None" = None):
    """Use the default or sole broker, a named broker, or all brokers of a type."""
    if not topic or reply == topic:
        raise ValueError("Provide a topic and use a different reply topic")

    def decorate(method):
        if not inspect.iscoroutinefunction(method):
            raise TypeError("Subscription handlers must be async")
        routes = getattr(method, "__subscriptions__", ())
        method.__subscriptions__ = (*routes, (topic, reply, broker))
        return method
    return decorate


def bind(settings, client, topic, reply, method):
    handler = validate_call(method, config=ConfigDict(strict=True))

    @settings.subscriber(client, topic)
    async def receive(payload: dict):
        result = await handler(**payload)
        if reply:
            await client.publish({"data": result}, reply)


class Broker(EnvironmentSettings):
    def subscriber(self, client, topic):
        return client.subscriber(topic)

    @asynccontextmanager
    async def open(self, app, name):
        client = self.client()
        for topic, reply, method in app.subscriptions[name]:
            bind(self, client, topic, reply, method)
        try:
            await client.start()
            app.publisher._clients[name] = client
            try:
                yield client
            finally:
                app.publisher._clients.pop(name, None)
        finally:
            await client.stop()


class Kafka(Broker):
    bootstrap_servers: list[Name] = Field(default_factory=lambda: ["localhost:9092"], min_length=1)
    group_id: Name | None = None

    def client(self):
        from faststream.kafka import KafkaBroker
        return KafkaBroker(self.bootstrap_servers)

    def subscriber(self, client, topic):
        return client.subscriber(topic, group_id=self.group_id)


class URLBroker(Broker):
    @model_validator(mode="after")
    def validate_url(self):
        from urllib.parse import urlsplit
        url = urlsplit(self.url.get_secret_value())
        schemes = ("amqp", "amqps") if isinstance(self, RabbitMQ) else ("redis", "rediss")
        if url.scheme not in schemes or not url.hostname or url.port == 0:
            raise ValueError(f"Expected a valid {schemes[0]} URL")
        return self


class RabbitMQ(URLBroker):
    url: SecretStr = Field(default=SecretStr("amqp://guest:guest@localhost:5672/"), repr=False)

    def client(self):
        from faststream.rabbit import RabbitBroker
        return RabbitBroker(self.url.get_secret_value())


class Redis(URLBroker):
    url: SecretStr = Field(default=SecretStr("redis://localhost:6379"), repr=False)

    def client(self):
        from faststream.redis import RedisBroker
        return RedisBroker(self.url.get_secret_value())


class NATS(Broker):
    servers: list[Name] = Field(default_factory=lambda: ["nats://localhost:4222"], min_length=1, repr=False)

    def client(self):
        from faststream.nats import NatsBroker
        return NatsBroker(self.servers)


class MQTT(Broker):
    host: Host = "localhost"
    port: Port = 1883
    username: Name | None = None
    password: SecretStr | None = None
    client_id: str = ""
    keepalive: int = Field(default=60, ge=0, le=65535)
    tls: bool = False

    @model_validator(mode="after")
    def check_credentials(self):
        if self.password is not None and self.username is None:
            raise ValueError("MQTT password requires username")
        return self

    def client(self):
        from faststream.mqtt import MQTTBroker
        from faststream.security import SASLPlaintext

        security = None
        if self.username:
            security = SASLPlaintext(
                username=self.username,
                password=self.password.get_secret_value() if self.password else "",
                use_ssl=self.tls,
            )
        scheme = "mqtts" if self.tls else "mqtt"
        return MQTTBroker(
            f"{scheme}://{self.host}:{self.port}",
            security=security, client_id=self.client_id, keepalive=self.keepalive,
        )

Transport = MQTT | Kafka | RabbitMQ | NATS | Redis | HTTP | WebSocket | GRPC


class EventStackConfig(Settings):
    default_broker: Name | None = None
    transports: dict[Name, Transport] = Field(default_factory=dict)

    @field_validator("transports", mode="before")
    @classmethod
    def require_typed_settings(cls, entries):
        if isinstance(entries, dict):
            for name, item in entries.items():
                if not isinstance(item, Transport):
                    raise ValueError(f"{name}: construct a typed transport such as MQTT()")
        return entries

    @model_validator(mode="after")
    def check_transports(self):
        if self.default_broker is not None and not isinstance(
            self.transports.get(self.default_broker), Broker
        ):
            raise ValueError(f"default_broker must name a configured broker: {self.default_broker}")
        listeners = set()
        for name, transport in self.transports.items():
            if isinstance(transport, Server):
                address = (transport.host, transport.port)
                if address in listeners:
                    raise ValueError(f"Duplicate listener address for {name}")
                listeners.add(address)
        return self


class EventStack:
    def __init__(self, root: type, config: EventStackConfig):
        self.container = Container()
        self.container.register_instance(Events, Events())
        self.transports = dict(config.transports)
        self.subscriptions = {
            name: [] for name, t in self.transports.items() if isinstance(t, Broker)
        }
        self.publisher = Publisher(
            {k: self.transports[k] for k in self.subscriptions},
            default_broker=config.default_broker,
        )
        self.container.register_instance(Publisher, self.publisher)
        register_modules(root, self.container, on_controller=self._bind,
                         on_instance=self.publisher._bind)

    def _bind(self, controller):
        for _, method in inspect.getmembers(controller, inspect.ismethod):
            for topic, reply, broker in getattr(method, "__subscriptions__", ()):
                for name in self.publisher._targets(broker, subscription=True):
                    routes = self.subscriptions[name]
                    if any(route[0] == topic for route in routes):
                        raise ValueError(f"Duplicate topic {topic} on {name}")
                    routes.append((topic, reply, method))

    @asynccontextmanager
    async def lifespan(self):
        lifecycle = self.container.resolve(LifecycleManager)
        async with AsyncExitStack() as stack:
            for name, transport in self.transports.items():
                logging.getLogger(__name__).debug("Starting %s (%s)", name, type(transport).__name__)
                try:
                    await stack.enter_async_context(transport.open(self, name))
                except ImportError as exc:
                    extra = {RabbitMQ: "rabbit", WebSocket: "websocket"}.get(type(transport), type(transport).__name__.lower())
                    raise RuntimeError(f"Cannot load {name}. Run eventstack add {extra}") from exc
            stack.push_async_callback(lifecycle.shutdown)
            await lifecycle.startup()
            yield self

    async def serve(self):
        async with self.lifespan():
            print("EventStack ready:", ", ".join(self.transports), flush=True)
            if os.name == "nt":
                # Let Python process console signals even with no active sockets.
                while True:
                    await asyncio.sleep(0.5)
            else:
                await asyncio.Event().wait()

    def run(self):
        dev = os.environ.pop("_EVENTSTACK_DEV", None) == "1"
        if dev:
            logging.basicConfig(format="[%(name)s] %(levelname)s %(message)s")
            logging.getLogger("eventstack").setLevel(logging.DEBUG)
        with asyncio.Runner() as runner:
            loop = runner.get_loop()
            task = loop.create_task(self.serve())
            stopping = False

            def stop(*_):
                nonlocal stopping
                if not stopping:
                    stopping = True
                    loop.call_soon_threadsafe(task.cancel)

            def watch_parent():
                try:
                    os.read(0, 1)
                finally:
                    if not loop.is_closed():
                        stop()

            signals = {}
            if threading.current_thread() is threading.main_thread():
                for sig in (signal.SIGINT, signal.SIGTERM):
                    signals[sig] = signal.signal(sig, stop)
            if dev:
                threading.Thread(target=watch_parent, daemon=True).start()

            async def wait():
                await task

            try:
                runner.run(wait())
            except asyncio.CancelledError:
                if not stopping:
                    raise
            finally:
                for sig, handler in signals.items():
                    signal.signal(sig, handler)

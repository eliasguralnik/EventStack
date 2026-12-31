"""EventStack application runtime and lifecycle orchestration."""
import asyncio
import inspect
import logging
import os
import signal
import threading
from contextlib import AsyncExitStack, asynccontextmanager
from functools import wraps
from typing import Any

from .config import EventStackConfig
from .core import Container, register_modules
from .lifecycle import LifecycleManager
from .messaging import Publisher
from .transports import Broker, Events, RabbitMQ, WebSocket


class EventStack:
    def __init__(
        self,
        root: type,
        config: EventStackConfig,
        *,
        overrides: dict[type, Any] | None = None,
    ):
        self.container = Container()
        for token, replacement in (overrides or {}).items():
            self.container.override(token, replacement)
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
        register_modules(
            root,
            self.container,
            on_controller=self._bind,
            on_scoped_controller=self._bind_scoped,
            on_instance=self.publisher._bind,
        )

    @classmethod
    def test(cls, root: type, config: EventStackConfig | None = None):
        from .testing import TestStack
        return TestStack(root, config)

    def _bind(self, controller):
        for _, method in inspect.getmembers(controller, inspect.ismethod):
            for topic, reply, broker in getattr(method, "__subscriptions__", ()):
                for name in self.publisher._targets(broker, subscription=True):
                    routes = self.subscriptions[name]
                    if any(route[0] == topic for route in routes):
                        raise ValueError(f"Duplicate topic {topic} on {name}")
                    routes.append((topic, reply, method))

    def _bind_scoped(self, controller_cls):
        for method_name, func in inspect.getmembers(controller_cls, inspect.isfunction):
            subscriptions = getattr(func, "__subscriptions__", ())
            if not subscriptions:
                continue

            sig = inspect.signature(func)
            params = list(sig.parameters.values())[1:]

            def _make_handler(name: str, raw_func, clean_sig):
                @wraps(raw_func)
                async def handler(**kwargs):
                    async with self.container.scope():
                        instance = self.container.resolve(controller_cls)
                        self.publisher._bind(instance)
                        return await getattr(instance, name)(**kwargs)

                handler.__signature__ = clean_sig
                return handler

            bound = _make_handler(method_name, func, sig.replace(parameters=params))
            for topic, reply, broker in subscriptions:
                for target_name in self.publisher._targets(broker, subscription=True):
                    routes = self.subscriptions[target_name]
                    if any(route[0] == topic for route in routes):
                        raise ValueError(f"Duplicate topic {topic} on {target_name}")
                    routes.append((topic, reply, bound))

    @asynccontextmanager
    async def lifespan(self):
        lifecycle = self.container.resolve(LifecycleManager)
        async with AsyncExitStack() as stack:
            for name, transport in self.transports.items():
                logging.getLogger(__name__).debug("Starting %s (%s)", name, type(transport).__name__)
                try:
                    await stack.enter_async_context(transport.open(self, name))
                except ImportError as exc:
                    extra = {RabbitMQ: "rabbit", WebSocket: "websocket"}.get(
                        type(transport), type(transport).__name__.lower()
                    )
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

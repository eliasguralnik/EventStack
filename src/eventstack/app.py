"""EventStack application runtime and lifecycle orchestration."""
import asyncio
import importlib.metadata
import inspect
import logging
import os
import signal
import sys
import threading
import time
from contextlib import AsyncExitStack, asynccontextmanager
from functools import wraps
from typing import Any

from .config import EventStackConfig
from .core import Container, register_modules
from .environment import stage as runtime_stage
from .exceptions import ExceptionRegistry
from .guards import GuardRegistry, RequestContext, get_request_context
from .lifecycle import LifecycleManager
from .logger import Logger
from .logger.formatters import should_use_colors, supports_unicode
from .messaging import Publisher
from .messaging.subscriber import SubscriptionRoute
from .metrics import Metrics
from .middleware import MiddlewareRegistry
from .throttle import ThrottleRegistry
from .transports import Broker, Events, RabbitMQ, Server, WebSocket, WebSocketHub


def _package_version() -> str:
    try:
        return importlib.metadata.version("eventstack")
    except importlib.metadata.PackageNotFoundError:
        return "0.8.3"


def _banner_allowed(config_logging: Any) -> bool:
    if runtime_stage.has(runtime_stage.TEST):
        return False
    if config_logging is not None and config_logging.format == "json":
        return False
    return True


def _print_startup_header(config_logging: Any) -> None:
    if not _banner_allowed(config_logging):
        return
    use_colors = should_use_colors(config_logging.colors if config_logging else None, sys.stdout)
    stages = ", ".join(sorted(runtime_stage.get())).upper() or "NONE"
    level_name = logging.getLevelName(Logger._target_level())
    version = _package_version()
    if use_colors:
        print(
            f"\n  \033[1mEventStack\033[0m  \033[2mv{version}\033[0m"
            f"                     \033[36m{stages}\033[0m  \033[2mlevel={level_name}\033[0m\n",
            flush=True,
        )
    else:
        print(f"\n  EventStack  v{version}                     {stages}  level={level_name}\n", flush=True)


def _print_ready(ready_ms: int, config_logging: Any) -> None:
    if not _banner_allowed(config_logging):
        return
    use_colors = should_use_colors(config_logging.colors if config_logging else None, sys.stdout)
    check = "✓" if supports_unicode(sys.stdout) else "OK"
    if use_colors:
        print(f"\n  \033[32m{check}\033[0m Application ready in {ready_ms}ms\n", flush=True)
    else:
        print(f"\n  {check} Application ready in {ready_ms}ms\n", flush=True)


class EventStack:
    def __init__(
        self,
        root: type,
        config: EventStackConfig,
        *,
        overrides: dict[type, Any] | None = None,
    ):
        if config.logging is not None:
            Logger.configure(config.logging)
        self._logging_config = config.logging
        self._ready_ms = 0
        self.container = Container()
        for token, replacement in (overrides or {}).items():
            self.container.override(token, replacement)
        self.container.register_instance(ExceptionRegistry, ExceptionRegistry(config.exceptions))
        self.container.register_instance(GuardRegistry, GuardRegistry(config.guards))
        self.container.register_instance(MiddlewareRegistry, MiddlewareRegistry(config.middleware))
        self.container.register_instance(
            ThrottleRegistry,
            ThrottleRegistry(config.throttle.to_rule() if config.throttle is not None else None),
        )
        self.container.register_contextual(RequestContext, lambda _: get_request_context())
        events = Events()
        ws_hub = WebSocketHub()
        metrics = Metrics()
        metrics.register_gauge("eventstack_sse_connections", lambda: len(events.listeners))
        metrics.register_gauge("eventstack_ws_connections", lambda: len(ws_hub.connections))
        self.container.register_instance(Metrics, metrics)
        self.container.register_instance(Events, events)
        self.container.register_instance(WebSocketHub, ws_hub)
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

    def schema(self) -> dict[str, Any]:
        """Build the JSON-Schema manifest for this application."""
        from .schema import build_schema
        return build_schema(self)

    def _bind(self, controller):
        for _, method in inspect.getmembers(controller, inspect.ismethod):
            for entry in getattr(method, "__subscriptions__", ()):
                topic, reply, broker, retries, retry_delay, dlq = entry
                for name in self.publisher._targets(broker, subscription=True):
                    routes = self.subscriptions[name]
                    if any(route.topic == topic for route in routes):
                        raise ValueError(f"Duplicate topic {topic} on {name}")
                    routes.append(
                        SubscriptionRoute(
                            topic=topic,
                            reply=reply,
                            method=method,
                            retries=retries,
                            retry_delay=retry_delay,
                            dlq=dlq,
                        )
                    )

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
                handler.__func__ = raw_func  # type: ignore[attr-defined]
                return handler

            bound = _make_handler(method_name, func, sig.replace(parameters=params))
            for entry in subscriptions:
                topic, reply, broker, retries, retry_delay, dlq = entry
                for target_name in self.publisher._targets(broker, subscription=True):
                    routes = self.subscriptions[target_name]
                    if any(route.topic == topic for route in routes):
                        raise ValueError(f"Duplicate topic {topic} on {target_name}")
                    routes.append(
                        SubscriptionRoute(
                            topic=topic,
                            reply=reply,
                            method=bound,
                            retries=retries,
                            retry_delay=retry_delay,
                            dlq=dlq,
                        )
                    )

    @asynccontextmanager
    async def lifespan(self):
        app_logger = Logger("Application")
        start = time.perf_counter()
        app_logger.info("Starting application")
        lifecycle = self.container.resolve(LifecycleManager)
        async with AsyncExitStack() as stack:
            for name, transport in self.transports.items():
                kind = type(transport).__name__
                try:
                    await stack.enter_async_context(transport.open(self, name))
                except ImportError as exc:
                    extra = {RabbitMQ: "rabbit", WebSocket: "websocket"}.get(
                        type(transport), kind.lower()
                    )
                    raise RuntimeError(f"Cannot load {name}. Run eventstack add {extra}") from exc
                if isinstance(transport, Server):
                    Logger(kind).success(f"Listening on {transport.host}:{transport.port}")
                else:
                    Logger(kind).success(f"{name} connected")
            stack.push_async_callback(lifecycle.shutdown)
            await lifecycle.startup()
            self._ready_ms = round((time.perf_counter() - start) * 1000)
            try:
                yield self
            finally:
                app_logger.info("Application stopped")

    async def serve(self):
        _print_startup_header(self._logging_config)
        async with self.lifespan():
            _print_ready(self._ready_ms, self._logging_config)
            if os.name == "nt":
                # Let Python process console signals even with no active sockets.
                while True:
                    await asyncio.sleep(0.5)
            else:
                await asyncio.Event().wait()

    def run(self):
        dev = os.environ.get("_EVENTSTACK_DEV") == "1"
        if dev:
            runtime_stage.set(runtime_stage.DEV)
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

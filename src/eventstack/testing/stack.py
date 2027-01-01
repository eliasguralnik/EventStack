"""Lightweight test harness for EventStack applications."""
from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Any, Concatenate, ParamSpec, Self, TypeVar, overload
from unittest.mock import create_autospec
from uuid import uuid4

from pydantic import ConfigDict, validate_call

from ..api import ApiRequest, ApiResponse, ApiRouter, Dispatcher
from ..app import EventStack
from ..config import EventStackConfig
from ..core import Container
from ..exceptions import ExceptionRegistry
from ..health import HealthRegistry
from ..lifecycle import LifecycleManager
from ..logger.context import set_request
from ..messaging.subscriber import invoke_subscription, resolve_dlq_topic
from ..metrics import Metrics
from ..transports import MQTT
from .broker import MemoryBrokerClient, PublishedMessage

P = ParamSpec("P")
R = TypeVar("R")
T = TypeVar("T")


class TestStack:
    """Build and inspect an EventStack application in tests without starting real transports."""

    def __init__(self, root: type, config: EventStackConfig | None = None) -> None:
        self._root = root
        self._config = (
            config
            if config is not None
            else EventStackConfig(transports={"default": MQTT()})
        )
        self._overrides: dict[type, Any] = {}
        self._published: list[PublishedMessage] = []
        self._app: EventStack | None = None

    def _ensure_mutable(self) -> None:
        if self._app is not None:
            raise RuntimeError("Cannot modify overrides after TestStack has been built")

    def use(self, token: type[T], replacement: Any) -> Self:
        """Replace a registered provider with an instance, mock, or replacement class."""
        self._ensure_mutable()
        if not isinstance(token, type):
            raise TypeError("Override token must be a type")
        self._overrides[token] = replacement
        return self

    def mock(self, token: type[T], **returns: Any) -> Self:
        """Replace a registered provider with an autospecced mock."""
        self._ensure_mutable()
        if not isinstance(token, type):
            raise TypeError("Mock token must be a type")
        mock_obj = create_autospec(token, instance=True)
        for attr, value in returns.items():
            getattr(mock_obj, attr).return_value = value
        self._overrides[token] = mock_obj
        return self

    @property
    def app(self) -> EventStack:
        if self._app is None:
            app = EventStack(
                self._root,
                self._config,
                overrides=self._overrides,
            )
            for name in app.subscriptions:
                app.publisher._clients[name] = MemoryBrokerClient(name, self._published)
            self._app = app
        return self._app

    @property
    def container(self) -> Container:
        return self.app.container

    @property
    def published(self) -> list[PublishedMessage]:
        """Messages published through @Publish, Publisher.publish(), or @Subscribe(reply=...)."""
        return list(self._published)

    def clear_published(self) -> None:
        """Clear recorded published messages."""
        self._published.clear()

    def get(self, token: type[T]) -> T:
        """Resolve a provider or controller from the test container."""
        return self.app.container.resolve(token)

    def health(self) -> dict[str, Any]:
        """Return the liveness payload (same as GET /health)."""
        return self.app.container.resolve(HealthRegistry).liveness()

    async def ready(self) -> tuple[bool, dict[str, Any]]:
        """Run all @HealthCheck methods and return ``(ok, payload)`` (same as GET /ready)."""
        return await self.app.container.resolve(HealthRegistry).readiness()

    def schema(self) -> dict[str, Any]:
        """Return the generated JSON-Schema manifest (same as GET /schema)."""
        return self.app.schema()

    def metrics(self) -> str:
        """Render recorded Prometheus metrics (same as GET /metrics)."""
        return self.app.container.resolve(Metrics).render_prometheus()

    @overload
    async def call(
        self,
        target: Callable[Concatenate[Any, P], Awaitable[R]],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> ApiResponse: ...

    @overload
    async def call(
        self,
        target: str,
        data: dict[str, Any] | None = None,
        /,
        **kwargs: Any,
    ) -> ApiResponse: ...

    async def call(self, target: Any, *args: Any, **kwargs: Any) -> ApiResponse:
        """Invoke an @Endpoint through the real Dispatcher by method reference or action string."""
        req_headers: dict[str, str] | None = None
        if "headers" in kwargs and isinstance(kwargs["headers"], dict):
            router = self.app.container.resolve(ApiRouter)
            handler = (
                router.resolve(target)
                if isinstance(target, str)
                else target
            )
            raw = getattr(handler, "__func__", handler) if handler is not None else None
            has_headers_param = (
                raw is not None and "headers" in inspect.signature(raw).parameters
            )
            if not has_headers_param:
                req_headers = kwargs.pop("headers")

        action, payload = self._resolve_call(target, args, kwargs)
        dispatcher = self.app.container.resolve(Dispatcher)
        request = ApiRequest(
            id=uuid4().hex[:8],
            action=action,
            data=payload,
            headers=req_headers or {},
        )
        return await dispatcher.dispatch(request, transport="test")

    def _resolve_call(
        self,
        target: Any,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        if isinstance(target, str):
            if len(args) > 1:
                raise TypeError("String call accepts at most one positional payload dict")
            if args:
                if args[0] is not None and not isinstance(args[0], dict):
                    raise TypeError("Positional payload must be a dict")
                payload = {**(args[0] or {}), **kwargs}
            else:
                payload = dict(kwargs)
            return target, payload

        if not callable(target):
            raise TypeError("call target must be an action string or @Endpoint method")

        if getattr(target, "__endpoint_name__", None) is None:
            raise ValueError(f"{target.__qualname__} is missing @Endpoint")

        raw_func = getattr(target, "__func__", target)
        router = self.app.container.resolve(ApiRouter)
        action = next(
            (
                name
                for name, handler in router._routes.items()
                if getattr(handler, "__func__", handler) is raw_func
            ),
            None,
        )
        if action is None:
            raise ValueError(f"Endpoint {target.__qualname__} is not registered")

        sig = inspect.signature(target)
        if inspect.ismethod(target):
            bound = sig.bind(*args, **kwargs)
            payload = dict(bound.arguments)
        else:
            first_param = next(iter(sig.parameters))
            bound = sig.bind(None, *args, **kwargs)
            payload = dict(bound.arguments)
            payload.pop(first_param, None)

        return action, payload

    async def emit(
        self,
        topic: str,
        payload: dict[str, Any] | None = None,
        /,
        *,
        broker: str | type | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        """Simulate an incoming broker message and invoke matching @Subscribe handlers."""
        if payload is not None and not isinstance(payload, dict):
            raise TypeError("emit payload must be a dict")
        data = {**(payload or {}), **kwargs}

        app = self.app
        broker_names = (
            app.publisher._targets(broker, subscription=True)
            if broker is not None
            else list(app.subscriptions)
        )

        matches = [
            (name, route)
            for name in broker_names
            for route in app.subscriptions.get(name, ())
            if route.topic == topic
        ]
        if not matches:
            raise ValueError(f"No subscriber registered for topic: {topic}")

        results: list[Any] = []
        exceptions = app.container.resolve(ExceptionRegistry)
        with set_request():
            async with app.container.scope():
                for name, route in matches:
                    transport = app.transports[name]
                    eff_retries = (
                        route.retries if route.retries is not None else transport.retries
                    )
                    eff_delay = (
                        route.retry_delay
                        if route.retry_delay is not None
                        else transport.retry_delay
                    )
                    eff_dlq = resolve_dlq_topic(topic, route.dlq, transport.dlq)
                    client = app.publisher._clients[name]
                    ok, value = await invoke_subscription(
                        route.method,
                        data,
                        topic=topic,
                        exceptions=exceptions,
                        retries=eff_retries,
                        retry_delay=eff_delay,
                        dlq=eff_dlq,
                        publish_dlq=client.publish,
                    )
                    app.container.resolve(Metrics).inc(
                        "eventstack_subscriptions_total",
                        topic=topic,
                        status="ok" if ok else "error",
                    )
                    results.append(value)
                    if route.reply:
                        await client.publish(
                            {"data": value} if ok else value,
                            route.reply,
                        )
        return results

    async def __aenter__(self) -> Self:
        lifecycle = self.app.container.resolve(LifecycleManager)
        await lifecycle.startup()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        lifecycle = self.app.container.resolve(LifecycleManager)
        await lifecycle.shutdown()

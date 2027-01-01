"""Application-scoped publishing through the active broker connections."""
import inspect
from functools import wraps
from typing import Any

from ..logger import Logger

_publisher_logger = Logger("Publisher")


def _check_topic(topic):
    if not isinstance(topic, str) or not topic.strip():
        raise ValueError("Publish requires a non-empty topic")


class Publisher:
    def __init__(self, brokers, *, default_broker=None):
        self._default_broker = default_broker
        self._brokers = brokers
        self._clients = {}

    def _targets(self, broker, *, subscription=False):
        if broker is None:
            if self._default_broker is not None:
                return [self._default_broker]
            if not self._brokers:
                raise ValueError("No broker configured. Add a broker to transports.")
            if len(self._brokers) > 1:
                raise ValueError("Specify broker= or set default_broker when using multiple brokers")
            return list(self._brokers)
        if isinstance(broker, type):
            names = [k for k, settings in self._brokers.items() if type(settings) is broker]
            if not names and not subscription:
                raise ValueError(f"No configured broker of type {broker.__name__}")
            return names
        if not isinstance(broker, str) or broker not in self._brokers:
            raise ValueError(f"Unknown broker: {broker}")
        return [broker]

    async def publish(self, topic: str, message: Any, *, broker: str | type | None = None) -> None:
        """Send to a named broker, every broker of a type, or the default or sole broker."""
        _check_topic(topic)
        names = self._targets(broker)
        for name in names:
            if name not in self._clients:
                raise RuntimeError(f"Broker {name} is not running")
        for name in names:
            await self._clients[name].publish(message, topic)
            _publisher_logger.debug(f"→ {topic} [{name}]")

    def _bind(self, instance):
        for _, method in inspect.getmembers(instance, inspect.ismethod):
            routes = getattr(method, "__publications__", ())
            if not isinstance(routes, tuple):
                continue
            for topic, broker in routes:
                targets = self._targets(broker)
                for entry in getattr(method, "__subscriptions__", ()):
                    source, _, selector = entry[:3]
                    if source != topic:
                        continue
                    sources = self._targets(selector, subscription=True)
                    if set(sources).intersection(targets):
                        raise ValueError(f"Subscription would publish to its own topic: {topic}")
            if routes:
                instance.__eventstack_publisher__ = self


def Publish(topic: str, *, broker: str | type | None = None):
    """Publish a registered async method's non-None result and return it unchanged."""
    _check_topic(topic)

    def decorate(method):
        if not inspect.iscoroutinefunction(method):
            raise TypeError("Publish requires an async method")

        @wraps(method)
        async def send(self, *args, **kwargs):
            publisher = getattr(self, "__eventstack_publisher__", None)
            if publisher is None:
                raise RuntimeError("@Publish requires an EventStack provider or controller")
            result = await method(self, *args, **kwargs)
            if result is not None:
                await publisher.publish(topic, result, broker=broker)
            return result

        send.__publications__ = (*getattr(method, "__publications__", ()), (topic, broker))
        return send

    return decorate

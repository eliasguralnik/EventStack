"""Broker subscription decorator and handler binding."""
from __future__ import annotations

import inspect
from typing import TYPE_CHECKING

from pydantic import ConfigDict, validate_call

from ..logger.context import set_request

if TYPE_CHECKING:
    from ..transports.base import Broker


def Subscribe(topic: str, *, reply: str | None = None, broker: str | type[Broker] | None = None):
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
        with set_request():
            result = await handler(**payload)
            if reply:
                await client.publish({"data": result}, reply)

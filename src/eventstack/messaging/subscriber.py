"""Broker subscription decorator and handler binding."""
from __future__ import annotations

import inspect
from typing import TYPE_CHECKING, Any

from pydantic import ConfigDict, ValidationError, validate_call

from ..exceptions import EventStackException, ExceptionRegistry
from ..logger import Logger
from ..logger.context import set_request

if TYPE_CHECKING:
    from ..transports.base import Broker

_sub_logger = Logger("Subscriber")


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


def _log_subscription_exception(topic: str, exc: EventStackException) -> dict[str, Any]:
    if exc.status >= 500:
        _sub_logger.error(
            f"✗ {topic} ({exc.status} {exc.code}): {exc.message}",
            status=exc.status,
            code=exc.code,
        )
    else:
        _sub_logger.warning(
            f"✗ {topic} ({exc.status} {exc.code}): {exc.message}",
            status=exc.status,
            code=exc.code,
        )
    payload: dict[str, Any] = {
        "error": exc.message,
        "status": exc.status,
        "code": exc.code,
    }
    if exc.details is not None:
        payload["details"] = exc.details
    return payload


async def invoke_subscription(
    method: Any,
    payload: dict[str, Any],
    *,
    topic: str,
    exceptions: ExceptionRegistry | None = None,
) -> tuple[bool, Any]:
    """Run a subscription handler with strict validation and EventStackException handling.

    Returns `(True, result)` on success or `(False, error_payload)` on handled EventStackException.
    """
    handler = validate_call(method, config=ConfigDict(strict=True))
    try:
        return True, await handler(**payload)
    except ValidationError:
        raise
    except EventStackException as exc:
        return False, _log_subscription_exception(topic, exc)
    except Exception as exc:
        mapped = None
        if exceptions is not None:
            try:
                mapped = exceptions.resolve(exc)
            except Exception:
                _sub_logger.exception(f"✗ Exception mapper failed for {type(exc).__name__}")
        if mapped is not None:
            return False, _log_subscription_exception(topic, mapped)
        raise


def bind(settings, client, topic, reply, method, *, exceptions: ExceptionRegistry | None = None):
    @settings.subscriber(client, topic)
    async def receive(payload: dict):
        with set_request():
            ok, value = await invoke_subscription(
                method,
                payload,
                topic=topic,
                exceptions=exceptions,
            )
            if reply:
                await client.publish({"data": value} if ok else value, reply)

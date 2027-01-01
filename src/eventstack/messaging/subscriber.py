"""Broker subscription decorator, DTO validation, retries, and DLQ support."""
from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any, NamedTuple

from ..dto import validate_endpoint_input
from ..exceptions import EventStackException, ExceptionRegistry
from ..logger import Logger
from ..logger.context import set_request

if TYPE_CHECKING:
    from ..transports.base import Broker

_sub_logger = Logger("Subscriber")


class SubscriptionRoute(NamedTuple):
    topic: str
    reply: str | None
    method: Any
    retries: int | None = None
    retry_delay: float | None = None
    dlq: str | None = None


def Subscribe(
    topic: str,
    *,
    reply: str | None = None,
    broker: str | type[Broker] | None = None,
    retries: int | None = None,
    retry_delay: float | None = None,
    dlq: str | None = None,
):
    """Use the default or sole broker, a named broker, or all brokers of a type.

    Optional ``retries``, ``retry_delay``, and ``dlq`` override the broker's
    configured defaults for this subscription. Pass ``dlq=""`` to disable a
    broker-level DLQ for a single handler.
    """
    if not topic or reply == topic:
        raise ValueError("Provide a topic and use a different reply topic")
    if retries is not None and (isinstance(retries, bool) or not isinstance(retries, int) or retries < 0):
        raise ValueError("retries must be an integer >= 0")
    if retry_delay is not None and (
        isinstance(retry_delay, bool) or not isinstance(retry_delay, (int, float)) or retry_delay < 0
    ):
        raise ValueError("retry_delay must be a number >= 0")
    if dlq is not None:
        if not isinstance(dlq, str):
            raise ValueError("dlq must be a topic string or empty string")
        if dlq == topic:
            raise ValueError("dlq topic must be different from the subscribed topic")

    def decorate(method):
        if not inspect.iscoroutinefunction(method):
            raise TypeError("Subscription handlers must be async")
        routes = getattr(method, "__subscriptions__", ())
        method.__subscriptions__ = (
            *routes,
            (topic, reply, broker, retries, retry_delay, dlq),
        )
        return method

    return decorate


def resolve_dlq_topic(
    topic: str,
    route_dlq: str | None,
    broker_dlq: str | None,
) -> str | None:
    raw = route_dlq if route_dlq is not None else broker_dlq
    if not raw or not raw.strip():
        return None
    resolved = raw.strip().replace("{topic}", topic)
    if resolved == topic:
        raise ValueError(f"Resolved DLQ topic cannot equal subscribed topic: {topic}")
    return resolved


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


async def _publish_dlq(
    publish_fn: Callable[[dict[str, Any], str], Awaitable[Any]] | None,
    dlq_topic: str | None,
    *,
    topic: str,
    payload: dict[str, Any],
    error: str,
    code: str,
    attempts: int,
    details: Any = None,
) -> None:
    if publish_fn is None or not dlq_topic:
        return
    envelope: dict[str, Any] = {
        "topic": topic,
        "payload": payload,
        "error": error,
        "code": code,
        "attempts": attempts,
    }
    if details is not None:
        envelope["details"] = details
    await publish_fn(envelope, dlq_topic)


async def invoke_subscription(
    method: Any,
    payload: dict[str, Any],
    *,
    topic: str,
    exceptions: ExceptionRegistry | None = None,
    retries: int = 0,
    retry_delay: float = 0.5,
    dlq: str | None = None,
    publish_dlq: Callable[[dict[str, Any], str], Awaitable[Any]] | None = None,
) -> tuple[bool, Any]:
    """Run a subscription handler with DTO validation, retries, DLQ, and exception handling.

    Returns ``(True, result)`` on success or ``(False, error_payload)`` on handled errors.
    """
    try:
        validated_kwargs = validate_endpoint_input(method, payload)
    except EventStackException as exc:
        err_payload = _log_subscription_exception(topic, exc)
        await _publish_dlq(
            publish_dlq,
            dlq,
            topic=topic,
            payload=payload,
            error=exc.message,
            code=exc.code,
            attempts=1,
            details=exc.details,
        )
        return False, err_payload

    max_attempts = max(0, retries) + 1
    for attempt in range(1, max_attempts + 1):
        try:
            return True, await method(**validated_kwargs)
        except EventStackException as exc:
            if exc.status >= 500 and attempt < max_attempts:
                delay = retry_delay * (2 ** (attempt - 1))
                _sub_logger.warning(
                    f"↻ {topic} failed ({exc.code}), retrying {attempt}/{retries} in {delay:.2f}s",
                    attempt=attempt,
                    max_attempts=max_attempts,
                )
                if delay > 0:
                    await asyncio.sleep(delay)
                continue

            err_payload = _log_subscription_exception(topic, exc)
            await _publish_dlq(
                publish_dlq,
                dlq,
                topic=topic,
                payload=payload,
                error=exc.message,
                code=exc.code,
                attempts=attempt,
                details=exc.details,
            )
            return False, err_payload
        except Exception as exc:
            mapped = None
            if exceptions is not None:
                try:
                    mapped = exceptions.resolve(exc)
                except Exception:
                    _sub_logger.exception(
                        f"✗ Exception mapper failed for {type(exc).__name__}"
                    )

            if mapped is not None:
                if mapped.status >= 500 and attempt < max_attempts:
                    delay = retry_delay * (2 ** (attempt - 1))
                    _sub_logger.warning(
                        f"↻ {topic} failed ({mapped.code}), retrying {attempt}/{retries} in {delay:.2f}s",
                        attempt=attempt,
                        max_attempts=max_attempts,
                    )
                    if delay > 0:
                        await asyncio.sleep(delay)
                    continue
                err_payload = _log_subscription_exception(topic, mapped)
                await _publish_dlq(
                    publish_dlq,
                    dlq,
                    topic=topic,
                    payload=payload,
                    error=mapped.message,
                    code=mapped.code,
                    attempts=attempt,
                    details=mapped.details,
                )
                return False, err_payload

            if attempt < max_attempts:
                delay = retry_delay * (2 ** (attempt - 1))
                _sub_logger.warning(
                    f"↻ {topic} raised {type(exc).__name__}, retrying {attempt}/{retries} in {delay:.2f}s",
                    attempt=attempt,
                    max_attempts=max_attempts,
                )
                if delay > 0:
                    await asyncio.sleep(delay)
                continue

            if dlq and publish_dlq is not None:
                _sub_logger.exception(f"✗ {topic} failed after {attempt} attempt(s), sending to DLQ {dlq}")
                err_msg = str(exc) or type(exc).__name__
                await _publish_dlq(
                    publish_dlq,
                    dlq,
                    topic=topic,
                    payload=payload,
                    error=err_msg,
                    code="INTERNAL_SERVER_ERROR",
                    attempts=attempt,
                )
                return False, {
                    "error": err_msg,
                    "status": 500,
                    "code": "INTERNAL_SERVER_ERROR",
                }
            raise

    raise RuntimeError("Unreachable retry loop exit")


def bind(
    settings,
    client,
    route_or_topic: SubscriptionRoute | str,
    reply: str | None = None,
    method: Any = None,
    retries: int | None = None,
    retry_delay: float | None = None,
    dlq: str | None = None,
    *,
    exceptions: ExceptionRegistry | None = None,
    metrics: Any = None,
):
    if isinstance(route_or_topic, SubscriptionRoute):
        route = route_or_topic
    else:
        route = SubscriptionRoute(
            topic=route_or_topic,
            reply=reply,
            method=method,
            retries=retries,
            retry_delay=retry_delay,
            dlq=dlq,
        )

    eff_retries = route.retries if route.retries is not None else settings.retries
    eff_delay = route.retry_delay if route.retry_delay is not None else settings.retry_delay
    eff_dlq = resolve_dlq_topic(route.topic, route.dlq, settings.dlq)

    @settings.subscriber(client, route.topic)
    async def receive(payload: dict):
        with set_request():
            ok, value = await invoke_subscription(
                route.method,
                payload,
                topic=route.topic,
                exceptions=exceptions,
                retries=eff_retries,
                retry_delay=eff_delay,
                dlq=eff_dlq,
                publish_dlq=client.publish,
            )
            if metrics is not None:
                metrics.inc(
                    "eventstack_subscriptions_total",
                    topic=route.topic,
                    status="ok" if ok else "error",
                )
            if route.reply:
                await client.publish({"data": value} if ok else value, route.reply)

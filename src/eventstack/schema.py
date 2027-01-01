"""Automatic JSON-Schema introspection for EventStack applications."""
from __future__ import annotations

import inspect
from typing import TYPE_CHECKING, Any, get_type_hints

from pydantic import BaseModel, TypeAdapter

from .api.router import ApiRouter
from .dto import _compile_handler_spec
from .guards import GuardRegistry
from .messaging.subscriber import resolve_dlq_topic
from .middleware import MiddlewareRegistry
from .throttle import ThrottleRegistry
from .transports.base import Server

if TYPE_CHECKING:
    from .app import EventStack


def _display_name(entry: Any) -> str:
    if isinstance(entry, type):
        return entry.__name__
    return type(entry).__name__


def _safe_adapter_schema(adapter: TypeAdapter[Any]) -> dict[str, Any]:
    try:
        return adapter.json_schema()
    except Exception:
        return {}


def _input_schema(handler: Any) -> dict[str, Any]:
    spec = _compile_handler_spec(handler)
    if spec.single_model_param is not None:
        _, model_cls = spec.single_model_param
        try:
            return model_cls.model_json_schema()
        except Exception:
            return {"type": "object"}

    properties: dict[str, Any] = {}
    required: list[str] = []
    for param in spec.params:
        properties[param.name] = (
            _safe_adapter_schema(param.adapter) if param.adapter is not None else {}
        )
        if param.required:
            required.append(param.name)

    schema: dict[str, Any] = {
        "type": "object",
        "properties": properties,
    }
    if required:
        schema["required"] = required
    if spec.has_var_keyword:
        schema["additionalProperties"] = True
    return schema


def _output_schema(handler: Any) -> dict[str, Any] | None:
    raw_func = getattr(handler, "__func__", handler)
    try:
        hints = get_type_hints(raw_func, include_extras=True)
    except Exception:
        return None
    ret = hints.get("return")
    if ret is None or ret is type(None) or ret is Any:
        return None
    if isinstance(ret, type) and issubclass(ret, BaseModel):
        try:
            return ret.model_json_schema()
        except Exception:
            return None
    try:
        return TypeAdapter(ret).json_schema()
    except Exception:
        return None


def _transport_summary(transport: Any) -> dict[str, Any]:
    kind = type(transport).__name__
    info: dict[str, Any] = {"type": kind}
    for attr in ("host", "port", "sse", "health", "timeout", "retries", "dlq"):
        if hasattr(transport, attr):
            value = getattr(transport, attr)
            if value is not None:
                info[attr] = value
    if hasattr(transport, "cors"):
        info["cors"] = getattr(transport, "cors") is not None
    return info


def build_schema(app: EventStack) -> dict[str, Any]:
    """Build a complete JSON-Schema manifest for all RPC actions, subscriptions, and transports."""
    router = app.container.resolve(ApiRouter)
    guard_registry = app.container.resolve(GuardRegistry)
    middleware_registry = app.container.resolve(MiddlewareRegistry)
    throttle_registry = (
        app.container.resolve(ThrottleRegistry)
        if app.container.has(ThrottleRegistry)
        else ThrottleRegistry()
    )

    actions: dict[str, dict[str, Any]] = {}
    for action in sorted(router._routes):
        handler = router._routes[action]
        raw_func = getattr(handler, "__func__", handler)
        is_public, route_guards = router.guards_for(action)
        roles = router.roles_for(action)
        route_mw = router.middleware_for(action)
        allowed_transport = router._transports.get(action)

        effective_guards = (
            route_guards if is_public else (*guard_registry.global_guards, *route_guards)
        )
        effective_mw = (*middleware_registry.global_middleware, *route_mw)

        transport_label: str | None = None
        if isinstance(allowed_transport, str):
            transport_label = allowed_transport
        elif isinstance(allowed_transport, type):
            transport_label = allowed_transport.__name__

        protocols: list[str] = []
        for t_name, t_obj in app.transports.items():
            if not isinstance(t_obj, Server):
                continue
            if allowed_transport is None:
                protocols.append(type(t_obj).__name__)
            elif isinstance(allowed_transport, str) and allowed_transport == t_name:
                protocols.append(type(t_obj).__name__)
            elif isinstance(allowed_transport, type) and isinstance(t_obj, allowed_transport):
                protocols.append(type(t_obj).__name__)
        protocols = list(dict.fromkeys(protocols)) or (
            [transport_label] if transport_label else ["RPC"]
        )

        route_throttle = router.throttle_for(action)
        effective_throttle = (
            None
            if route_throttle is False
            else (
                route_throttle
                if route_throttle is not None
                else throttle_registry.default_rule
            )
        )
        actions[action] = {
            "description": inspect.getdoc(raw_func),
            "public": is_public,
            "guards": [_display_name(g) for g in effective_guards],
            "roles": list(roles),
            "middleware": [_display_name(m) for m in effective_mw],
            "transport": transport_label,
            "protocols": protocols,
            "throttle": (
                {"limit": effective_throttle.limit, "window": effective_throttle.window}
                if effective_throttle is not None
                else None
            ),
            "input": _input_schema(handler),
            "output": _output_schema(handler),
        }

    subscriptions: list[dict[str, Any]] = []
    for broker_name in sorted(app.subscriptions):
        broker = app.transports[broker_name]
        for route in sorted(app.subscriptions[broker_name], key=lambda r: r.topic):
            raw_func = getattr(route.method, "__func__", route.method)
            eff_retries = route.retries if route.retries is not None else broker.retries
            eff_dlq = resolve_dlq_topic(route.topic, route.dlq, broker.dlq)
            subscriptions.append(
                {
                    "topic": route.topic,
                    "broker": broker_name,
                    "broker_type": type(broker).__name__,
                    "description": inspect.getdoc(raw_func),
                    "reply": route.reply,
                    "retries": eff_retries,
                    "dlq": eff_dlq,
                    "input": _input_schema(route.method),
                }
            )

    transports = {
        name: _transport_summary(transport)
        for name, transport in app.transports.items()
    }

    return {
        "actions": actions,
        "subscriptions": subscriptions,
        "transports": transports,
    }


__all__ = ["build_schema"]

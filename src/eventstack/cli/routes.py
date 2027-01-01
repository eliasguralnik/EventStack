"""Route and subscription introspection for the `eventstack routes` CLI command."""
from __future__ import annotations

import json
import runpy
import sys
from pathlib import Path
from typing import Any

from ..api.router import ApiRouter
from ..app import EventStack
from ..config import EventStackConfig
from ..dto import _compile_handler_spec
from ..guards import GuardRegistry
from ..messaging.subscriber import resolve_dlq_topic
from ..middleware import MiddlewareRegistry
from ..transports.http import HTTP


def _display_name(entry: Any) -> str:
    if isinstance(entry, type):
        return entry.__name__
    return type(entry).__name__


def inspect_routes(app: EventStack) -> dict[str, Any]:
    """Extract structured metadata for all RPC endpoints, subscriptions, and HTTP routes."""
    router = app.container.resolve(ApiRouter)
    guard_registry = app.container.resolve(GuardRegistry)
    middleware_registry = app.container.resolve(MiddlewareRegistry)

    endpoints: list[dict[str, Any]] = []
    for action in sorted(router._routes):
        handler = router._routes[action]
        is_public, route_guards = router.guards_for(action)
        roles = router.roles_for(action)
        route_mw = router.middleware_for(action)
        allowed_transport = router._transports.get(action)

        effective_guards = route_guards if is_public else (*guard_registry.global_guards, *route_guards)
        effective_mw = (*middleware_registry.global_middleware, *route_mw)

        spec = _compile_handler_spec(handler)
        dto_name = spec.single_model_param[1].__name__ if spec.single_model_param else None

        transport_label: str | None = None
        if isinstance(allowed_transport, str):
            transport_label = allowed_transport
        elif isinstance(allowed_transport, type):
            transport_label = allowed_transport.__name__

        endpoints.append(
            {
                "action": action,
                "public": is_public,
                "guards": [_display_name(g) for g in effective_guards],
                "roles": list(roles),
                "middleware": [_display_name(m) for m in effective_mw],
                "transport": transport_label,
                "dto": dto_name,
            }
        )

    subscriptions: list[dict[str, Any]] = []
    for broker_name in sorted(app.subscriptions):
        broker = app.transports[broker_name]
        for route in sorted(app.subscriptions[broker_name], key=lambda r: r.topic):
            eff_retries = route.retries if route.retries is not None else broker.retries
            eff_dlq = resolve_dlq_topic(route.topic, route.dlq, broker.dlq)
            subscriptions.append(
                {
                    "topic": route.topic,
                    "broker": broker_name,
                    "reply": route.reply,
                    "retries": eff_retries,
                    "dlq": eff_dlq,
                }
            )

    http_routes: list[dict[str, Any]] = []
    for name, transport in app.transports.items():
        if isinstance(transport, HTTP):
            paths = ["POST /rpc"]
            if transport.health:
                paths.extend(["GET /health", "GET /ready"])
            if transport.sse:
                paths.append("GET /events")
            http_routes.append(
                {
                    "transport": name,
                    "address": f"http://{transport.host}:{transport.port}",
                    "paths": paths,
                    "cors": transport.cors is not None,
                    "sse_guards": [_display_name(g) for g in transport.sse_guards],
                }
            )

    return {
        "endpoints": endpoints,
        "subscriptions": subscriptions,
        "http": http_routes,
    }


def format_routes(info: dict[str, Any]) -> str:
    """Render inspected routes into a clean, aligned terminal summary."""
    lines: list[str] = []

    endpoints = info["endpoints"]
    lines.append(f"RPC Endpoints ({len(endpoints)})")
    if not endpoints:
        lines.append("  (none)")
    else:
        width = max(len(ep["action"]) for ep in endpoints) + 2
        for ep in endpoints:
            tags: list[str] = []
            if ep["public"]:
                tags.append("[PUBLIC]")
            if ep["dto"]:
                tags.append(f"dto={ep['dto']}")
            if ep["guards"]:
                tags.append(f"guards={','.join(ep['guards'])}")
            if ep["roles"]:
                tags.append(f"roles={','.join(ep['roles'])}")
            if ep["middleware"]:
                tags.append(f"middleware={','.join(ep['middleware'])}")
            if ep["transport"]:
                tags.append(f"transport={ep['transport']}")
            suffix = ("  " + "  ".join(tags)) if tags else ""
            lines.append(f"  {ep['action']:<{width}}{suffix}".rstrip())

    subscriptions = info["subscriptions"]
    lines.append("")
    lines.append(f"Subscriptions ({len(subscriptions)})")
    if not subscriptions:
        lines.append("  (none)")
    else:
        width = max(len(sub["topic"]) for sub in subscriptions) + 2
        for sub in subscriptions:
            tags = [f"broker={sub['broker']}"]
            if sub["reply"]:
                tags.append(f"reply={sub['reply']}")
            if sub["retries"]:
                tags.append(f"retries={sub['retries']}")
            if sub["dlq"]:
                tags.append(f"dlq={sub['dlq']}")
            lines.append(f"  {sub['topic']:<{width}}  " + "  ".join(tags))

    http_routes = info["http"]
    if http_routes:
        lines.append("")
        lines.append(f"HTTP Listeners ({len(http_routes)})")
        for item in http_routes:
            extras: list[str] = []
            if item["cors"]:
                extras.append("cors=on")
            if item["sse_guards"]:
                extras.append(f"sse_guards={','.join(item['sse_guards'])}")
            extra_str = ("  " + "  ".join(extras)) if extras else ""
            lines.append(
                f"  {item['transport']} ({item['address']}): {', '.join(item['paths'])}{extra_str}"
            )

    return "\n".join(lines)


def _find_root_module(namespace: dict[str, Any]) -> type:
    candidate = namespace.get("MainModule")
    if isinstance(candidate, type) and hasattr(candidate, "__module_imports__"):
        return candidate
    modules = [
        value
        for value in namespace.values()
        if isinstance(value, type) and hasattr(value, "__module_imports__")
    ]
    if len(modules) == 1:
        return modules[0]
    raise ValueError("Expected a @Module class (such as MainModule) in main_module.py")


def load_project_app(
    root: Path,
    *,
    config_file: str = "config.py",
    module_file: str = "main_module.py",
) -> EventStack:
    config_path = root / config_file
    module_path = root / module_file
    if not config_path.is_file():
        raise ValueError(f"{config_file} not found in {root}")
    if not module_path.is_file():
        raise ValueError(f"{module_file} not found in {root}")

    sys.path.insert(0, str(root))
    try:
        config_ns = runpy.run_path(str(config_path))
        config = config_ns.get("config")
        if not isinstance(config, EventStackConfig):
            raise ValueError(f"Expected config = EventStackConfig(...) in {config_file}")

        module_ns = runpy.run_path(str(module_path))
        root_module = _find_root_module(module_ns)
        return EventStack(root_module, config)
    finally:
        if sys.path and sys.path[0] == str(root):
            sys.path.pop(0)


def run_routes_command(
    root: Path,
    *,
    as_json: bool = False,
    config_file: str = "config.py",
    module_file: str = "main_module.py",
) -> str:
    app = load_project_app(root, config_file=config_file, module_file=module_file)
    info = inspect_routes(app)
    if as_json:
        return json.dumps(info, indent=2)
    return format_routes(info)


def run_schema_command(
    root: Path,
    *,
    config_file: str = "config.py",
    module_file: str = "main_module.py",
) -> str:
    app = load_project_app(root, config_file=config_file, module_file=module_file)
    return json.dumps(app.schema(), indent=2)

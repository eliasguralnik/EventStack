"""HTTP RPC transport, CORS configuration, and Server-Sent Events (SSE) fanout."""
from __future__ import annotations

import asyncio
import json
from collections.abc import Iterable, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import Field, ValidationError, field_validator, model_validator

from ..api.dispatcher import Dispatcher
from ..api.dto import ApiRequest, ApiResponse
from ..environment import EnvironmentSettings, stage as runtime_stage
from ..exceptions import EventStackException
from ..guards import Guard, GuardRegistry, Headers, RequestContext, set_request_context
from ..health import HealthRegistry
from ..metrics import Metrics
from ..schema import build_schema
from .base import Port, Server


def _normalize_origin(origin: str) -> str:
    cleaned = origin.strip()
    if not cleaned:
        raise ValueError("CORS origin must not be empty")
    if cleaned == "*":
        return "*"
    return cleaned.rstrip("/")


class CORS(EnvironmentSettings):
    """Cross-Origin Resource Sharing configuration for the HTTP transport."""

    origins: list[str] = Field(default_factory=lambda: ["*"])
    methods: list[str] = Field(default_factory=lambda: ["GET", "POST", "OPTIONS"])
    allow_headers: list[str] = Field(default_factory=lambda: ["*"])
    expose_headers: list[str] = Field(default_factory=list)
    credentials: bool = False
    max_age: int = Field(default=600, ge=0)

    @model_validator(mode="after")
    def validate_cors(self) -> CORS:
        if not self.origins:
            raise ValueError("CORS origins must not be empty")
        normalized = [_normalize_origin(o) for o in self.origins]
        object.__setattr__(self, "origins", normalized)
        if self.credentials and "*" in normalized:
            raise ValueError(
                "CORS credentials=True cannot be used with wildcard origin '*'"
            )
        return self

    def resolve_origin(self, request_origin: str | None) -> str | None:
        if not request_origin:
            return None
        if "*" in self.origins:
            return "*"
        candidate = request_origin.strip().rstrip("/")
        if candidate in self.origins:
            return request_origin.strip()
        return None

    def response_headers(self, request_origin: str | None) -> dict[str, str]:
        allowed = self.resolve_origin(request_origin)
        if allowed is None:
            return {}
        headers: dict[str, str] = {"Access-Control-Allow-Origin": allowed}
        if allowed != "*":
            headers["Vary"] = "Origin"
        if self.credentials:
            headers["Access-Control-Allow-Credentials"] = "true"
        if self.expose_headers:
            headers["Access-Control-Expose-Headers"] = ", ".join(self.expose_headers)
        return headers

    def preflight_headers(
        self,
        request_origin: str | None,
        request_headers: str | None = None,
    ) -> dict[str, str]:
        headers = self.response_headers(request_origin)
        if not headers:
            return {}
        headers["Access-Control-Allow-Methods"] = ", ".join(self.methods)
        if "*" in self.allow_headers:
            if self.credentials and request_headers:
                headers["Access-Control-Allow-Headers"] = request_headers
            else:
                headers["Access-Control-Allow-Headers"] = "*"
        else:
            headers["Access-Control-Allow-Headers"] = ", ".join(self.allow_headers)
        headers["Access-Control-Max-Age"] = str(self.max_age)
        return headers


def _apply_headers(target: Any, extra: Mapping[str, str]) -> None:
    for key, value in extra.items():
        if key == "Vary" and "Vary" in target:
            existing = [v.strip() for v in target["Vary"].split(",") if v.strip()]
            if value not in existing:
                target["Vary"] = ", ".join([*existing, value])
        else:
            target[key] = value


def _format_sse_frame(
    data: Any,
    *,
    event: str | None = None,
    event_id: str | None = None,
) -> bytes:
    lines: list[str] = []
    if event_id is not None:
        if "\n" in event_id or "\r" in event_id:
            raise ValueError("SSE event_id must not contain newlines")
        lines.append(f"id: {event_id}")
    if event is not None:
        if "\n" in event or "\r" in event:
            raise ValueError("SSE event name must not contain newlines")
        lines.append(f"event: {event}")
    lines.append(f"data: {json.dumps(data, allow_nan=False)}")
    return ("\n".join(lines) + "\n\n").encode()


class Events:
    """Process-local SSE fanout with optional named channels and event types.

    Slow clients (queue > 64 frames) are disconnected automatically.
    """

    def __init__(self) -> None:
        self.listeners: set[asyncio.Queue[bytes | None]] = set()
        self._channels: dict[str, set[asyncio.Queue[bytes | None]]] = {}
        self._queue_channels: dict[asyncio.Queue[bytes | None], tuple[str, ...]] = {}

    def _register(self, channels: Iterable[str] | None = None) -> asyncio.Queue[bytes | None]:
        queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=64)
        normalized = tuple(
            dict.fromkeys(ch.strip() for ch in (channels or ()) if isinstance(ch, str) and ch.strip())
        )
        self.listeners.add(queue)
        self._queue_channels[queue] = normalized
        for ch in normalized:
            self._channels.setdefault(ch, set()).add(queue)
        return queue

    def _unregister(self, queue: asyncio.Queue[bytes | None]) -> None:
        self.listeners.discard(queue)
        for ch in self._queue_channels.pop(queue, ()):
            members = self._channels.get(ch)
            if members is not None:
                members.discard(queue)
                if not members:
                    self._channels.pop(ch, None)

    @asynccontextmanager
    async def listen(self, channels: Iterable[str] | None = None):
        """Subscribe an async queue to broadcast and optional named channels."""
        queue = self._register(channels)
        try:
            yield queue
        finally:
            self._unregister(queue)

    async def emit(
        self,
        data: Any,
        *,
        channel: str | None = None,
        event: str | None = None,
        event_id: str | None = None,
    ) -> int:
        """Send an SSE event to all listeners (broadcast) or a specific ``channel``."""
        frame = _format_sse_frame(data, event=event, event_id=event_id)
        targets = (
            tuple(self._channels.get(channel, ()))
            if channel is not None
            else tuple(self.listeners)
        )
        delivered = 0
        for queue in targets:
            if queue.full():
                self._unregister(queue)
                queue.get_nowait()
                queue.put_nowait(None)
            else:
                queue.put_nowait(frame)
                delivered += 1
        return delivered

    async def stream(
        self,
        request,
        *,
        channels: Iterable[str] | None = None,
        cors: CORS | None = None,
    ):
        from aiohttp import web

        headers = {
            "Content-Type": "text/event-stream",
            "Cache-Control": "no-cache",
        }
        if cors is not None:
            _apply_headers(headers, cors.response_headers(request.headers.get("Origin")))

        response = web.StreamResponse(headers=headers)
        async with self.listen(channels) as queue:
            try:
                await response.prepare(request)
                while True:
                    try:
                        frame = await asyncio.wait_for(queue.get(), 15)
                    except TimeoutError:
                        frame = b": heartbeat\n\n"
                    if frame is None:
                        break
                    await response.write(frame)
            except ConnectionResetError:
                pass
        return response


@asynccontextmanager
async def http_server(settings, container, name=None, *, eventstack_app=None):
    from aiohttp import web

    dispatcher = container.resolve(Dispatcher)
    cors: CORS | None = settings.cors

    @web.middleware
    async def security_headers_middleware(request, handler):
        try:
            response = await handler(request)
        except web.HTTPException as exc:
            exc.headers.setdefault("X-Content-Type-Options", "nosniff")
            raise
        if not response.prepared:
            response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response

    middlewares = [security_headers_middleware]
    if cors is not None:

        @web.middleware
        async def cors_middleware(request, handler):
            origin = request.headers.get("Origin")
            if request.method == "OPTIONS" and origin is not None:
                preflight = cors.preflight_headers(
                    origin,
                    request.headers.get("Access-Control-Request-Headers"),
                )
                return web.Response(status=204, headers=preflight)
            try:
                response = await handler(request)
            except web.HTTPException as exc:
                _apply_headers(exc.headers, cors.response_headers(origin))
                raise
            if not response.prepared:
                _apply_headers(response.headers, cors.response_headers(origin))
            return response

        middlewares.append(cors_middleware)

    async def call(request):
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        if request.content_length is not None and request.content_length > settings.max_body_size:
            too_large = ApiResponse(
                id="",
                success=False,
                error="Payload too large",
                status=413,
                code="PAYLOAD_TOO_LARGE",
            )
            return web.Response(
                text=too_large.model_dump_json(),
                status=413,
                content_type="application/json",
            )
        try:
            raw_body = await request.read()
        except web.HTTPRequestEntityTooLarge:
            too_large = ApiResponse(
                id="",
                success=False,
                error="Payload too large",
                status=413,
                code="PAYLOAD_TOO_LARGE",
            )
            return web.Response(
                text=too_large.model_dump_json(),
                status=413,
                content_type="application/json",
            )
        if len(raw_body) > settings.max_body_size:
            too_large = ApiResponse(
                id="",
                success=False,
                error="Payload too large",
                status=413,
                code="PAYLOAD_TOO_LARGE",
            )
            return web.Response(
                text=too_large.model_dump_json(),
                status=413,
                content_type="application/json",
            )
        try:
            message = ApiRequest.model_validate_json(raw_body)
        except ValidationError:
            raise web.HTTPBadRequest(text="Invalid request") from None
        resp_headers: dict[str, str] = {}
        result = await dispatcher.dispatch(
            message,
            transport=name,
            transport_type=type(settings),
            headers=dict(request.headers),
            timeout=settings.timeout,
            state={"remote": request.remote} if request.remote else None,
            response_headers=resp_headers,
        )
        status = 200 if result.success else (
            result.status or (404 if result.error == "Endpoint not found" else 500)
        )
        return web.Response(
            text=result.model_dump_json(),
            status=status,
            content_type="application/json",
            headers=resp_headers,
        )

    app = web.Application(
        middlewares=middlewares,
        client_max_size=settings.max_body_size,
    )
    app.router.add_post("/rpc", call)
    if settings.health:
        health_registry = container.resolve(HealthRegistry)

        async def liveness(request):
            return web.json_response(health_registry.liveness(), status=200)

        async def readiness(request):
            ok, payload = await health_registry.readiness()
            return web.json_response(payload, status=200 if ok else 503)

        app.router.add_get("/health", liveness)
        app.router.add_get("/ready", readiness)
    if settings.metrics and container.has(Metrics):
        metrics_registry = container.resolve(Metrics)

        async def metrics_endpoint(request):
            return web.Response(
                text=metrics_registry.render_prometheus(),
                status=200,
                content_type="text/plain",
                charset="utf-8",
                headers={"Cache-Control": "no-store"},
            )

        app.router.add_get("/metrics", metrics_endpoint)
    if eventstack_app is not None and settings.schema_enabled():
        async def schema_endpoint(request):
            return web.json_response(
                build_schema(eventstack_app),
                status=200,
                headers={"Cache-Control": "no-store"},
            )

        app.router.add_get("/schema", schema_endpoint)

        docs_file = Path(__file__).resolve().parents[1] / "docs_ui.html"
        if docs_file.is_file():
            docs_html = docs_file.read_text(encoding="utf-8")

            async def docs_endpoint(request):
                return web.Response(
                    text=docs_html,
                    content_type="text/html",
                    charset="utf-8",
                    headers={"Cache-Control": "no-store"},
                )

            app.router.add_get("/docs", docs_endpoint)
    if settings.sse:
        events = container.resolve(Events)
        guard_registry = container.resolve(GuardRegistry)
        sse_guards = tuple(settings.sse_guards)

        async def stream(request):
            channels = [
                ch.strip()
                for ch in request.query.getall("channel", [])
                if ch.strip()
            ]
            if sse_guards:
                req_id = uuid4().hex[:8]
                ctx = RequestContext(
                    action="sse.events",
                    request_id=req_id,
                    transport=name or "http",
                    headers=Headers(dict(request.headers)),
                    data={"channels": channels, "query": dict(request.query)},
                )
                try:
                    with set_request_context(ctx):
                        async with container.scope():
                            await guard_registry.execute(
                                sse_guards,
                                ctx,
                                container=container,
                                is_public=True,
                            )
                except EventStackException as exc:
                    err = ApiResponse(
                        id=req_id,
                        success=False,
                        error=exc.message,
                        status=exc.status,
                        code=exc.code,
                        details=exc.details,
                    )
                    return web.Response(
                        text=err.model_dump_json(),
                        status=exc.status,
                        content_type="application/json",
                    )
            return await events.stream(request, channels=channels, cors=cors)

        app.router.add_get("/events", stream)
    runner = web.AppRunner(
        app,
        shutdown_timeout=settings.shutdown_timeout,
        handler_cancellation=True,
    )
    try:
        await runner.setup()
        await web.TCPSite(runner, settings.host, settings.port).start()
        yield runner
    finally:
        await runner.cleanup()


class HTTP(Server):
    port: Port = 8000
    sse: bool = False
    sse_guards: list[Any] = Field(default_factory=list)
    health: bool = True
    metrics: bool = False
    expose_schema: bool | None = None
    cors: CORS | None = None
    max_body_size: int = Field(default=1024 * 1024, ge=1)

    def schema_enabled(self) -> bool:
        """Return True when GET /schema should be exposed (auto-enabled in DEV stage)."""
        if self.expose_schema is not None:
            return self.expose_schema
        return runtime_stage.has(runtime_stage.DEV)

    @field_validator("sse_guards", mode="before")
    @classmethod
    def validate_sse_guards(cls, entries: Any) -> Any:
        if isinstance(entries, (list, tuple)):
            for entry in entries:
                is_cls = isinstance(entry, type) and issubclass(entry, Guard)
                if not is_cls and not isinstance(entry, Guard):
                    raise ValueError(
                        f"sse_guards entry must be a Guard subclass or instance, got {entry!r}"
                    )
        return entries

    @field_validator("cors", mode="before")
    @classmethod
    def normalize_cors(cls, value: Any) -> Any:
        if value is None or value is False:
            return None
        if value is True:
            return CORS(origins=["*"])
        if isinstance(value, (list, tuple)):
            return CORS(origins=list(value))
        if isinstance(value, CORS):
            return value
        raise ValueError(
            "cors must be True, False, a list of origins, or a CORS(...) instance"
        )

    @asynccontextmanager
    async def open(self, app, name):
        async with http_server(self, app.container, name=name, eventstack_app=app) as runner:
            yield runner

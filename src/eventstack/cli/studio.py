"""Local zero-dependency HTTP server for `eventstack studio`."""
from __future__ import annotations

import asyncio
import json
import os
import signal
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from pydantic import ValidationError

from ..api.dispatcher import Dispatcher
from ..api.dto import ApiRequest, ApiResponse
from ..app import EventStack
from ..environment import stage as runtime_stage
from ..health import HealthRegistry
from ..lifecycle import LifecycleManager
from ..transports.http import Events
from .routes import load_project_app

_STATUS_TEXT = {
    200: "OK",
    204: "No Content",
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    408: "Request Timeout",
    413: "Payload Too Large",
    422: "Unprocessable Entity",
    500: "Internal Server Error",
    503: "Service Unavailable",
}

_MAX_STUDIO_BODY = 2 * 1024 * 1024


def _load_docs_html() -> bytes:
    docs_file = Path(__file__).resolve().parents[1] / "docs_ui.html"
    if docs_file.is_file():
        return docs_file.read_bytes()
    return (
        b"<!doctype html><html><body><h1>EventStack Studio</h1>"
        b"<p>UI bundle missing. Run <code>npm --prefix docs-ui run build</code>.</p>"
        b"</body></html>"
    )


def _http_response(
    status: int,
    body: bytes,
    *,
    content_type: str = "application/json; charset=utf-8",
) -> bytes:
    reason = _STATUS_TEXT.get(status, "OK")
    headers = (
        f"HTTP/1.1 {status} {reason}\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"Cache-Control: no-store\r\n"
        f"Connection: close\r\n\r\n"
    ).encode("ascii")
    return headers + body


async def _read_http_request(
    reader: asyncio.StreamReader,
) -> tuple[str, str, dict[str, str], bytes] | None:
    raw_head = await reader.readuntil(b"\r\n\r\n")
    head_text = raw_head.decode("latin-1")
    lines = head_text.split("\r\n")
    if not lines or not lines[0]:
        return None
    parts = lines[0].split(" ", 2)
    if len(parts) < 2:
        return None
    method, target = parts[0].upper(), parts[1]
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()

    body = b""
    content_length = int(headers.get("content-length", "0") or "0")
    if content_length > _MAX_STUDIO_BODY:
        raise ValueError("Payload too large")
    if content_length > 0:
        body = await reader.readexactly(content_length)
    return method, target, headers, body


class StudioServer:
    """Zero-dependency async HTTP server exposing EventStack Studio UI + live endpoints."""

    def __init__(self, app: EventStack, *, host: str = "127.0.0.1", port: int = 4200) -> None:
        self.app = app
        self.host = host
        self.port = port
        self._docs_html = _load_docs_html()
        self._dispatcher = app.container.resolve(Dispatcher)
        self._health = app.container.resolve(HealthRegistry)
        self._events = app.container.resolve(Events)
        self._server: asyncio.AbstractServer | None = None

    async def _handle_client(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            try:
                parsed = await asyncio.wait_for(_read_http_request(reader), timeout=10.0)
            except ValueError:
                err = ApiResponse(
                    id="",
                    success=False,
                    error="Payload too large",
                    status=413,
                    code="PAYLOAD_TOO_LARGE",
                )
                writer.write(_http_response(413, err.model_dump_json().encode("utf-8")))
                await writer.drain()
                return
            except (asyncio.IncompleteReadError, TimeoutError, ConnectionError):
                return

            if parsed is None:
                return
            method, target, headers, body = parsed
            split = urlsplit(target)
            path = split.path
            query = parse_qs(split.query)

            if method == "GET" and path in ("/", "/docs"):
                writer.write(
                    _http_response(
                        200,
                        self._docs_html,
                        content_type="text/html; charset=utf-8",
                    )
                )
                await writer.drain()
                return

            if method == "GET" and path == "/schema":
                payload = json.dumps(self.app.schema()).encode("utf-8")
                writer.write(_http_response(200, payload))
                await writer.drain()
                return

            if method == "GET" and path == "/health":
                payload = json.dumps(self._health.liveness()).encode("utf-8")
                writer.write(_http_response(200, payload))
                await writer.drain()
                return

            if method == "GET" and path == "/ready":
                ok, data = await self._health.readiness()
                payload = json.dumps(data).encode("utf-8")
                writer.write(_http_response(200 if ok else 503, payload))
                await writer.drain()
                return

            if method == "POST" and path == "/rpc":
                try:
                    request = ApiRequest.model_validate_json(body)
                except ValidationError:
                    err = ApiResponse(
                        id="",
                        success=False,
                        error="Invalid request",
                        status=400,
                        code="BAD_REQUEST",
                    )
                    writer.write(_http_response(400, err.model_dump_json().encode("utf-8")))
                    await writer.drain()
                    return

                result = await self._dispatcher.dispatch(
                    request,
                    transport="studio",
                    headers=headers,
                )
                status = 200 if result.success else (
                    result.status or (404 if result.error == "Endpoint not found" else 500)
                )
                writer.write(_http_response(status, result.model_dump_json().encode("utf-8")))
                await writer.drain()
                return

            if method == "GET" and path == "/events":
                channels = [ch.strip() for ch in query.get("channel", []) if ch.strip()]
                head = (
                    "HTTP/1.1 200 OK\r\n"
                    "Content-Type: text/event-stream\r\n"
                    "Cache-Control: no-cache\r\n"
                    "Connection: keep-alive\r\n\r\n"
                ).encode("ascii")
                writer.write(head)
                await writer.drain()
                async with self._events.listen(channels) as queue:
                    while True:
                        try:
                            frame = await asyncio.wait_for(queue.get(), 15)
                        except TimeoutError:
                            frame = b": heartbeat\n\n"
                        if frame is None:
                            break
                        writer.write(frame)
                        await writer.drain()
                return

            not_found = json.dumps({"error": "Not found"}).encode("utf-8")
            writer.write(_http_response(404, not_found))
            await writer.drain()
        except (ConnectionResetError, BrokenPipeError):
            pass
        finally:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass

    @asynccontextmanager
    async def open(self):
        lifecycle = self.app.container.resolve(LifecycleManager)
        await lifecycle.startup()
        self._server = await asyncio.start_server(
            self._handle_client,
            self.host,
            self.port,
        )
        try:
            yield self
        finally:
            if self._server is not None:
                self._server.close()
                await self._server.wait_closed()
                self._server = None
            await lifecycle.shutdown()


async def serve_studio(
    app: EventStack,
    *,
    host: str,
    port: int,
) -> None:
    server = StudioServer(app, host=host, port=port)
    async with server.open():
        print(f"\n  EventStack Studio  ->  http://{host}:{port}\n", flush=True)
        if os.name == "nt":
            while True:
                await asyncio.sleep(0.5)
        else:
            await asyncio.Event().wait()


def run_studio_command(
    root: Path,
    *,
    host: str | None = None,
    port: int | None = None,
    config_file: str = "config.py",
    module_file: str = "main_module.py",
) -> None:
    runtime_stage.set(runtime_stage.DEV)
    app = load_project_app(root, config_file=config_file, module_file=module_file)
    # Read studio defaults from the loaded config
    import runpy
    import sys

    sys.path.insert(0, str(root))
    try:
        cfg = runpy.run_path(str(root / config_file)).get("config")
    finally:
        if sys.path and sys.path[0] == str(root):
            sys.path.pop(0)

    resolved_host = host if host is not None else cfg.studio.host
    resolved_port = port if port is not None else cfg.studio.port

    try:
        asyncio.run(serve_studio(app, host=resolved_host, port=resolved_port))
    except KeyboardInterrupt:
        print("\n  EventStack Studio stopped.", flush=True)

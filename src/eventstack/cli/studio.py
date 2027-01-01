"""Local zero-dependency HTTP server for `eventstack studio`."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import inspect
import json
import os
import secrets
from contextlib import asynccontextmanager
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from pydantic import ValidationError

from ..api.dispatcher import Dispatcher
from ..api.dto import ApiRequest, ApiResponse
from ..app import EventStack
from ..environment import stage as runtime_stage
from ..exceptions import ExceptionRegistry
from ..health import HealthRegistry
from ..lifecycle import LifecycleManager
from ..logger.context import set_request
from ..messaging.subscriber import invoke_subscription, resolve_dlq_topic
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
_STUDIO_COOKIE = "eventstack_studio_token"


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def _sign_studio_token(secret: bytes, claims: dict[str, Any]) -> str:
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    payload = _b64url_encode(json.dumps(claims, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = _b64url_encode(hmac.new(secret, signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def _verify_studio_token(secret: bytes, token: str) -> dict[str, Any] | None:
    parts = token.split(".")
    if len(parts) != 3:
        return None
    signing_input = f"{parts[0]}.{parts[1]}".encode("ascii")
    expected = _b64url_encode(hmac.new(secret, signing_input, hashlib.sha256).digest())
    if not hmac.compare_digest(expected, parts[2]):
        return None
    try:
        data = json.loads(_b64url_decode(parts[1]).decode("utf-8"))
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _parse_cookie(headers: dict[str, str], name: str) -> str | None:
    raw_cookie = headers.get("cookie")
    if not raw_cookie:
        return None
    jar = SimpleCookie()
    try:
        jar.load(raw_cookie)
    except Exception:
        return None
    morsel = jar.get(name)
    return morsel.value if morsel is not None else None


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
    extra_headers: list[tuple[str, str]] | None = None,
) -> bytes:
    reason = _STATUS_TEXT.get(status, "OK")
    extra = "".join(f"{k}: {v}\r\n" for k, v in (extra_headers or ()))
    headers = (
        f"HTTP/1.1 {status} {reason}\r\n"
        f"Content-Type: {content_type}\r\n"
        f"Content-Length: {len(body)}\r\n"
        f"Cache-Control: no-store\r\n"
        f"{extra}"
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

    def __init__(
        self,
        app: EventStack,
        *,
        host: str = "127.0.0.1",
        port: int = 4200,
        token_factory: Any = None,
    ) -> None:
        self.app = app
        self.host = host
        self.port = port
        self._token_factory = token_factory
        self._secret = secrets.token_bytes(32)
        self._docs_html = _load_docs_html()
        self._dispatcher = app.container.resolve(Dispatcher)
        self._exceptions = app.container.resolve(ExceptionRegistry)
        self._health = app.container.resolve(HealthRegistry)
        self._events = app.container.resolve(Events)
        self._server: asyncio.AbstractServer | None = None

    def _studio_user_from_headers(self, headers: dict[str, str]) -> dict[str, Any] | None:
        token = _parse_cookie(headers, _STUDIO_COOKIE)
        if not token:
            auth = headers.get("authorization", "")
            if auth.lower().startswith("bearer "):
                token = auth[7:].strip()
        if not token:
            return None
        return _verify_studio_token(self._secret, token)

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

            if method == "GET" and path == "/studio/auth":
                cookie_token = _parse_cookie(headers, _STUDIO_COOKIE)
                claims = self._studio_user_from_headers(headers)
                if claims is not None:
                    out = json.dumps(
                        {
                            "authenticated": True,
                            "mode": "studio",
                            "token": cookie_token,
                            "user": claims,
                        }
                    ).encode("utf-8")
                elif cookie_token and self._token_factory is not None:
                    out = json.dumps(
                        {
                            "authenticated": True,
                            "mode": "app_token",
                            "token": cookie_token,
                            "user": None,
                        }
                    ).encode("utf-8")
                else:
                    out = json.dumps({"authenticated": False}).encode("utf-8")
                writer.write(_http_response(200, out))
                await writer.drain()
                return

            if method == "POST" and path == "/studio/auth":
                try:
                    req_obj = json.loads(body.decode("utf-8")) if body else {}
                    raw_roles = req_obj.get("roles")
                    role_str = str(req_obj.get("role", "")).strip()
                    if isinstance(raw_roles, list) and raw_roles:
                        roles = [str(r).strip() for r in raw_roles if str(r).strip()]
                    elif role_str:
                        roles = [r.strip() for r in role_str.split(",") if r.strip()]
                    else:
                        roles = ["user"]
                    primary_role = roles[0]
                    user_id = str(req_obj.get("user_id") or "studio-dev").strip()
                    name = str(req_obj.get("name") or f"Studio ({primary_role})").strip()
                except (ValueError, json.JSONDecodeError) as exc:
                    err_out = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                    writer.write(_http_response(400, err_out))
                    await writer.drain()
                    return

                claims = {
                    "id": user_id,
                    "sub": user_id,
                    "name": name,
                    "role": primary_role,
                    "roles": roles,
                    "studio": True,
                }
                mode = "studio"
                if self._token_factory is not None:
                    produced = self._token_factory(primary_role)
                    if inspect.isawaitable(produced):
                        produced = await produced
                    token = str(produced)
                    mode = "app_token"
                else:
                    token = _sign_studio_token(self._secret, claims)

                cookie = f"{_STUDIO_COOKIE}={token}; Path=/; SameSite=Lax"
                out = json.dumps(
                    {
                        "ok": True,
                        "mode": mode,
                        "token": token,
                        "user": claims,
                    }
                ).encode("utf-8")
                writer.write(
                    _http_response(
                        200,
                        out,
                        extra_headers=[("Set-Cookie", cookie)],
                    )
                )
                await writer.drain()
                return

            if method == "POST" and path == "/studio/auth/logout":
                cookie = f"{_STUDIO_COOKIE}=; Path=/; Max-Age=0; SameSite=Lax"
                out = json.dumps({"ok": True}).encode("utf-8")
                writer.write(
                    _http_response(
                        200,
                        out,
                        extra_headers=[("Set-Cookie", cookie)],
                    )
                )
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

                use_studio_auth = headers.get("x-studio-auth", "1") != "0"
                effective_headers = dict(headers)
                studio_user = None
                roles_only = False
                if use_studio_auth:
                    cookie_token = _parse_cookie(headers, _STUDIO_COOKIE)
                    if cookie_token and "authorization" not in effective_headers:
                        effective_headers["authorization"] = f"Bearer {cookie_token}"
                    claims = self._studio_user_from_headers(effective_headers)
                    if claims is not None:
                        studio_user = claims
                        roles_only = True

                result = await self._dispatcher.dispatch(
                    request,
                    transport="studio",
                    headers=effective_headers,
                    user=studio_user,
                    roles_only=roles_only,
                )
                status = 200 if result.success else (
                    result.status or (404 if result.error == "Endpoint not found" else 500)
                )
                writer.write(_http_response(status, result.model_dump_json().encode("utf-8")))
                await writer.drain()
                return

            if method == "POST" and path == "/studio/emit":
                try:
                    req_obj = json.loads(body.decode("utf-8")) if body else {}
                    topic = req_obj.get("topic")
                    broker_name = req_obj.get("broker")
                    data = req_obj.get("data", {})
                    if not isinstance(topic, str) or not topic or not isinstance(data, dict):
                        raise ValueError("Expected JSON with topic (str) and data (object)")
                except (ValueError, json.JSONDecodeError) as exc:
                    payload = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                    writer.write(_http_response(400, payload))
                    await writer.drain()
                    return

                target_brokers = [broker_name] if broker_name else list(self.app.subscriptions)
                matches = [
                    (b_name, route)
                    for b_name in target_brokers
                    for route in self.app.subscriptions.get(b_name, ())
                    if route.topic == topic
                ]
                if not matches:
                    payload = json.dumps(
                        {"ok": False, "error": f"No subscriber registered for topic: {topic}"}
                    ).encode("utf-8")
                    writer.write(_http_response(404, payload))
                    await writer.drain()
                    return

                dlq_events: list[dict[str, Any]] = []
                reply_events: list[dict[str, Any]] = []

                async def _capture_dlq(envelope: dict[str, Any], dlq_topic: str) -> None:
                    dlq_events.append({"topic": dlq_topic, "payload": envelope})

                results: list[dict[str, Any]] = []
                with set_request():
                    async with self.app.container.scope():
                        for b_name, route in matches:
                            broker = self.app.transports[b_name]
                            eff_retries = (
                                route.retries if route.retries is not None else broker.retries
                            )
                            eff_delay = (
                                route.retry_delay
                                if route.retry_delay is not None
                                else broker.retry_delay
                            )
                            eff_dlq = resolve_dlq_topic(topic, route.dlq, broker.dlq)
                            try:
                                ok, value = await invoke_subscription(
                                    route.method,
                                    data,
                                    topic=topic,
                                    exceptions=self._exceptions,
                                    retries=eff_retries,
                                    retry_delay=eff_delay,
                                    dlq=eff_dlq,
                                    publish_dlq=_capture_dlq,
                                )
                                results.append({"broker": b_name, "ok": ok, "result": value})
                                if route.reply:
                                    reply_events.append(
                                        {
                                            "topic": route.reply,
                                            "payload": {"data": value} if ok else value,
                                        }
                                    )
                            except Exception as exc:
                                results.append(
                                    {
                                        "broker": b_name,
                                        "ok": False,
                                        "result": {
                                            "error": str(exc) or type(exc).__name__,
                                            "status": 500,
                                            "code": "INTERNAL_SERVER_ERROR",
                                        },
                                    }
                                )

                overall_ok = all(item["ok"] for item in results)
                out = json.dumps(
                    {
                        "ok": overall_ok,
                        "results": results,
                        "replies": reply_events,
                        "dlq": dlq_events,
                    }
                ).encode("utf-8")
                writer.write(_http_response(200 if overall_ok else 400, out))
                await writer.drain()
                return

            if method == "POST" and path == "/studio/sse-emit":
                try:
                    req_obj = json.loads(body.decode("utf-8")) if body else {}
                    delivered = await self._events.emit(
                        req_obj.get("data", {}),
                        channel=req_obj.get("channel") or None,
                        event=req_obj.get("event") or None,
                    )
                    out = json.dumps({"ok": True, "delivered": delivered}).encode("utf-8")
                    writer.write(_http_response(200, out))
                except (ValueError, json.JSONDecodeError) as exc:
                    out = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                    writer.write(_http_response(400, out))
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
    token_factory: Any = None,
) -> None:
    server = StudioServer(app, host=host, port=port, token_factory=token_factory)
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
        asyncio.run(
            serve_studio(
                app,
                host=resolved_host,
                port=resolved_port,
                token_factory=cfg.studio.token_factory,
            )
        )
    except KeyboardInterrupt:
        print("\n  EventStack Studio stopped.", flush=True)

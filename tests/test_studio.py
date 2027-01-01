import asyncio
import json
import socket
import unittest

from eventstack import (
    EventStack,
    EventStackConfig,
    Guard,
    HTTP,
    HealthCheck,
    MQTT,
    Module,
    RequestContext,
    Roles,
    Studio,
    Subscribe,
    UnauthorizedException,
    UseGuards,
)
from eventstack.api import Controller, Endpoint
from eventstack.cli.studio import StudioServer
from eventstack.testing import expect


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def _raw_http(
    port: int,
    method: str,
    path: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes = b"",
) -> tuple[int, dict[str, str], bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        hdrs = {"Host": f"127.0.0.1:{port}", **(headers or {})}
        if body:
            hdrs["Content-Length"] = str(len(body))
        head = f"{method} {path} HTTP/1.1\r\n" + "".join(
            f"{k}: {v}\r\n" for k, v in hdrs.items()
        ) + "\r\n"
        writer.write(head.encode("ascii") + body)
        await writer.drain()

        raw = await reader.read()
        header_bytes, _, resp_body = raw.partition(b"\r\n\r\n")
        lines = header_bytes.decode("latin-1").split("\r\n")
        status = int(lines[0].split(" ")[1])
        resp_headers: dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                resp_headers[k.strip().lower()] = v.strip()
        return status, resp_headers, resp_body
    finally:
        writer.close()
        await writer.wait_closed()


class StudioTests(unittest.IsolatedAsyncioTestCase):
    def test_studio_config_defaults_and_override(self) -> None:
        cfg_default = EventStackConfig()
        expect(cfg_default.studio.host).equal("127.0.0.1")
        expect(cfg_default.studio.port).equal(4200)

        cfg_custom = EventStackConfig(studio=Studio(port=4321))
        expect(cfg_custom.studio.port).equal(4321)

    async def test_studio_server_serves_ui_schema_health_and_rpc(self) -> None:
        class AuthGuard(Guard):
            def can_activate(self, ctx: RequestContext) -> bool:
                if ctx.headers.get("authorization") != "Bearer secret":
                    raise UnauthorizedException("Missing token")
                return True

        class DbService:
            @HealthCheck("database")
            async def check(self) -> bool:
                return True

        @Controller("users")
        @UseGuards(AuthGuard)
        class UsersController:
            @Endpoint("greet")
            async def greet(self, name: str) -> str:
                return f"Hello, {name}!"

            @Endpoint("admin_only")
            @Roles("admin")
            async def admin_only(self, ctx: RequestContext) -> dict[str, object]:
                return {"role": ctx.user["role"]}

            @Subscribe("orders/created", reply="orders/ack")
            async def on_order(self, order_id: int) -> dict[str, int]:
                return {"received": order_id}

        @Module(providers=[DbService], controllers=[UsersController])
        class AppModule:
            pass

        port = _free_port()
        app = EventStack(
            AppModule,
            EventStackConfig(
                studio=Studio(port=port),
                transports={
                    "api": HTTP(port=8000, sse=True),
                    "broker": MQTT(retries=1, retry_delay=0.0, dlq="{topic}.dlq"),
                },
            ),
        )
        server = StudioServer(app, host="127.0.0.1", port=port)

        async with server.open():
            # 1) GET / serves the bundled Svelte 5 UI HTML
            status, headers, body = await _raw_http(port, "GET", "/")
            expect(status).equal(200)
            expect(headers["content-type"]).contains("text/html")
            expect(body.decode("utf-8")).contains("EventStack Studio")

            # 2) GET /schema returns auto-generated JSON schema
            status, _, body = await _raw_http(port, "GET", "/schema")
            expect(status).equal(200)
            schema = json.loads(body)
            expect(schema["actions"]).contains("users.greet")

            # 3) GET /health and GET /ready work live
            status, _, body = await _raw_http(port, "GET", "/health")
            expect(status).equal(200)
            expect(json.loads(body)["status"]).equal("ok")

            status, _, body = await _raw_http(port, "GET", "/ready")
            expect(status).equal(200)
            expect(json.loads(body)["checks"]["database"]["status"]).equal("up")

            # 4) POST /rpc runs through real guards + dispatcher
            req_bytes = json.dumps(
                {"id": "1", "action": "users.greet", "data": {"name": "Elias"}}
            ).encode("utf-8")
            status_unauth, _, _ = await _raw_http(
                port,
                "POST",
                "/rpc",
                headers={"Content-Type": "application/json"},
                body=req_bytes,
            )
            expect(status_unauth).equal(401)

            status_ok, _, ok_body = await _raw_http(
                port,
                "POST",
                "/rpc",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer secret",
                },
                body=req_bytes,
            )
            expect(status_ok).equal(200)
            expect(json.loads(ok_body)["data"]).equal("Hello, Elias!")

            # 5) POST /studio/emit triggers real @Subscribe handler & captures reply
            emit_bytes = json.dumps(
                {"topic": "orders/created", "broker": "broker", "data": {"order_id": "42"}}
            ).encode("utf-8")
            status_emit, _, emit_body = await _raw_http(
                port,
                "POST",
                "/studio/emit",
                headers={"Content-Type": "application/json"},
                body=emit_bytes,
            )
            expect(status_emit).equal(200)
            emit_json = json.loads(emit_body)
            expect(emit_json["ok"]).is_true()
            expect(emit_json["results"][0]["result"]).equal({"received": 42})
            expect(emit_json["replies"][0]["topic"]).equal("orders/ack")

            # 6) POST /studio/sse-emit works
            sse_bytes = json.dumps(
                {"channel": "news", "event": "ping", "data": {"ok": True}}
            ).encode("utf-8")
            status_sse, _, sse_body = await _raw_http(
                port,
                "POST",
                "/studio/sse-emit",
                headers={"Content-Type": "application/json"},
                body=sse_bytes,
            )
            expect(status_sse).equal(200)
            expect(json.loads(sse_body)["ok"]).is_true()

            # 7) POST /studio/auth generates signed token & sets cookie; roles enforced for real!
            auth_user_status, auth_user_hdrs, auth_user_body = await _raw_http(
                port,
                "POST",
                "/studio/auth",
                headers={"Content-Type": "application/json"},
                body=json.dumps({"role": "user"}).encode("utf-8"),
            )
            expect(auth_user_status).equal(200)
            expect(auth_user_hdrs["set-cookie"]).contains("eventstack_studio_token=")
            user_token = json.loads(auth_user_body)["token"]

            # Cookie with role="user" is rejected on @Roles("admin") with 403!
            admin_req = json.dumps(
                {"id": "a1", "action": "users.admin_only", "data": {}}
            ).encode("utf-8")
            st_403, _, _ = await _raw_http(
                port,
                "POST",
                "/rpc",
                headers={
                    "Content-Type": "application/json",
                    "Cookie": f"eventstack_studio_token={user_token}",
                    "X-Studio-Auth": "1",
                },
                body=admin_req,
            )
            expect(st_403).equal(403)

            # Generate token with role="admin" -> passes with 200 and injects ctx.user!
            _, _, auth_admin_body = await _raw_http(
                port,
                "POST",
                "/studio/auth",
                headers={"Content-Type": "application/json"},
                body=json.dumps({"role": "admin"}).encode("utf-8"),
            )
            admin_token = json.loads(auth_admin_body)["token"]
            st_200, _, body_200 = await _raw_http(
                port,
                "POST",
                "/rpc",
                headers={
                    "Content-Type": "application/json",
                    "Cookie": f"eventstack_studio_token={admin_token}",
                    "X-Studio-Auth": "1",
                },
                body=admin_req,
            )
            expect(st_200).equal(200)
            expect(json.loads(body_200)["data"]).equal({"role": "admin"})

            # X-Studio-Auth: 0 bypasses studio cookie so dev can test 401!
            st_401, _, _ = await _raw_http(
                port,
                "POST",
                "/rpc",
                headers={
                    "Content-Type": "application/json",
                    "Cookie": f"eventstack_studio_token={admin_token}",
                    "X-Studio-Auth": "0",
                },
                body=admin_req,
            )
            expect(st_401).equal(401)


if __name__ == "__main__":
    unittest.main()

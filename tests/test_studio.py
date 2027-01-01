import asyncio
import json
import socket
import unittest

from eventstack import (
    EventStack,
    EventStackConfig,
    Guard,
    HealthCheck,
    Module,
    RequestContext,
    Studio,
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

        @Module(providers=[DbService], controllers=[UsersController])
        class AppModule:
            pass

        port = _free_port()
        app = EventStack(AppModule, EventStackConfig(studio=Studio(port=port)))
        server = StudioServer(app, host="127.0.0.1", port=port)

        async with server.open():
            # 1) GET / serves the bundled Svelte 5 UI HTML
            status, headers, body = await _raw_http(port, "GET", "/")
            expect(status).equal(200)
            expect(headers["content-type"]).contains("text/html")
            expect(body.decode("utf-8")).contains("EventStack Docs")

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


if __name__ == "__main__":
    unittest.main()

import importlib.util
import json
import socket
import unittest

from pydantic import ValidationError

from eventstack import (
    CORS,
    EventStack,
    EventStackConfig,
    HTTP,
    Module,
    UnauthorizedException,
    WebSocket,
)
from eventstack.api import Controller, Endpoint

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None
HAS_WEBSOCKETS = importlib.util.find_spec("websockets") is not None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class CorsConfigTests(unittest.TestCase):
    def test_http_cors_shorthands_and_validation(self) -> None:
        self.assertIsNone(HTTP().cors)
        self.assertIsNone(HTTP(cors=False).cors)

        open_cors = HTTP(cors=True).cors
        assert isinstance(open_cors, CORS)
        self.assertEqual(open_cors.origins, ["*"])
        self.assertFalse(open_cors.credentials)

        list_cors = HTTP(cors=["https://app.example.com/", "http://localhost:3000"]).cors
        assert isinstance(list_cors, CORS)
        self.assertEqual(
            list_cors.origins,
            ["https://app.example.com", "http://localhost:3000"],
        )

        # credentials=True + wildcard "*" must fail fast
        with self.assertRaises(ValidationError):
            CORS(origins=["*"], credentials=True)

        # empty origins must fail
        with self.assertRaises(ValidationError):
            HTTP(cors=[])

        # invalid cors value must fail
        with self.assertRaises(ValidationError):
            HTTP(cors="https://example.com")  # type: ignore[arg-type]

    def test_cors_header_resolution(self) -> None:
        cors = CORS(
            origins=["https://app.example.com"],
            credentials=True,
            allow_headers=["Authorization", "Content-Type"],
            expose_headers=["X-Request-Id"],
            max_age=300,
        )

        allowed = cors.response_headers("https://app.example.com")
        self.assertEqual(
            allowed,
            {
                "Access-Control-Allow-Origin": "https://app.example.com",
                "Vary": "Origin",
                "Access-Control-Allow-Credentials": "true",
                "Access-Control-Expose-Headers": "X-Request-Id",
            },
        )
        self.assertEqual(cors.response_headers("https://evil.example.com"), {})

        preflight = cors.preflight_headers("https://app.example.com")
        self.assertEqual(preflight["Access-Control-Allow-Methods"], "GET, POST, OPTIONS")
        self.assertEqual(
            preflight["Access-Control-Allow-Headers"],
            "Authorization, Content-Type",
        )
        self.assertEqual(preflight["Access-Control-Max-Age"], "300")

        # credentials=True with allow_headers=["*"] echoes requested headers
        echo_cors = CORS(origins=["https://app.example.com"], credentials=True)
        echo_preflight = echo_cors.preflight_headers(
            "https://app.example.com",
            "Authorization, X-Tenant",
        )
        self.assertEqual(
            echo_preflight["Access-Control-Allow-Headers"],
            "Authorization, X-Tenant",
        )

    def test_websocket_origins_config(self) -> None:
        self.assertEqual(WebSocket().resolved_origins(), (False, [None]))
        self.assertEqual(WebSocket(origins=False).resolved_origins(), (False, [None]))
        self.assertEqual(WebSocket(origins=True).resolved_origins(), (True, None))
        self.assertEqual(WebSocket(origins=["*"]).resolved_origins(), (True, None))
        self.assertEqual(
            WebSocket(origins=["https://app.example.com/"]).resolved_origins(),
            (False, [None, "https://app.example.com"]),
        )

        with self.assertRaises(ValidationError):
            WebSocket(origins=[])


@unittest.skipUnless(HAS_AIOHTTP, "aiohttp extra not installed")
class HttpCorsIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_http_cors_preflight_post_errors_and_sse(self) -> None:
        import aiohttp

        @Controller("demo")
        class DemoController:
            @Endpoint("ping")
            async def ping(self) -> str:
                return "pong"

            @Endpoint("secret")
            async def secret(self) -> str:
                raise UnauthorizedException("No access")

        @Module(controllers=[DemoController])
        class AppModule:
            pass

        port = _free_port()
        config = EventStackConfig(
            transports={
                "api": HTTP(
                    port=port,
                    sse=True,
                    cors=CORS(
                        origins=["https://app.example.com"],
                        credentials=True,
                        expose_headers=["X-Trace"],
                    ),
                )
            }
        )
        app = EventStack(AppModule, config)

        async with app.lifespan(), aiohttp.ClientSession() as session:
            base = f"http://127.0.0.1:{port}"

            # 1) OPTIONS preflight for allowed origin -> 204 + headers
            async with session.options(
                f"{base}/rpc",
                headers={
                    "Origin": "https://app.example.com",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "Authorization, Content-Type",
                },
            ) as resp:
                self.assertEqual(resp.status, 204)
                self.assertEqual(
                    resp.headers.get("Access-Control-Allow-Origin"),
                    "https://app.example.com",
                )
                self.assertEqual(
                    resp.headers.get("Access-Control-Allow-Credentials"),
                    "true",
                )
                self.assertEqual(
                    resp.headers.get("Access-Control-Allow-Headers"),
                    "Authorization, Content-Type",
                )

            # 2) OPTIONS preflight for disallowed origin -> no Allow-Origin header
            async with session.options(
                f"{base}/rpc",
                headers={"Origin": "https://evil.example.com"},
            ) as resp:
                self.assertEqual(resp.status, 204)
                self.assertIsNone(resp.headers.get("Access-Control-Allow-Origin"))

            # 3) POST /rpc success + error responses both include CORS headers
            async with session.post(
                f"{base}/rpc",
                headers={"Origin": "https://app.example.com"},
                json={"id": "1", "action": "demo.ping", "data": {}},
            ) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(
                    resp.headers.get("Access-Control-Allow-Origin"),
                    "https://app.example.com",
                )
                body = await resp.json()
                self.assertEqual(body["data"], "pong")

            async with session.post(
                f"{base}/rpc",
                headers={"Origin": "https://app.example.com"},
                json={"id": "2", "action": "demo.secret", "data": {}},
            ) as resp:
                self.assertEqual(resp.status, 401)
                self.assertEqual(
                    resp.headers.get("Access-Control-Allow-Origin"),
                    "https://app.example.com",
                )

            # 4) SSE /events also includes CORS headers
            async with session.get(
                f"{base}/events",
                headers={"Origin": "https://app.example.com"},
            ) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(
                    resp.headers.get("Access-Control-Allow-Origin"),
                    "https://app.example.com",
                )


@unittest.skipUnless(HAS_WEBSOCKETS, "websockets extra not installed")
class WebSocketOriginsIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_websocket_allows_configured_origin_and_blocks_others(self) -> None:
        from websockets.asyncio.client import connect
        from websockets.exceptions import InvalidStatus

        @Controller("demo")
        class DemoController:
            @Endpoint("ping")
            async def ping(self) -> str:
                return "pong"

        @Module(controllers=[DemoController])
        class AppModule:
            pass

        port = _free_port()
        config = EventStackConfig(
            transports={
                "ws": WebSocket(port=port, origins=["https://app.example.com"]),
            }
        )
        app = EventStack(AppModule, config)

        async with app.lifespan():
            url = f"ws://127.0.0.1:{port}"

            # Allowed browser origin succeeds
            async with connect(url, origin="https://app.example.com", proxy=None) as ws:
                await ws.send(json.dumps({"id": "1", "action": "demo.ping", "data": {}}))
                reply = json.loads(await ws.recv())
                self.assertEqual(reply["data"], "pong")

            # Disallowed browser origin is rejected during handshake (403)
            with self.assertRaises(InvalidStatus):
                async with connect(url, origin="https://evil.example.com", proxy=None):
                    pass


if __name__ == "__main__":
    unittest.main()

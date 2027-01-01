import asyncio
import importlib.util
import json
import socket
import unittest

from pydantic import ValidationError

from eventstack import EventStack, EventStackConfig, GRPC, HTTP, Module, WebSocket
from eventstack.api import ApiRequest, Controller, Dispatcher, Endpoint
from eventstack.testing import TestStack, expect

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None
HAS_WEBSOCKETS = importlib.util.find_spec("websockets") is not None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class LimitsConfigAndDispatcherTests(unittest.IsolatedAsyncioTestCase):
    def test_defaults_and_validation(self) -> None:
        http = HTTP()
        expect(http.max_body_size).equal(1024 * 1024)
        expect(http.timeout).equal(30.0)
        expect(HTTP(timeout=None).timeout).is_none()

        ws = WebSocket()
        expect(ws.max_message_size).equal(1024 * 1024)
        expect(ws.timeout).equal(30.0)
        expect(GRPC().timeout).equal(30.0)

        with self.assertRaises(ValidationError):
            HTTP(max_body_size=0)
        with self.assertRaises(ValidationError):
            HTTP(timeout=0)
        with self.assertRaises(ValidationError):
            HTTP(timeout=-5.0)
        with self.assertRaises(ValidationError):
            WebSocket(max_message_size=0)

    async def test_dispatcher_request_timeout_returns_408(self) -> None:
        @Controller("work")
        class WorkController:
            @Endpoint("fast")
            async def fast(self) -> str:
                return "done"

            @Endpoint("slow")
            async def slow(self) -> str:
                await asyncio.sleep(0.5)
                return "too-late"

        @Module(controllers=[WorkController])
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            dispatcher = stack.get(Dispatcher)

            fast_res = await dispatcher.dispatch(
                ApiRequest(id="1", action="work.fast", data={}),
                timeout=1.0,
            )
            expect(fast_res).ok("done")

            slow_res = await dispatcher.dispatch(
                ApiRequest(id="2", action="work.slow", data={}),
                timeout=0.05,
            )
            expect(slow_res).error(
                "Request timed out after 0.05s",
                status=408,
                code="REQUEST_TIMEOUT",
            )


@unittest.skipUnless(HAS_WEBSOCKETS, "websockets extra not installed")
class WebSocketTimeoutIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_websocket_enforces_request_timeout(self) -> None:
        from websockets.asyncio.client import connect

        @Controller("jobs")
        class JobsController:
            @Endpoint("hang")
            async def hang(self) -> str:
                await asyncio.sleep(0.5)
                return "never"

        @Module(controllers=[JobsController])
        class AppModule:
            pass

        port = _free_port()
        config = EventStackConfig(transports={"ws": WebSocket(port=port, timeout=0.05)})
        app = EventStack(AppModule, config)

        async with app.lifespan():
            async with connect(f"ws://127.0.0.1:{port}", proxy=None) as ws:
                await ws.send(json.dumps({"id": "1", "action": "jobs.hang", "data": {}}))
                reply = json.loads(await ws.recv())
                expect(reply["success"]).is_false()
                expect(reply["status"]).equal(408)
                expect(reply["code"]).equal("REQUEST_TIMEOUT")


@unittest.skipUnless(HAS_AIOHTTP, "aiohttp extra not installed")
class HttpLimitsIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_http_enforces_max_body_size_and_timeout(self) -> None:
        import aiohttp

        @Controller("jobs")
        class JobsController:
            @Endpoint("echo")
            async def echo(self, text: str) -> str:
                return text

            @Endpoint("hang")
            async def hang(self) -> str:
                await asyncio.sleep(0.5)
                return "never"

        @Module(controllers=[JobsController])
        class AppModule:
            pass

        port = _free_port()
        config = EventStackConfig(
            transports={"api": HTTP(port=port, max_body_size=128, timeout=0.05)}
        )
        app = EventStack(AppModule, config)

        async with app.lifespan(), aiohttp.ClientSession() as session:
            base = f"http://127.0.0.1:{port}"

            # Body > 128 bytes -> 413 PAYLOAD_TOO_LARGE
            async with session.post(
                f"{base}/rpc",
                json={"id": "1", "action": "jobs.echo", "data": {"text": "x" * 300}},
            ) as resp:
                self.assertEqual(resp.status, 413)
                body = await resp.json()
                expect(body["code"]).equal("PAYLOAD_TOO_LARGE")

            # Slow handler -> 408 REQUEST_TIMEOUT
            async with session.post(
                f"{base}/rpc",
                json={"id": "2", "action": "jobs.hang", "data": {}},
            ) as resp:
                self.assertEqual(resp.status, 408)
                body = await resp.json()
                expect(body["code"]).equal("REQUEST_TIMEOUT")


if __name__ == "__main__":
    unittest.main()

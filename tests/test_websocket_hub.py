import asyncio
import importlib.util
import json
import socket
import unittest

from pydantic import ValidationError

from eventstack import (
    EventStack,
    EventStackConfig,
    Guard,
    Module,
    RequestContext,
    UnauthorizedException,
    WebSocket,
    WebSocketHub,
)
from eventstack.api import Controller, Endpoint
from eventstack.testing import expect

HAS_WEBSOCKETS = importlib.util.find_spec("websockets") is not None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class WebSocketConfigTests(unittest.TestCase):
    def test_ping_and_guard_validation(self) -> None:
        ws = WebSocket()
        expect(ws.ping_interval).equal(20.0)
        expect(ws.ping_timeout).equal(20.0)
        expect(WebSocket(ping_interval=None, ping_timeout=None).ping_interval).is_none()

        with self.assertRaises(ValidationError):
            WebSocket(ping_interval=0)
        with self.assertRaises(ValidationError):
            WebSocket(ping_timeout=-1)
        with self.assertRaises(ValidationError):
            WebSocket(guards=["not-a-guard"])


@unittest.skipUnless(HAS_WEBSOCKETS, "websockets extra not installed")
class WebSocketHubAndGuardsTests(unittest.IsolatedAsyncioTestCase):
    async def test_rooms_push_broadcast_and_cleanup(self) -> None:
        from websockets.asyncio.client import connect

        @Controller("chat")
        class ChatController:
            def __init__(self, hub: WebSocketHub) -> None:
                self.hub = hub

            @Endpoint("join")
            async def join(self, room: str, ctx: RequestContext) -> dict[str, object]:
                self.hub.join(ctx.state["ws"], room)
                return {"joined": room}

            @Endpoint("send")
            async def send(self, room: str, text: str) -> dict[str, int]:
                delivered = await self.hub.emit(
                    {"room": room, "text": text},
                    room=room,
                    event="chat.message",
                )
                return {"delivered": delivered}

        @Module(controllers=[ChatController])
        class AppModule:
            pass

        port = _free_port()
        config = EventStackConfig(transports={"ws": WebSocket(port=port)})
        app = EventStack(AppModule, config)
        hub = app.container.resolve(WebSocketHub)

        async with app.lifespan():
            url = f"ws://127.0.0.1:{port}"
            async with (
                connect(url, proxy=None) as ws1,
                connect(url, proxy=None) as ws2,
            ):
                # ws1 joins "general", ws2 does not
                await ws1.send(json.dumps({"id": "1", "action": "chat.join", "data": {"room": "general"}}))
                join_reply = json.loads(await ws1.recv())
                expect(join_reply["data"]).equal({"joined": "general"})

                # ws2 triggers room emit -> ws1 receives server-pushed event
                await ws2.send(
                    json.dumps(
                        {"id": "2", "action": "chat.send", "data": {"room": "general", "text": "hello"}}
                    )
                )
                send_reply = json.loads(await ws2.recv())
                expect(send_reply["data"]).equal({"delivered": 1})

                pushed = json.loads(await asyncio.wait_for(ws1.recv(), timeout=1.0))
                expect(pushed).equal(
                    {"event": "chat.message", "data": {"room": "general", "text": "hello"}}
                )

                # Broadcast reaches BOTH ws1 and ws2
                delivered = await hub.broadcast({"notice": "maintenance"}, event="system")
                expect(delivered).equal(2)
                for ws in (ws1, ws2):
                    msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=1.0))
                    expect(msg).equal({"event": "system", "data": {"notice": "maintenance"}})

            # Give server loop a tick to process disconnects and clean up rooms
            await asyncio.sleep(0.05)
            expect(len(hub.connections)).equal(0)
            expect(len(hub._rooms)).equal(0)

    async def test_connection_guard_rejects_unauthorized_and_allows_valid(self) -> None:
        from websockets.asyncio.client import connect
        from websockets.exceptions import ConnectionClosed

        class WsAuthGuard(Guard):
            def can_activate(self, ctx: RequestContext) -> bool:
                if ctx.headers.get("authorization") != "Bearer valid":
                    raise UnauthorizedException("Missing WS token")
                return True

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
            transports={"ws": WebSocket(port=port, guards=[WsAuthGuard])}
        )
        app = EventStack(AppModule, config)

        async with app.lifespan():
            url = f"ws://127.0.0.1:{port}"

            # Unauthorized client gets closed with code 4401
            async with connect(url, proxy=None) as ws_bad:
                with self.assertRaises(ConnectionClosed) as ctx:
                    await ws_bad.recv()
                expect(ctx.exception.rcvd.code).equal(4401)

            # Authorized client works normally
            async with connect(
                url,
                additional_headers={"Authorization": "Bearer valid"},
                proxy=None,
            ) as ws_ok:
                await ws_ok.send(json.dumps({"id": "1", "action": "demo.ping", "data": {}}))
                reply = json.loads(await ws_ok.recv())
                expect(reply["data"]).equal("pong")


if __name__ == "__main__":
    unittest.main()

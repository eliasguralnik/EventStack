import importlib.util
import socket
import unittest

from pydantic import ValidationError

from eventstack import (
    EventStack,
    EventStackConfig,
    Events,
    ForbiddenException,
    Guard,
    HTTP,
    Module,
    RequestContext,
    UnauthorizedException,
)
from eventstack.testing import expect

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class SseEventsTests(unittest.IsolatedAsyncioTestCase):
    async def test_broadcast_and_channel_routing_with_named_events(self) -> None:
        events = Events()

        async with (
            events.listen() as q_all,
            events.listen(["user:1"]) as q_user1,
            events.listen(["user:2", "news"]) as q_user2,
        ):
            # 1) Targeted channel emit -> only user:1 gets it
            count = await events.emit(
                {"order_id": 42},
                channel="user:1",
                event="order.updated",
                event_id="evt-1",
            )
            expect(count).equal(1)
            expect(q_all.empty()).is_true()
            expect(q_user2.empty()).is_true()
            frame = q_user1.get_nowait()
            expect(frame).equal(
                b'id: evt-1\nevent: order.updated\ndata: {"order_id": 42}\n\n'
            )

            # 2) Multi-channel listener receives on second channel
            count_news = await events.emit({"headline": "v0.7"}, channel="news")
            expect(count_news).equal(1)
            expect(q_user2.get_nowait()).equal(b'data: {"headline": "v0.7"}\n\n')

            # 3) Broadcast (no channel) reaches ALL listeners
            count_all = await events.emit({"msg": "hi"})
            expect(count_all).equal(3)
            for q in (q_all, q_user1, q_user2):
                expect(q.get_nowait()).equal(b'data: {"msg": "hi"}\n\n')

            # 4) Emitting to unknown/empty channel is a no-op
            expect(await events.emit({"x": 1}, channel="nobody")).equal(0)

        # After exiting listen(), all channels and listeners are cleaned up (zero leaks)
        expect(len(events.listeners)).equal(0)
        expect(len(events._channels)).equal(0)
        expect(len(events._queue_channels)).equal(0)

    async def test_slow_client_backpressure_disconnects_and_cleans_channels(self) -> None:
        events = Events()
        async with events.listen(["stream"]) as q:
            for i in range(64):
                await events.emit({"i": i}, channel="stream")
            # 65th message triggers slow-client disconnect
            await events.emit({"i": 64}, channel="stream")
            expect(len(events.listeners)).equal(0)
            expect(len(events._channels)).equal(0)
            # Last sentinel in queue is None
            items = [q.get_nowait() for _ in range(q.qsize())]
            expect(items[-1]).is_none()

    async def test_invalid_sse_header_newlines_rejected(self) -> None:
        events = Events()
        with self.assertRaises(ValueError):
            await events.emit({"a": 1}, event="bad\nevent")
        with self.assertRaises(ValueError):
            await events.emit({"a": 1}, event_id="bad\rid")

    def test_http_sse_guards_validation(self) -> None:
        class AllowGuard(Guard):
            def can_activate(self, ctx: RequestContext) -> bool:
                return True

        http = HTTP(sse=True, sse_guards=[AllowGuard])
        expect(http.sse_guards).equal([AllowGuard])

        with self.assertRaises(ValidationError):
            HTTP(sse=True, sse_guards=["not-a-guard"])


@unittest.skipUnless(HAS_AIOHTTP, "aiohttp extra not installed")
class HttpSseGuardsIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_sse_guards_block_unauthorized_and_wrong_channel(self) -> None:
        import aiohttp

        class AuthGuard(Guard):
            def can_activate(self, ctx: RequestContext) -> bool:
                token = ctx.headers.get("authorization")
                if token != "Bearer user-7":
                    raise UnauthorizedException("Missing token")
                ctx.user = {"id": "7"}
                return True

        class ChannelGuard(Guard):
            def can_activate(self, ctx: RequestContext) -> bool:
                for ch in ctx.data["channels"]:
                    if ch.startswith("user:") and ch != f"user:{ctx.user['id']}":
                        raise ForbiddenException("Not your channel")
                return True

        @Module()
        class AppModule:
            pass

        port = _free_port()
        config = EventStackConfig(
            transports={
                "api": HTTP(
                    port=port,
                    sse=True,
                    sse_guards=[AuthGuard, ChannelGuard],
                )
            }
        )
        app = EventStack(AppModule, config)

        async with app.lifespan(), aiohttp.ClientSession() as session:
            base = f"http://127.0.0.1:{port}"

            # Missing token -> 401
            async with session.get(f"{base}/events?channel=user:7") as resp:
                self.assertEqual(resp.status, 401)

            # Wrong user channel -> 403
            async with session.get(
                f"{base}/events?channel=user:42",
                headers={"Authorization": "Bearer user-7"},
            ) as resp:
                self.assertEqual(resp.status, 403)

            # Own channel -> 200 stream opens
            async with session.get(
                f"{base}/events?channel=user:7",
                headers={"Authorization": "Bearer user-7"},
            ) as resp:
                self.assertEqual(resp.status, 200)


if __name__ == "__main__":
    unittest.main()

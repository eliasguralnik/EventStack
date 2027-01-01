"""HTTP RPC transport and Server-Sent Events (SSE) fanout."""
import asyncio
import json
from contextlib import asynccontextmanager

from pydantic import ValidationError

from ..api.dispatcher import Dispatcher
from ..api.dto import ApiRequest
from .base import Port, Server


class Events:
    """Process-local SSE fanout. Slow clients are disconnected."""
    def __init__(self):
        self.listeners = set()

    async def emit(self, data):
        frame = f"data: {json.dumps(data, allow_nan=False)}\n\n".encode()
        for queue in tuple(self.listeners):
            if queue.full():
                self.listeners.discard(queue)
                queue.get_nowait()
                queue.put_nowait(None)
            else:
                queue.put_nowait(frame)

    async def stream(self, request):
        from aiohttp import web
        response = web.StreamResponse(headers={
            "Content-Type": "text/event-stream", "Cache-Control": "no-cache",
        })
        queue = asyncio.Queue(maxsize=64)
        self.listeners.add(queue)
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
        finally:
            self.listeners.discard(queue)
        return response


@asynccontextmanager
async def http_server(settings, container, name=None):
    from aiohttp import web
    dispatcher = container.resolve(Dispatcher)

    async def call(request):
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        try:
            message = ApiRequest.model_validate_json(await request.read())
        except ValidationError:
            raise web.HTTPBadRequest(text="Invalid request") from None
        result = await dispatcher.dispatch(
            message,
            transport=name,
            transport_type=type(settings),
            headers=dict(request.headers),
        )
        status = 200 if result.success else (
            result.status or (404 if result.error == "Endpoint not found" else 500)
        )
        return web.Response(text=result.model_dump_json(), status=status, content_type="application/json")

    app = web.Application()
    app.router.add_post("/rpc", call)
    if settings.sse:
        app.router.add_get("/events", container.resolve(Events).stream)
    runner = web.AppRunner(app, shutdown_timeout=1, handler_cancellation=True)
    try:
        await runner.setup()
        await web.TCPSite(runner, settings.host, settings.port).start()
        yield runner
    finally:
        await runner.cleanup()


class HTTP(Server):
    port: Port = 8000
    sse: bool = False

    @asynccontextmanager
    async def open(self, app, name):
        async with http_server(self, app.container, name=name) as runner:
            yield runner

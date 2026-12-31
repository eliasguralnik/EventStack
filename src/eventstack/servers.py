import asyncio
import json
from contextlib import asynccontextmanager

from pydantic import ValidationError

from .api import ApiRequest, Dispatcher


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
async def http_server(settings, container):
    from aiohttp import web
    dispatcher = container.resolve(Dispatcher)

    async def call(request):
        if request.content_type != "application/json":
            raise web.HTTPUnsupportedMediaType()
        try:
            message = ApiRequest.model_validate_json(await request.read())
        except ValidationError:
            raise web.HTTPBadRequest(text="Invalid request") from None
        result = await dispatcher.dispatch(message)
        status = 200 if result.success else 404 if result.error == "Endpoint not found" else 500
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


@asynccontextmanager
async def grpc_server(settings, container):
    import grpc
    dispatcher = container.resolve(Dispatcher)

    async def call(data, context):
        try:
            message = ApiRequest.model_validate_json(data)
        except ValidationError:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Invalid request")
        result = await dispatcher.dispatch(message)
        return result.model_dump_json().encode()

    server = grpc.aio.server()
    server.add_generic_rpc_handlers((grpc.method_handlers_generic_handler(
        "eventstack.Dispatcher", {"Call": grpc.unary_unary_rpc_method_handler(call)}
    ),))
    try:
        server.add_insecure_port(f"{settings.host}:{settings.port}")
        await server.start()
        yield server
    finally:
        await server.stop(1)

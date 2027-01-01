"""gRPC RPC transport and server."""
from contextlib import asynccontextmanager

from pydantic import ValidationError

from ..api.dispatcher import Dispatcher
from ..api.dto import ApiRequest
from .base import Port, Server


@asynccontextmanager
async def grpc_server(settings, container, name=None):
    import grpc
    dispatcher = container.resolve(Dispatcher)

    async def call(data, context):
        try:
            message = ApiRequest.model_validate_json(data)
        except ValidationError:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Invalid request")
        metadata = context.invocation_metadata()
        grpc_headers = {str(k): str(v) for k, v in metadata} if metadata else None
        result = await dispatcher.dispatch(
            message,
            transport=name,
            transport_type=type(settings),
            headers=grpc_headers,
            timeout=settings.timeout,
        )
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
        await server.stop(settings.shutdown_timeout)


class GRPC(Server):
    port: Port = 50051

    @asynccontextmanager
    async def open(self, app, name):
        async with grpc_server(self, app.container, name=name) as server:
            yield server

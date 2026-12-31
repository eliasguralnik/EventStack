"""WebSocket RPC transport and server."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING

from pydantic import ValidationError

from ..api.dispatcher import Dispatcher
from ..api.dto import ApiRequest, ApiResponse
from ..lifecycle import OnShutdown, OnStartup
from .base import Port, Server

if TYPE_CHECKING:
    from websockets.asyncio.server import Server as WSServer, ServerConnection


logger = logging.getLogger(__name__)


class WebSocketServer:
    def __init__(
        self,
        dispatcher: Dispatcher,
        *,
        transport_name: str | None = None,
        transport_type: type | None = None,
    ) -> None:
        self.dispatcher = dispatcher
        self._transport_name = transport_name
        self._transport_type = transport_type
        self._server: WSServer | None = None

    @OnStartup()
    async def on_startup(self) -> None:
        await self.start()

    async def start(
        self,
        host: str = "127.0.0.1",
        port: int = 8765,
    ) -> None:

        if self._server is not None:
            return

        from websockets.asyncio.server import serve

        self._server = await serve(
            self._handle_connection,
            host,
            port,
            origins=[None],
            max_size=1024 * 1024,
        )

        logger.info(
            "WebSocket server listening on ws://%s:%s",
            host,
            port,
        )

    @OnShutdown()
    async def stop(self) -> None:
        if self._server is None:
            return

        self._server.close()
        await self._server.wait_closed()

        self._server = None

        logger.info("WebSocket server stopped")

    async def _handle_connection(
        self,
        connection: ServerConnection,
    ) -> None:

        from websockets.exceptions import ConnectionClosed

        logger.info(
            "Client connected: %s",
            connection.remote_address,
        )

        try:
            async for message in connection:
                if not isinstance(message, str):
                    await connection.close(
                        code=1003,
                        reason="Only JSON text messages supported",
                    )
                    return

                response = await self._handle_message(message)

                await connection.send(response.model_dump_json())

        except ConnectionClosed:
            pass

        finally:
            logger.info(
                "Client disconnected: %s",
                connection.remote_address,
            )

    async def _handle_message(self, message: str) -> ApiResponse:
        try:
            request = ApiRequest.model_validate_json(message)

        except ValidationError:
            return ApiResponse(
                id="",
                success=False,
                error="Invalid request",
            )

        return await self.dispatcher.dispatch(
            request,
            transport=self._transport_name,
            transport_type=self._transport_type,
        )


class WebSocket(Server):
    port: Port = 8765

    @asynccontextmanager
    async def open(self, app, name):
        server = WebSocketServer(
            app.container.resolve(Dispatcher),
            transport_name=name,
            transport_type=type(self),
        )
        await server.start(self.host, self.port)
        try:
            yield server
        finally:
            await server.stop()

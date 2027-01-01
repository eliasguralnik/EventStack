"""WebSocket RPC transport, server-push hub (rooms), and connection guards."""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from pydantic import Field, ValidationError, field_validator

from ..api.dispatcher import Dispatcher
from ..api.dto import ApiRequest, ApiResponse
from ..exceptions import EventStackException
from ..guards import Guard, GuardRegistry, Headers, RequestContext, set_request_context
from ..lifecycle import OnShutdown, OnStartup
from ..logger import Logger
from .base import Port, Server

if TYPE_CHECKING:
    from websockets.asyncio.server import Server as WSServer, ServerConnection

    from ..core.container import Container


logger = Logger("WebSocket")


class WebSocketHub:
    """Process-local WebSocket connection registry with rooms and server-push."""

    def __init__(self) -> None:
        self.connections: set[Any] = set()
        self._rooms: dict[str, set[Any]] = {}
        self._conn_rooms: dict[Any, set[str]] = {}

    def register(self, connection: Any) -> None:
        self.connections.add(connection)
        self._conn_rooms.setdefault(connection, set())

    def unregister(self, connection: Any) -> None:
        self.connections.discard(connection)
        for room in self._conn_rooms.pop(connection, ()):
            members = self._rooms.get(room)
            if members is not None:
                members.discard(connection)
                if not members:
                    self._rooms.pop(room, None)

    def join(self, connection: Any, room: str) -> None:
        if not isinstance(room, str) or not room.strip():
            raise ValueError("Room name must be a non-empty string")
        key = room.strip()
        if connection not in self.connections:
            self.register(connection)
        self._rooms.setdefault(key, set()).add(connection)
        self._conn_rooms[connection].add(key)

    def leave(self, connection: Any, room: str) -> None:
        key = room.strip()
        rooms = self._conn_rooms.get(connection)
        if rooms is not None:
            rooms.discard(key)
        members = self._rooms.get(key)
        if members is not None:
            members.discard(connection)
            if not members:
                self._rooms.pop(key, None)

    def rooms_of(self, connection: Any) -> tuple[str, ...]:
        return tuple(sorted(self._conn_rooms.get(connection, ())))

    @staticmethod
    def _encode(data: Any, *, event: str | None = None) -> str:
        payload: dict[str, Any] = {"data": data}
        if event is not None:
            payload["event"] = event
        return json.dumps(payload, allow_nan=False)

    async def send(
        self,
        connection: Any,
        data: Any,
        *,
        event: str | None = None,
    ) -> bool:
        frame = self._encode(data, event=event)
        try:
            await connection.send(frame)
            return True
        except Exception:
            self.unregister(connection)
            return False

    async def emit(
        self,
        data: Any,
        *,
        room: str | None = None,
        event: str | None = None,
    ) -> int:
        """Push a JSON message to all clients in ``room``, or broadcast if ``room`` is None."""
        frame = self._encode(data, event=event)
        targets = (
            tuple(self._rooms.get(room, ()))
            if room is not None
            else tuple(self.connections)
        )
        delivered = 0
        for conn in targets:
            try:
                await conn.send(frame)
                delivered += 1
            except Exception:
                self.unregister(conn)
        return delivered

    async def broadcast(self, data: Any, *, event: str | None = None) -> int:
        """Broadcast a JSON message to all connected WebSocket clients."""
        return await self.emit(data, event=event)


class WebSocketServer:
    def __init__(
        self,
        dispatcher: Dispatcher,
        *,
        transport_name: str | None = None,
        transport_type: type | None = None,
        origins: list[str | None] | None = None,
        allow_all_origins: bool = False,
        max_message_size: int = 1024 * 1024,
        timeout: float | None = None,
        ping_interval: float | None = 20.0,
        ping_timeout: float | None = 20.0,
        hub: WebSocketHub | None = None,
        guards: tuple[type[Guard] | Guard, ...] = (),
        guard_registry: GuardRegistry | None = None,
        container: Container | None = None,
    ) -> None:
        self.dispatcher = dispatcher
        self._transport_name = transport_name
        self._transport_type = transport_type
        self._origins = None if allow_all_origins else (origins if origins is not None else [None])
        self._max_message_size = max_message_size
        self._timeout = timeout
        self._ping_interval = ping_interval
        self._ping_timeout = ping_timeout
        self._hub = hub
        self._guards = guards
        self._guard_registry = guard_registry
        self._container = container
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
            origins=self._origins,
            max_size=self._max_message_size,
            ping_interval=self._ping_interval,
            ping_timeout=self._ping_timeout,
        )

        logger.debug(f"WebSocket server listening on ws://{host}:{port}")

    @OnShutdown()
    async def stop(self) -> None:
        if self._server is None:
            return

        self._server.close()
        await self._server.wait_closed()

        self._server = None

        logger.debug("WebSocket server stopped")

    async def _handle_connection(
        self,
        connection: ServerConnection,
    ) -> None:

        from websockets.exceptions import ConnectionClosed

        ws_headers: dict[str, str] | None = None
        req = getattr(connection, "request", None)
        if req is not None and getattr(req, "headers", None) is not None:
            ws_headers = dict(req.headers)

        if self._guards:
            registry = self._guard_registry or GuardRegistry()
            ctx = RequestContext(
                action="ws.connect",
                request_id=uuid4().hex[:8],
                transport=self._transport_name or "websocket",
                headers=Headers(ws_headers or {}),
                data={},
                state={"ws": connection},
            )
            try:
                with set_request_context(ctx):
                    if self._container is not None:
                        async with self._container.scope():
                            await registry.execute(
                                self._guards,
                                ctx,
                                container=self._container,
                                is_public=True,
                            )
                    else:
                        await registry.execute(
                            self._guards,
                            ctx,
                            container=None,
                            is_public=True,
                        )
            except EventStackException as exc:
                close_code = 4401 if exc.status == 401 else 4403
                await connection.close(code=close_code, reason=exc.message[:120])
                return

        logger.info("Client connected", address=connection.remote_address)
        if self._hub is not None:
            self._hub.register(connection)

        try:
            async for message in connection:
                if not isinstance(message, str):
                    await connection.close(
                        code=1003,
                        reason="Only JSON text messages supported",
                    )
                    return

                response = await self._handle_message(
                    message,
                    headers=ws_headers,
                    connection=connection,
                )

                await connection.send(response.model_dump_json())

        except ConnectionClosed:
            pass

        finally:
            if self._hub is not None:
                self._hub.unregister(connection)
            logger.info("Client disconnected", address=connection.remote_address)

    async def _handle_message(
        self,
        message: str,
        *,
        headers: dict[str, str] | None = None,
        connection: Any = None,
    ) -> ApiResponse:
        try:
            request = ApiRequest.model_validate_json(message)

        except ValidationError:
            return ApiResponse(
                id="",
                success=False,
                error="Invalid request",
            )

        state = {"ws": connection} if connection is not None else None
        return await self.dispatcher.dispatch(
            request,
            transport=self._transport_name,
            transport_type=self._transport_type,
            headers=headers,
            timeout=self._timeout,
            state=state,
        )


class WebSocket(Server):
    port: Port = 8765
    origins: list[str] | bool | None = None
    max_message_size: int = Field(default=1024 * 1024, ge=1)
    ping_interval: float | None = Field(default=20.0, gt=0)
    ping_timeout: float | None = Field(default=20.0, gt=0)
    guards: list[Any] = Field(default_factory=list)

    @field_validator("origins", mode="before")
    @classmethod
    def validate_origins(cls, value: Any) -> Any:
        if value is None or value is False:
            return None
        if value is True:
            return True
        if isinstance(value, (list, tuple)):
            if not value:
                raise ValueError("WebSocket origins list must not be empty")
            cleaned: list[str] = []
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    raise ValueError(f"WebSocket origin must be a non-empty string, got {item!r}")
                entry = item.strip()
                cleaned.append("*" if entry == "*" else entry.rstrip("/"))
            return cleaned
        raise ValueError("origins must be True, False, None, or a list of origin strings")

    @field_validator("guards", mode="before")
    @classmethod
    def validate_guards(cls, entries: Any) -> Any:
        if isinstance(entries, (list, tuple)):
            for entry in entries:
                is_cls = isinstance(entry, type) and issubclass(entry, Guard)
                if not is_cls and not isinstance(entry, Guard):
                    raise ValueError(
                        f"WebSocket guards entry must be a Guard subclass or instance, got {entry!r}"
                    )
        return entries

    def resolved_origins(self) -> tuple[bool, list[str | None] | None]:
        """Return ``(allow_all, origins_list)`` for the underlying WebSocket server."""
        if self.origins is True or (isinstance(self.origins, list) and "*" in self.origins):
            return True, None
        if isinstance(self.origins, list):
            return False, [None, *self.origins]
        return False, [None]

    @asynccontextmanager
    async def open(self, app, name):
        allow_all, allowed_origins = self.resolved_origins()
        hub = app.container.resolve(WebSocketHub) if app.container.has(WebSocketHub) else None
        guard_registry = (
            app.container.resolve(GuardRegistry)
            if app.container.has(GuardRegistry)
            else GuardRegistry()
        )
        server = WebSocketServer(
            app.container.resolve(Dispatcher),
            transport_name=name,
            transport_type=type(self),
            origins=allowed_origins,
            allow_all_origins=allow_all,
            max_message_size=self.max_message_size,
            timeout=self.timeout,
            ping_interval=self.ping_interval,
            ping_timeout=self.ping_timeout,
            hub=hub,
            guards=tuple(self.guards),
            guard_registry=guard_registry,
            container=app.container,
        )
        await server.start(self.host, self.port)
        try:
            yield server
        finally:
            await server.stop()

"""Shared transport base classes and field constraints."""
from contextlib import asynccontextmanager
from typing import Annotated

from pydantic import Field

from ..environment import EnvironmentSettings
from ..exceptions import ExceptionRegistry
from ..messaging.subscriber import bind

Port = Annotated[int, Field(ge=1, le=65535)]
Name = Annotated[str, Field(pattern=r"^\S+$")]
Host = Annotated[str, Field(pattern=r"^[^\s/@?#:]+$")]


class Server(EnvironmentSettings):
    host: Host = "127.0.0.1"
    timeout: float | None = Field(default=30.0, gt=0)


class Broker(EnvironmentSettings):
    retries: int = Field(default=0, ge=0)
    retry_delay: float = Field(default=0.5, ge=0)
    dlq: str | None = None

    def subscriber(self, client, topic):
        return client.subscriber(topic)

    @asynccontextmanager
    async def open(self, app, name):
        client = self.client()
        exceptions = app.container.resolve(ExceptionRegistry)
        for route in app.subscriptions[name]:
            bind(self, client, route, exceptions=exceptions)
        try:
            await client.start()
            app.publisher._clients[name] = client
            try:
                yield client
            finally:
                app.publisher._clients.pop(name, None)
        finally:
            await client.stop()

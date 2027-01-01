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


class Broker(EnvironmentSettings):
    def subscriber(self, client, topic):
        return client.subscriber(topic)

    @asynccontextmanager
    async def open(self, app, name):
        client = self.client()
        exceptions = app.container.resolve(ExceptionRegistry)
        for topic, reply, method in app.subscriptions[name]:
            bind(self, client, topic, reply, method, exceptions=exceptions)
        try:
            await client.start()
            app.publisher._clients[name] = client
            try:
                yield client
            finally:
                app.publisher._clients.pop(name, None)
        finally:
            await client.stop()

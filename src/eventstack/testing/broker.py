"""In-memory broker recording for EventStack tests."""
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PublishedMessage:
    topic: str
    payload: Any
    broker: str


class MemoryBrokerClient:
    """In-memory stand-in for a FastStream broker client during tests."""

    def __init__(self, name: str, sink: list[PublishedMessage]) -> None:
        self.name = name
        self._sink = sink

    async def publish(self, message: Any, topic: str) -> None:
        self._sink.append(PublishedMessage(topic=topic, payload=message, broker=self.name))

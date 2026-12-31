from .decorators import Controller, Endpoint
from .dispatcher import Dispatcher
from .dto import ApiRequest, ApiResponse
from .router import ApiRouter


__all__ = [
    "Controller",
    "Endpoint",
    "ApiRouter",
    "Dispatcher",
    "ApiRequest",
    "ApiResponse",
    "WebSocketServer",
]


def __getattr__(name: str):
    if name == "WebSocketServer":
        from ..transports.websocket import WebSocketServer
        return WebSocketServer
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

from collections.abc import Callable


def Controller(prefix: str):
    def decorator(cls: type) -> type:
        cls.__controller_prefix__ = prefix
        return cls

    return decorator


def Endpoint(name: str, *, transport: str | type | None = None):
    if transport is not None and not isinstance(transport, type):
        if not isinstance(transport, str) or not transport.strip():
            raise ValueError("Endpoint transport must be a non-empty name or transport class")

    def decorator(func: Callable) -> Callable:
        func.__endpoint_name__ = name
        func.__endpoint_transport__ = transport
        return func

    return decorator

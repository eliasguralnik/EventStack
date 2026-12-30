from collections.abc import Callable


def Endpoint(name: str):
    def decorator(func: Callable) -> Callable:
        func.__endpoint_name__ = name
        return func

    return decorator
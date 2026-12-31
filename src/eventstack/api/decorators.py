from collections.abc import Callable


def Controller(prefix: str):
    def decorator(cls: type) -> type:
        cls.__controller_prefix__ = prefix
        return cls

    return decorator


def Endpoint(name: str):
    def decorator(func: Callable) -> Callable:
        func.__endpoint_name__ = name
        return func

    return decorator

def Controller(prefix: str):
    def decorator(cls: type) -> type:
        cls.__controller_prefix__ = prefix
        return cls

    return decorator
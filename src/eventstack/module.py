from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from faststream.mqtt import MQTTBroker, MQTTRouter


def Module(
    *,
    broker: type[MQTTBroker] | None = None,
    imports: list[type] | None = None,
    subscribers: list[MQTTRouter] | None = None,
    providers: list[type] | None = None,
    controllers: list[type] | None = None,
):
    def decorator(cls: type) -> type:
        if subscribers and broker is None:
            raise ValueError(f"{cls.__name__} requires a broker for its subscribers")
        cls.__module_broker__ = broker
        cls.__module_imports__ = tuple(imports or ())
        cls.__module_subscribers__ = tuple(subscribers or ())
        cls.__module_providers__ = tuple(providers or ())
        cls.__module_controllers__ = tuple(controllers or ())
        
        return cls

    return decorator

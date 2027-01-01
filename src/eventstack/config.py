"""Application configuration models."""
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .environment import EnvironmentSettings
from .exceptions import EventStackException
from .guards import Guard
from .logger import Logging
from .middleware import Middleware
from .throttle import ThrottleConfig
from .transports import Broker, Host, Name, Port, Server, Transport


class Studio(EnvironmentSettings):
    """Configuration for the local `eventstack studio` developer UI server."""

    host: Host = "127.0.0.1"
    port: Port = 4200
    token_factory: Any = None

    @field_validator("token_factory", mode="before")
    @classmethod
    def validate_token_factory(cls, value: Any) -> Any:
        if value is not None and not callable(value):
            raise ValueError("Studio token_factory must be callable")
        return value


class Settings(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, hide_input_in_errors=True)


class EventStackConfig(Settings):
    default_broker: Name | None = None
    logging: Logging | None = None
    studio: Studio = Field(default_factory=Studio)
    throttle: ThrottleConfig | None = None
    exceptions: dict[type[BaseException], Any] = Field(default_factory=dict)
    guards: list[Any] = Field(default_factory=list)
    middleware: list[Any] = Field(default_factory=list)
    transports: dict[Name, Transport] = Field(default_factory=dict)

    @field_validator("middleware", mode="before")
    @classmethod
    def validate_middleware(cls, entries: Any) -> Any:
        if isinstance(entries, (list, tuple)):
            for entry in entries:
                is_cls = isinstance(entry, type) and issubclass(entry, Middleware)
                if not is_cls and not isinstance(entry, Middleware):
                    raise ValueError(
                        f"Middleware entry must be a Middleware subclass or instance, got {entry!r}"
                    )
        return entries

    @field_validator("guards", mode="before")
    @classmethod
    def validate_guards(cls, entries: Any) -> Any:
        if isinstance(entries, (list, tuple)):
            for guard in entries:
                is_cls = isinstance(guard, type) and issubclass(guard, Guard)
                if not is_cls and not isinstance(guard, Guard):
                    raise ValueError(
                        f"Guard entry must be a Guard subclass or instance, got {guard!r}"
                    )
        return entries

    @field_validator("exceptions", mode="before")
    @classmethod
    def validate_exceptions(cls, entries: Any) -> Any:
        if isinstance(entries, dict):
            for exc_type, mapper in entries.items():
                if not isinstance(exc_type, type) or not issubclass(exc_type, BaseException):
                    raise ValueError(f"Exception key must be an exception class, got {exc_type!r}")
                is_exc_cls = isinstance(mapper, type) and issubclass(mapper, EventStackException)
                if not is_exc_cls and not callable(mapper):
                    raise ValueError(
                        f"Exception mapper for {exc_type.__name__} must be an EventStackException subclass or callable"
                    )
        return entries

    @field_validator("transports", mode="before")
    @classmethod
    def require_typed_settings(cls, entries):
        if isinstance(entries, dict):
            for name, item in entries.items():
                if not isinstance(item, Transport):
                    raise ValueError(f"{name}: construct a typed transport such as MQTT()")
        return entries

    @model_validator(mode="after")
    def check_transports(self):
        if self.default_broker is not None and not isinstance(
            self.transports.get(self.default_broker), Broker
        ):
            raise ValueError(f"default_broker must name a configured broker: {self.default_broker}")
        listeners = set()
        for name, transport in self.transports.items():
            if isinstance(transport, Server):
                address = (transport.host, transport.port)
                if address in listeners:
                    raise ValueError(f"Duplicate listener address for {name}")
                listeners.add(address)
        return self

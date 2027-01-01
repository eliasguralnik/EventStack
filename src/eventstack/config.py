"""Application configuration models."""
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .logger import Logging
from .transports import Broker, Name, Server, Transport


class Settings(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, hide_input_in_errors=True)


class EventStackConfig(Settings):
    default_broker: Name | None = None
    logging: Logging | None = None
    transports: dict[Name, Transport] = Field(default_factory=dict)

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

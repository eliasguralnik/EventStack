"""Message broker transport configurations."""
from pydantic import Field, SecretStr, model_validator

from .base import Broker, Host, Name, Port


class Kafka(Broker):
    bootstrap_servers: list[Name] = Field(default_factory=lambda: ["localhost:9092"], min_length=1)
    group_id: Name | None = None

    def client(self):
        from faststream.kafka import KafkaBroker
        return KafkaBroker(self.bootstrap_servers)

    def subscriber(self, client, topic):
        return client.subscriber(topic, group_id=self.group_id)


class URLBroker(Broker):
    @model_validator(mode="after")
    def validate_url(self):
        from urllib.parse import urlsplit
        url = urlsplit(self.url.get_secret_value())
        schemes = ("amqp", "amqps") if isinstance(self, RabbitMQ) else ("redis", "rediss")
        if url.scheme not in schemes or not url.hostname or url.port == 0:
            raise ValueError(f"Expected a valid {schemes[0]} URL")
        return self


class RabbitMQ(URLBroker):
    url: SecretStr = Field(default=SecretStr("amqp://guest:guest@localhost:5672/"), repr=False)

    def client(self):
        from faststream.rabbit import RabbitBroker
        return RabbitBroker(self.url.get_secret_value())


class Redis(URLBroker):
    url: SecretStr = Field(default=SecretStr("redis://localhost:6379"), repr=False)

    def client(self):
        from faststream.redis import RedisBroker
        return RedisBroker(self.url.get_secret_value())


class NATS(Broker):
    servers: list[Name] = Field(default_factory=lambda: ["nats://localhost:4222"], min_length=1, repr=False)

    def client(self):
        from faststream.nats import NatsBroker
        return NatsBroker(self.servers)


class MQTT(Broker):
    host: Host = "localhost"
    port: Port = 1883
    username: Name | None = None
    password: SecretStr | None = None
    client_id: str = ""
    keepalive: int = Field(default=60, ge=0, le=65535)
    tls: bool = False

    @model_validator(mode="after")
    def check_credentials(self):
        if self.password is not None and self.username is None:
            raise ValueError("MQTT password requires username")
        return self

    def client(self):
        from faststream.mqtt import MQTTBroker
        from faststream.security import SASLPlaintext

        security = None
        if self.username:
            security = SASLPlaintext(
                username=self.username,
                password=self.password.get_secret_value() if self.password else "",
                use_ssl=self.tls,
            )
        scheme = "mqtts" if self.tls else "mqtt"
        return MQTTBroker(
            f"{scheme}://{self.host}:{self.port}",
            security=security, client_id=self.client_id, keepalive=self.keepalive,
        )

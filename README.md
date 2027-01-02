<p align="center">
  <img src="https://raw.githubusercontent.com/eliasguralnik/EventStack/main/assets/banner.png" alt="EventStack — Modular Async Python Framework" width="100%" />
</p>

# EventStack

Build modular Python applications with async messaging, RPC and server-sent events.
EventStack wires services into controllers using constructor type hints.

## Create an application

With Python 3.11+ and uv, run these commands from the directory where you
want to create your project. Use EventStack 0.5.1 or later.

```sh
uvx --from "eventstack>=0.5.1,<0.6" eventstack new my-app
cd my-app
uv run eventstack add websocket
uv run eventstack g module users
uv run eventstack start dev
```

If you already have EventStack installed in an active environment, use
`eventstack new my-app` or `eventstack init` in an empty directory.
Run `eventstack generate module users` from the project root.
The short forms `g` and `m` work too.

The starter installs the core with Pydantic and python-dotenv. Its transport list starts empty.
Run `eventstack add mqtt websocket` from an activated project or use
`uv run eventstack add mqtt websocket`. The command uses uv to update dependencies
and adds defaults at the generated marker in `config.py`. Review host and port
before starting. Custom files without the marker stay unchanged. The command
installs client libraries only. Run external brokers separately.

Choose any combination of `mqtt`, `websocket` (`ws`), `http`, `sse` (enables SSE on HTTP),
`grpc`, `kafka`, `rabbitmq` (`rabbit`), `redis`, and `nats`. Use `add all` to select
every transport. An editable framework checkout generates a local uv source
reference. Replace that reference when distributing a project.

The starter also includes an empty
`MainModule` in `main_module.py`. Generating features leaves `main.py` unchanged. Each generated module has a service, a controller and
a module definition. The CLI registers it in `main_module.py`. Keep the two
`# eventstack:` comments there so the generator can add more modules.
Use snake_case for names. Hyphens become underscores.

Connect a non-browser WebSocket client without an Origin header to
`ws://127.0.0.1:8765` and send this text message after adding users.

```json
{"id":"1","action":"users.hello","data":{"name":"Ada"}}
```

The response contains `"data":"Hello, Ada!"`.
## Running an application

From the directory containing main.py use `eventstack start` to run once, or
`eventstack start dev` to watch for changes. Use `uv run eventstack start` or
`uv run eventstack start dev` to synchronize dependencies before launch. A standalone
CLI prefers the project's .venv when present. Install the current framework
in that environment too. Both commands run the project's own main.py.

The shorter `eventstack dev` remains available. Run `eventstack start test`
to run unittest cases in tests/test*.py once without starting main.py.
Failed tests or an empty suite return a nonzero exit code.

Development mode starts a separate worker with EventStack debug logging.
It watches Python files and .env recursively, groups rapid saves and restarts
after edits, creation or deletion. Hidden directories, virtual environments,
build output, node_modules and bytecode caches are ignored. An application
error leaves the watcher waiting for a fix. Changes to dependencies require
a fresh uv run. Restarting resets process-local state and disconnects clients.

Use Ctrl+C to stop. Run the application with EventStack.run() for managed
shutdown. The dev supervisor reserves worker stdin for shutdown and waits up
to eight seconds for cleanup before forcing the worker to stop.

## Install from source

With Python 3.11 or newer and uv, run `uv sync --locked` in the project directory.
Save the following as `example.py` and run `uv run example.py`.

```python
import asyncio

from eventstack import Container, Module, register_modules
from eventstack.api import ApiRequest, Controller, Dispatcher, Endpoint


class Greeter:
    def greet(self, name: str) -> str:
        return f"Hello, {name}!"


@Controller("demo")
class DemoController:
    def __init__(self, greeter: Greeter):
        self.greeter = greeter

    @Endpoint("hello")
    async def hello(self, name: str):
        return self.greeter.greet(name)


@Module(providers=[Greeter], controllers=[DemoController])
class App:
    pass


container = Container()
register_modules(App, container)
request = ApiRequest(id="1", action="demo.hello", data={"name": "Ada"})
response = asyncio.run(container.resolve(Dispatcher).dispatch(request))
print(response.data)
```

This prints `Hello, Ada!` using the in-process dispatcher. It opens no network
connections. For MQTT subscribers, register a broker instance in the container
before calling `register_modules` and manage the broker's lifecycle in your app.

## Development

Run `uv run --locked python -m unittest discover -s tests` and build with `uv build`.

## Named transports

The local development CLI generates `config.py`. Add one entry per connection.
Leave out MQTT to run without a broker. Each configured connection is required
at startup. The application closes open connections if startup fails.

```python
from eventstack import EventStackConfig, MQTT, WebSocket

config = EventStackConfig(default_broker="devices", transports={
    "ws": WebSocket(port=8765),
    "devices": MQTT(host="localhost", port=1883),
    "lab": MQTT(host="localhost", port=1884),
})
```

Add `from eventstack import Subscribe` to the generated users controller and put
`@Subscribe("users/hello", reply="users/hello/result")` above `@Endpoint("hello")`.
Publish `{"name":"Ada"}` on the default broker `devices`. The reply on that broker contains
`{"data":"Hello, Ada!"}`. Use `broker="lab"` on the decorator to limit delivery.
Omit `reply` for a one-way handler. WebSocket endpoints are shared by all listeners.

## Optional integrations

Install the local checkout with `uv sync --all-extras` or select extras with
`uv sync --extra http --extra kafka`. Available extras are `http`, `grpc`,
`kafka`, `rabbit`, `redis`, `nats` and `all`. MQTT and WebSocket use the `mqtt` and `websocket` extras.

```python
from eventstack import EventStackConfig, HTTP, GRPC, Kafka, RabbitMQ, Redis, NATS

config = EventStackConfig(transports={
    "api": HTTP(port=8000, sse=True),
    "rpc": GRPC(port=50051),
    "orders": Kafka(bootstrap_servers=["localhost:9092"], group_id="workers"),
    "jobs": RabbitMQ(url="amqp://guest:guest@localhost:5672/"),
    "updates": Redis(url="redis://localhost:6379"),
    "events": NATS(servers=["nats://localhost:4222"]),
})
```

Only configure services you have running. To override the default, specify a name
(`@Subscribe("orders.created", broker="orders")`) or a type
(`@Subscribe("devices/temp", broker=MQTT)`). Stack decorators for multiple
destinations. A type matches zero or more connections. A missing name fails startup.
Use Kafka topics, RabbitMQ queues, Redis Pub/Sub channels or core NATS subjects.
Send a JSON object with handler arguments. The optional reply destination must be
reachable on the same broker. Declare RabbitMQ reply queues before publishing.

All listeners expose the same endpoints. POST the WebSocket JSON request to
`/rpc` with application/json. gRPC uses unary `/eventstack.Dispatcher/Call` with
UTF-8 JSON bytes in both directions. With SSE enabled, GET `/events` receives
process-local broadcasts from an injected `Events` instance via
`await events.emit({"status": "ready"})`. All connected SSE clients see every
broadcast. These listeners default to loopback and provide no authentication or TLS.

## Environment configuration

Use `eventstack env check` in the project directory to evaluate config.py without
starting EventStack. Keep configuration code free of side effects.
The standard main.py reads .env beside main.py. Other entry points use the
working directory. Process variables take precedence. Values are read without
interpolation and are never copied into the process environment.

```python
from eventstack import EventStackConfig, MQTT, WebSocket, env

config = EventStackConfig(transports={
    "devices": MQTT(env_prefix="DEVICE", password=env("BROKER_PASSWORD")),
    "ws": WebSocket(host=env("LISTEN_HOST"), port=env("LISTEN_PORT", default=8765)),
})
```

```dotenv
DEVICE_USERNAME=local
BROKER_PASSWORD=replace-me
LISTEN_HOST=127.0.0.1
```

A prefix selects uppercase PREFIX_FIELD keys for omitted fields. Missing keys
use the transport defaults, including None for optional fields. Explicit field
values or bindings override prefix lookup. An explicit env("KEY") is required
even when the field has a framework default. Supply a typed default to make it
optional. Empty or invalid values always fail. Use true/false or 1/0 for booleans
and JSON arrays for lists. Errors are grouped per transport at construction time.

## Publishing

Inject `Publisher` into a registered provider or controller for conditional
or dynamic sends. Use `@Publish` on an async instance method for automatic sends.

```python
from eventstack import Publish, Publisher, Subscribe
from eventstack.api import Controller, Endpoint

@Controller("users")
class UsersController:
    def __init__(self, publisher: Publisher):
        self.publisher = publisher

    @Endpoint("notify")
    async def notify(self, name: str):
        await self.publisher.publish("users/notifications", {"name": name}, broker="devices")
        return {"sent": True}

    @Endpoint("greet")
    @Subscribe("users/input", broker="devices")
    @Publish("users/output", broker="devices")
    async def greet(self, name: str):
        return {"message": f"Hello, {name}!"}
```

The decorator runs on each awaited call, including calls from other methods,
endpoints, subscriptions and provider lifecycle hooks. It publishes the result
as-is, awaits the send and returns the original value. Exceptions and None
skip publication. False, zero and empty collections are sent. A failed publish
raises through the method. The API dispatcher handles it like other handler errors.

Use a name for one connection or a type such as `broker=MQTT` for every matching
connection. When broker is omitted, `@Subscribe`, `@Publish` and `Publisher.publish()` use
`default_broker` or the sole configured broker. With zero or multiple brokers
and no default, decorators fail at application initialization and manual sends
fail at the call site. Listeners such as HTTP cannot be defaults. Multiple sends
run in configuration order, stop at the first error and cannot undo earlier sends.
Publish inside the application lifespan. Avoid feedback loops, including wildcard
subscriptions. A matching input and output literal on the same broker is rejected.

# EventStack

Build modular Python applications with FastStream MQTT subscribers and WebSocket endpoints.
EventStack wires services into controllers using constructor type hints.

## Create an application

With Python 3.11+ and uv, run these commands from the directory where you
want to create your project. The CLI requires EventStack 0.2.x.

```sh
uvx --from "eventstack>=0.2,<0.3" eventstack new my-app
cd my-app
uv run eventstack g module users
uv run python main.py
```

If you already have EventStack installed in an active environment, use
`eventstack new my-app` or `eventstack init` in an empty directory.
Run `eventstack generate module users` from the project root.
The short forms `g` and `m` work too.

The starter includes a WebSocket server in `main.py` and an empty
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
Stop the server with Ctrl+C and restart after changes.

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

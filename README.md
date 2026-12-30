# EventStack

Build modular Python applications with FastStream MQTT subscribers and WebSocket endpoints.
EventStack wires services into controllers using constructor type hints.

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

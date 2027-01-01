"""Code templates for project and module scaffolding."""
import importlib.metadata


def eventstack_dependency_spec() -> str:
    """Build a compatible version range from the installed EventStack version."""
    try:
        version = importlib.metadata.version("eventstack")
    except importlib.metadata.PackageNotFoundError:
        version = "0.8.2"
    parts = [int(p) for p in version.split(".")[:3] if p.isdigit()]
    while len(parts) < 3:
        parts.append(0)
    major, minor, patch = parts[0], parts[1], parts[2]
    if major == 0:
        return f"eventstack>={major}.{minor}.{patch},<0.{minor + 1}"
    return f"eventstack>={major}.{minor}.{patch},<{major + 1}.0"


def pyproject_template() -> str:
    return f'''[project]
name = "eventstack-app"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = ["{eventstack_dependency_spec()}"]
'''


MAIN = '''from eventstack import EventStack

from config import config
from main_module import MainModule


if __name__ == "__main__":
    EventStack(MainModule, config=config).run()
'''

CONFIG = '''import eventstack as es

# Optional prefix: es.MQTT(env_prefix="DEVICE")
# Custom names: es.MQTT(host=es.env("DEVICE_HOST"), port=es.env("PORT", default=1883))


config = es.EventStackConfig(
    transports={
        # eventstack: transports
    },
)
'''

MAIN_MODULE = '''from eventstack import Module

# eventstack: imports


@Module(imports=[
    # eventstack: modules
])
class MainModule:
    pass
'''

TEST_APP = '''from eventstack.api import Dispatcher
from eventstack.testing import TestStack, describe, expect, should

from main_module import MainModule


@describe("App")
class AppSpec:
    def __init__(self):
        self.stack = TestStack(MainModule)

    @should("wire the application")
    def wiring(self):
        expect(self.stack.get(Dispatcher)).instance_of(Dispatcher)
'''

PYPROJECT = pyproject_template()


def module_files(name: str, prefix: str) -> dict[str, str]:
    return {
        "__init__.py": "",
        "service.py": f'''class {prefix}Service:
    def hello(self, name: str) -> str:
        return f"Hello, {{name}}!"
''',
        "controller.py": f'''from eventstack.api import Controller, Endpoint

from .service import {prefix}Service


@Controller("{name}")
class {prefix}Controller:
    def __init__(self, service: {prefix}Service):
        self.service = service

    @Endpoint("hello")
    async def hello(self, name: str) -> str:
        return self.service.hello(name)
''',
        "module.py": f'''from eventstack import Module

from .controller import {prefix}Controller
from .service import {prefix}Service


@Module(providers=[{prefix}Service], controllers=[{prefix}Controller])
class {prefix}Module:
    pass
''',
    }


def module_test_file(name: str, prefix: str) -> str:
    return f'''from eventstack.testing import TestStack, describe, expect, should

from main_module import MainModule
from modules.{name}.controller import {prefix}Controller


@describe("{prefix}Module")
class {prefix}Spec:
    def __init__(self):
        self.stack = TestStack(MainModule)

    @should("greet a user")
    async def greet(self):
        res = await self.stack.call({prefix}Controller.hello, name="Elias")
        expect(res).ok("Hello, Elias!")
'''


def guard_file(prefix: str) -> str:
    return f'''from eventstack import Guard, RequestContext


class {prefix}Guard(Guard):
    async def can_activate(self, ctx: RequestContext) -> bool:
        return True
'''


def middleware_file(prefix: str) -> str:
    return f'''from eventstack import Middleware, RequestContext


class {prefix}Middleware(Middleware):
    async def handle(self, ctx: RequestContext, next):
        return await next()
'''


def dto_file(prefix: str) -> str:
    return f'''from eventstack.dto import Dto, Field


class {prefix}Dto(Dto):
    name: str = Field(min_length=1)
'''


def controller_file(name: str, prefix: str) -> str:
    return f'''from eventstack.api import Controller, Endpoint


@Controller("{name}")
class {prefix}Controller:
    @Endpoint("ping")
    async def ping(self) -> str:
        return "pong"
'''


def service_file(prefix: str) -> str:
    return f'''class {prefix}Service:
    async def execute(self) -> dict[str, str]:
        return {{"status": "ok"}}
'''


def subscriber_file(name: str, prefix: str) -> str:
    return f'''from eventstack import Subscribe
from eventstack.api import Controller


@Controller("{name}")
class {prefix}Subscriber:
    @Subscribe("{name}/events")
    async def on_event(self, payload: dict) -> None:
        pass
'''


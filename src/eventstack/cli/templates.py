"""Code templates for project and module scaffolding."""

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

PYPROJECT = '''[project]
name = "eventstack-app"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = ["eventstack>=0.4.0,<0.5"]
'''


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

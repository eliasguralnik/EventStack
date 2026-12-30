"""Project and module generators for EventStack."""

import argparse
import keyword
import re
from pathlib import Path
from tempfile import TemporaryDirectory

MAIN = '''import asyncio

from eventstack import Container, register_modules
from eventstack.lifecycle import LifecycleManager

from main_module import MainModule


async def main():
    container = Container()
    register_modules(MainModule, container)
    lifecycle = container.resolve(LifecycleManager)
    try:
        await lifecycle.startup()
        print("Listening on ws://127.0.0.1:8765", flush=True)
        await asyncio.Event().wait()
    finally:
        await lifecycle.shutdown()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
'''

MAIN_MODULE = '''from eventstack import Module

# eventstack: imports


@Module(imports=[
    # eventstack: modules
])
class MainModule:
    pass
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


def register(source: str, name: str, prefix: str) -> str:
    additions = {
        "# eventstack: imports": f"from modules.{name}.module import {prefix}Module",
        "    # eventstack: modules": f"    {prefix}Module,",
    }
    lines = source.splitlines(keepends=True)
    for marker, addition in additions.items():
        matches = [i for i, line in enumerate(lines) if line.rstrip() == marker]
        if len(matches) != 1:
            raise ValueError(f"Expected one '{marker.strip()}' in main_module.py")
        i = matches[0]
        newline = "\r\n" if lines[i].endswith("\r\n") else "\n"
        lines.insert(i, addition + newline)
    result = "".join(lines)
    compile(result, "main_module.py", "exec")
    return result


def create_project(root: Path) -> None:
    files = {
        "main.py": MAIN,
        "main_module.py": MAIN_MODULE,
        "modules/__init__.py": "",
        "pyproject.toml": '''[project]
name = "eventstack-app"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = ["eventstack>=0.2,<0.3"]
''',
        ".gitignore": ".venv/\n__pycache__/\n.env\n",
    }
    for name in files:
        if (root / name).exists() or (root / name).is_symlink():
            raise ValueError(f"Already exists: {root / name}")
    if (root / "modules").exists() or (root / "modules").is_symlink():
        raise ValueError("A modules directory already exists")
    (root / "modules").mkdir(parents=True)
    for name, content in files.items():
        with (root / name).open("x", encoding="utf-8") as file:
            file.write(content)


def generate_module(root: Path, raw_name: str) -> None:
    name = raw_name.replace("-", "_").lower()
    if not re.fullmatch(r"[a-z][a-z0-9]*(_[a-z0-9]+)*", name) or keyword.iskeyword(name):
        raise ValueError("Use a module name like users or order-items")

    app = root / "main_module.py"
    modules = root / "modules"
    if app.is_symlink() or modules.is_symlink() or not app.is_file() or not (modules / "__init__.py").is_file():
        raise ValueError("Run this command in an EventStack project root")
    target = modules / name
    prefix = "".join(part.capitalize() for part in name.split("_"))
    source = app.read_bytes().decode("utf-8")
    if target.exists() or target.is_symlink() or re.search(rf"\b{prefix}Module\b", source):
        raise ValueError(f"Module already exists: {name}")
    updated = register(source, name, prefix)

    with TemporaryDirectory(dir=root) as temp:
        staged = Path(temp) / "main_module.py"
        staged.write_bytes(updated.encode("utf-8"))
        target.mkdir()
        created = []
        try:
            for filename, content in module_files(name, prefix).items():
                path = target / filename
                with path.open("x", encoding="utf-8") as file:
                    created.append(path)
                    file.write(content)
            staged.replace(app)
        except OSError:
            for path in created:
                path.unlink(missing_ok=True)
            target.rmdir()
            raise
    print(f"Registered {prefix}Module in main_module.py. Try {name}.hello")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="eventstack")
    commands = parser.add_subparsers(dest="command", required=True)
    new = commands.add_parser("new", help="Create a starter project")
    new.add_argument("directory", type=Path)
    commands.add_parser("init", help="Initialize the current directory")
    generate = commands.add_parser("generate", aliases=["g"], help="Generate a module")
    generate.add_argument("kind", choices=["module", "m"])
    generate.add_argument("name")
    args = parser.parse_args(argv)
    try:
        if args.command in ("new", "init"):
            root = getattr(args, "directory", Path.cwd())
            create_project(root)
            print(f"Created project in {root}. Run python main.py there.")
        else:
            generate_module(Path.cwd(), args.name)
    except (ValueError, SyntaxError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

"""Project, module, and protocol generators for EventStack."""
import json
import keyword
import os
import re
import subprocess
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

from .templates import (
    CONFIG,
    MAIN,
    MAIN_MODULE,
    PYPROJECT,
    TEST_APP,
    module_files,
    module_test_file,
)

PROTOCOLS = {
    "mqtt": "MQTT()",
    "websocket": "WebSocket()",
    "http": "HTTP()",
    "grpc": "GRPC()",
    "kafka": "Kafka()",
    "rabbit": "RabbitMQ()",
    "redis": "Redis()",
    "nats": "NATS()",
}
ALIASES = {"ws": "websocket", "rabbitmq": "rabbit", "sse": "http"}


def add_protocols(root: Path, requested: list[str]) -> None:
    manifest = root / "pyproject.toml"
    if not manifest.is_file():
        raise ValueError("Run eventstack add in the project root")
    project = tomllib.loads(manifest.read_text(encoding="utf-8-sig")).get("project", {})
    requirements = [
        match for dep in project.get("dependencies", [])
        if (match := re.fullmatch(r"eventstack(?:\[([^]]*)\])?(\s*[<>=!~][^;]*)?", dep, re.I))
    ]
    if len(requirements) != 1:
        raise ValueError("Expected one eventstack dependency in pyproject.toml")
    existing, version = requirements[0].groups()
    extras = {x.strip() for x in (existing or "").split(",") if x.strip()}
    names = list(dict.fromkeys(ALIASES.get(x, x) for x in requested))
    if "all" in names:
        names = list(PROTOCOLS)
    if "all" not in extras:
        extras.update(names)
    spec = f"eventstack[{','.join(sorted(extras))}]{version or ''}"

    path = root / "config.py"
    source = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
    marker = "        # eventstack: transports"
    generated = source.count(marker) == 1 and "import eventstack as es" in source
    updated = source
    if generated:
        for name in names:
            expr = PROTOCOLS[name]
            if any(f"es.{expr.split('(')[0]}(" in line for line in updated.splitlines()
                   if not line.lstrip().startswith("#")):
                continue
            if name == "http" and "sse" in requested:
                expr = "HTTP(sse=True)"
            updated = updated.replace(marker, f'        "{name}": es.{expr},\n' + marker)
        if "sse" in requested:
            updated = updated.replace('"http": es.HTTP(),', '"http": es.HTTP(sse=True),')
        compile(updated, str(path), "exec")

    try:
        subprocess.run(["uv", "add", spec], cwd=root, check=True)
    except FileNotFoundError as exc:
        raise ValueError("Install uv to manage project dependencies") from exc
    except subprocess.CalledProcessError as exc:
        raise ValueError("uv add failed. Check the output above.") from exc
    if generated and updated != source:
        path.write_text(updated, encoding="utf-8")
    print("Installed:", ", ".join(names))
    if not generated:
        print("Custom config.py left unchanged. Configure the transports there.")
    elif "sse" in requested and "sse=True" not in updated:
        print("Set sse=True on your HTTP listener in config.py.")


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
        "config.py": CONFIG,
        "main_module.py": MAIN_MODULE,
        "modules/__init__.py": "",
        "tests/test_app.py": TEST_APP,
        "pyproject.toml": PYPROJECT,
        ".gitignore": ".venv/\n__pycache__/\n.env\n",
    }
    # Keep projects generated from a local checkout on that checkout until release.
    checkout = Path(__file__).resolve().parents[3]
    if (
        (checkout / "src/eventstack/cli/scaffold.py").resolve() == Path(__file__).resolve()
        and (checkout / "pyproject.toml").is_file()
    ):
        try:
            source = os.path.relpath(checkout, root)
        except ValueError:
            source = str(checkout)
        files["pyproject.toml"] += (
            "\n[tool.uv.sources]\n"
            f"eventstack = {{ path = {json.dumps(source)}, editable = true }}\n"
        )
    for name in files:
        if (root / name).exists() or (root / name).is_symlink():
            raise ValueError(f"Already exists: {root / name}")
    if (root / "modules").exists() or (root / "modules").is_symlink():
        raise ValueError("A modules directory already exists")
    if (root / "tests").is_symlink() or ((root / "tests").exists() and not (root / "tests").is_dir()):
        raise ValueError("Expected a tests directory")
    (root / "modules").mkdir(parents=True)
    (root / "tests").mkdir(exist_ok=True)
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
            tests_dir = root / "tests"
            test_path = tests_dir / f"test_{name}.py"
            if tests_dir.is_dir() and not tests_dir.is_symlink() and not test_path.exists():
                with test_path.open("x", encoding="utf-8") as file:
                    created.append(test_path)
                    file.write(module_test_file(name, prefix))
            staged.replace(app)
        except OSError:
            for path in created:
                path.unlink(missing_ok=True)
            target.rmdir()
            raise
    print(f"Registered {prefix}Module in main_module.py. Try {name}.hello")

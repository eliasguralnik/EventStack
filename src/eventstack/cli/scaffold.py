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
    TEST_APP,
    controller_file,
    dto_file,
    guard_file,
    middleware_file,
    module_files,
    module_test_file,
    pyproject_template,
    service_file,
    subscriber_file,
)

GENERATE_ALIASES = {
    "module": "module",
    "m": "module",
    "guard": "guard",
    "gu": "guard",
    "middleware": "middleware",
    "mw": "middleware",
    "dto": "dto",
    "controller": "controller",
    "c": "controller",
    "service": "service",
    "s": "service",
    "subscriber": "subscriber",
    "sub": "subscriber",
}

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
        "pyproject.toml": pyproject_template(),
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


def _normalize_identifier(raw: str, kind: str) -> str:
    name = raw.replace("-", "_").lower()
    if not re.fullmatch(r"[a-z][a-z0-9]*(_[a-z0-9]+)*", name) or keyword.iskeyword(name):
        raise ValueError(f"Use a valid {kind} name like auth or create-user")
    return name


def generate_component(root: Path, raw_kind: str, raw_name: str) -> Path:
    kind = GENERATE_ALIASES.get(raw_kind)
    if kind is None:
        raise ValueError(f"Unknown generator kind: {raw_kind}")
    if kind == "module":
        generate_module(root, raw_name)
        return root / "modules" / raw_name.replace("-", "_").lower()

    app = root / "main_module.py"
    if app.is_symlink() or not app.is_file():
        raise ValueError("Run this command in an EventStack project root")

    parts = [p for p in raw_name.replace("\\", "/").split("/") if p]
    if len(parts) == 1:
        module_name = None
        item_raw = parts[0]
    elif len(parts) == 2:
        module_name = _normalize_identifier(parts[0], "module")
        item_raw = parts[1]
    else:
        raise ValueError("Use a name like 'auth' or '<module>/auth'")

    name = _normalize_identifier(item_raw, kind)
    suffix = f"_{kind}"
    if name.endswith(suffix) and len(name) > len(suffix):
        name = name[: -len(suffix)]
    prefix = "".join(part.capitalize() for part in name.split("_"))

    specs = {
        "guard": ("guards", "guards", f"{name}_guard.py", f"{prefix}Guard", guard_file(prefix)),
        "middleware": (
            "middleware",
            "middleware",
            f"{name}_middleware.py",
            f"{prefix}Middleware",
            middleware_file(prefix),
        ),
        "dto": ("dtos", "dto", f"{name}_dto.py", f"{prefix}Dto", dto_file(prefix)),
        "controller": (
            "controllers",
            None,
            f"{name}_controller.py",
            f"{prefix}Controller",
            controller_file(name, prefix),
        ),
        "service": (
            "services",
            None,
            f"{name}_service.py",
            f"{prefix}Service",
            service_file(prefix),
        ),
        "subscriber": (
            "subscribers",
            None,
            f"{name}_subscriber.py",
            f"{prefix}Subscriber",
            subscriber_file(name, prefix),
        ),
    }
    top_dir, mod_subdir, filename, class_name, content = specs[kind]

    if module_name is not None:
        mod_dir = root / "modules" / module_name
        if not mod_dir.is_dir() or mod_dir.is_symlink():
            raise ValueError(f"Module not found: {module_name}")
        target_dir = (mod_dir / mod_subdir) if mod_subdir else mod_dir
    else:
        target_dir = root / top_dir

    if target_dir.is_symlink():
        raise ValueError(f"Refusing to write through symlink: {target_dir}")
    target_dir.mkdir(parents=True, exist_ok=True)
    init_file = target_dir / "__init__.py"
    if not init_file.exists():
        init_file.write_text("", encoding="utf-8")

    target_file = target_dir / filename
    if target_file.exists() or target_file.is_symlink():
        raise ValueError(f"Already exists: {target_file.relative_to(root)}")
    with target_file.open("x", encoding="utf-8") as file:
        file.write(content)

    rel = target_file.relative_to(root).as_posix()
    print(f"Created {rel} ({class_name})")
    return target_file

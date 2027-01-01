"""Command-line interface entrypoint for EventStack."""
import argparse
import runpy
import sys
from pathlib import Path

from .routes import run_routes_command, run_schema_command
from .scaffold import (
    ALIASES,
    GENERATE_ALIASES,
    PROTOCOLS,
    add_protocols,
    create_project,
    generate_component,
)
from .studio import run_studio_command


def main(argv=None):
    parser = argparse.ArgumentParser(prog="eventstack")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start", help="Run the app, watch for changes or run tests")
    start.add_argument(
        "mode",
        nargs="?",
        choices=("dev", "test"),
        help="dev: auto-reload, test: run unittest discovery. Omit to run main.py once.",
    )
    commands.add_parser("dev", help="Restart main.py when Python files or .env change")
    new = commands.add_parser("new", help="Create a starter project")
    new.add_argument("directory", type=Path)
    commands.add_parser("init", help="Initialize the current directory")
    check = commands.add_parser("env", help="Validate config.py without starting transports")
    check.add_argument("operation", choices=["check"])
    add = commands.add_parser("add", help="Install protocols in this uv project")
    add.add_argument("protocols", nargs="+", choices=[*PROTOCOLS, *ALIASES, "all"])
    generate = commands.add_parser(
        "generate",
        aliases=["g"],
        help="Generate a module, guard, middleware, dto, controller, service, or subscriber",
    )
    generate.add_argument("kind", choices=list(GENERATE_ALIASES))
    generate.add_argument("name")
    routes = commands.add_parser(
        "routes",
        help="List registered RPC endpoints, subscriptions, and HTTP listeners",
    )
    routes.add_argument("--json", action="store_true", dest="as_json", help="Output as JSON")
    routes.add_argument("--config", default="config.py", help="Path to config.py")
    routes.add_argument("--module", default="main_module.py", help="Path to main_module.py")
    schema_cmd = commands.add_parser(
        "schema",
        help="Export the auto-generated JSON schema for all endpoints and subscriptions",
    )
    schema_cmd.add_argument("--config", default="config.py", help="Path to config.py")
    schema_cmd.add_argument("--module", default="main_module.py", help="Path to main_module.py")
    studio_cmd = commands.add_parser(
        "studio",
        help="Start the local EventStack Studio UI on localhost",
    )
    studio_cmd.add_argument("--host", default=None, help="Override studio host")
    studio_cmd.add_argument("--port", type=int, default=None, help="Override studio port")
    studio_cmd.add_argument("--config", default="config.py", help="Path to config.py")
    studio_cmd.add_argument("--module", default="main_module.py", help="Path to main_module.py")
    args = parser.parse_args(argv)
    if args.command in ("start", "dev"):
        from .runner import launch
        mode = "dev" if args.command == "dev" else args.mode
        if mode != "test" and not Path("main.py").is_file():
            parser.error("main.py not found. Run this command in the EventStack project root.")
        return launch(mode)
    try:
        if args.command in ("new", "init"):
            root = getattr(args, "directory", Path.cwd())
            create_project(root)
            print(
                f"Created project in {root}. Choose protocols with "
                "uv run eventstack add websocket, then run uv run eventstack start dev"
            )
        elif args.command == "env":
            from ..config import EventStackConfig
            sys.path.insert(0, str(Path.cwd()))
            try:
                config = runpy.run_path("config.py").get("config")
                if not isinstance(config, EventStackConfig):
                    raise ValueError("Expected config = EventStackConfig(...) in config.py")
            except (ValueError, OSError, ImportError) as exc:
                parser.exit(1, f"Configuration error: {exc}\n")
            finally:
                sys.path.pop(0)
            print("Environment and configuration OK")
        elif args.command == "add":
            add_protocols(Path.cwd(), args.protocols)
        elif args.command == "routes":
            print(
                run_routes_command(
                    Path.cwd(),
                    as_json=args.as_json,
                    config_file=args.config,
                    module_file=args.module,
                )
            )
        elif args.command == "schema":
            print(
                run_schema_command(
                    Path.cwd(),
                    config_file=args.config,
                    module_file=args.module,
                )
            )
        elif args.command == "studio":
            run_studio_command(
                Path.cwd(),
                host=args.host,
                port=args.port,
                config_file=args.config,
                module_file=args.module,
            )
        else:
            generate_component(Path.cwd(), args.kind, args.name)
    except (ValueError, SyntaxError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

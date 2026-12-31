"""Command-line interface entrypoint for EventStack."""
import argparse
import runpy
import sys
from pathlib import Path

from .scaffold import ALIASES, PROTOCOLS, add_protocols, create_project, generate_module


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
    generate = commands.add_parser("generate", aliases=["g"], help="Generate a module")
    generate.add_argument("kind", choices=["module", "m"])
    generate.add_argument("name")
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
        else:
            generate_module(Path.cwd(), args.name)
    except (ValueError, SyntaxError, OSError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()

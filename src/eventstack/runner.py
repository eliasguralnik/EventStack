"""Run a project once or supervise an isolated development process."""
import os
import runpy
import signal
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory

_IGNORED = {"__pycache__", "node_modules", "venv", "build", "dist"}


def snapshot(root: Path):
    files = {}
    for directory, dirs, names in os.walk(root):
        base = Path(directory)
        dirs[:] = [
            d for d in dirs if d not in _IGNORED and not d.startswith(".")
            and not (base / d / "pyvenv.cfg").exists()
        ]
        for name in names:
            if name != ".env" and not name.endswith(".py"):
                continue
            path = base / name
            try:
                stat = path.stat()
            except OSError:  # A save may replace the file between listing and stat.
                continue
            files[path.relative_to(root)] = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
    return files


def _stop(child):
    # EOF wakes the worker even on Windows without a shared console.
    child.stdin.close()
    try:
        child.wait(timeout=8)
    except subprocess.TimeoutExpired:
        print("[EventStack] Shutdown timed out. Stopping worker.", file=sys.stderr)
        child.kill()
        child.wait()


def _watch(root, python, interval=0.3):
    print(f"[EventStack] Watching {root} (*.py, .env)", flush=True)
    previous = snapshot(root)
    with TemporaryDirectory(prefix="eventstack-") as cache:
        while True:
            # A fresh cache path prevents stale bytecode on rapid same-size edits.
            child = subprocess.Popen(
                [python, "-u", "-B", "-X", f"pycache_prefix={cache}", "main.py"],
                cwd=root, stdin=subprocess.PIPE,
                env={**os.environ, "_EVENTSTACK_DEV": "1"},
                start_new_session=os.name != "nt",
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0,
            )
            reported = False
            changed = set()
            try:
                while True:
                    time.sleep(interval)
                    code = child.poll()
                    if code is not None and not reported:
                        print(f"[EventStack] App exited ({code}). Waiting for changes.", flush=True)
                        reported = True
                    current = snapshot(root)
                    if current != previous:
                        changed.update(p for p in current.keys() | previous.keys()
                                       if current.get(p) != previous.get(p))
                        previous = current
                    elif changed:
                        print("[EventStack] Restarting after changes to "
                              + ", ".join(map(str, sorted(changed))), flush=True)
                        break
            finally:
                _stop(child)


_TEST_RUNNER = """
import sys
import unittest

suite = unittest.defaultTestLoader.discover("tests", pattern="test*.py")
if not suite.countTestCases():
    sys.exit("No unittest tests found in tests/.")
result = unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
"""


def launch(mode: str | None = None):
    root = Path.cwd()
    entry = root / "main.py"
    # A globally installed CLI may lack the project's optional drivers.
    venv = root / ".venv"
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file() or Path(sys.prefix).resolve() == venv.resolve():
        python = Path(sys.executable)
    if mode == "test":
        if not (root / "tests").is_dir():
            raise SystemExit("No tests/ directory. Add unittest cases in tests/test_app.py.")
        status = subprocess.run([python, "-c", _TEST_RUNNER], cwd=root).returncode
        raise SystemExit(status)
    if mode is None:
        if python != Path(sys.executable):
            command = [str(python), "-u", str(entry)]
            if os.name != "nt":
                os.execv(str(python), command)
            # Windows has no in-place exec. Ctrl+C reaches both console processes.
            child = subprocess.Popen(command)
            try:
                status = child.wait()
            except KeyboardInterrupt:
                try:
                    status = child.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    child.kill()
                    status = child.wait()
            raise SystemExit(status)
        sys.path.insert(0, str(root))
        args = sys.argv
        try:
            sys.argv = [str(entry)]
            runpy.run_path(str(entry), run_name="__main__")
        finally:
            sys.argv = args
            sys.path.pop(0)
        return

    def interrupt(*_):
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, interrupt)
    try:
        _watch(root, python)
    except KeyboardInterrupt:
        print("[EventStack] Development server stopped.", flush=True)
    finally:
        signal.signal(signal.SIGTERM, previous)

import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

import eventstack


APP = """import asyncio
from pathlib import Path
from eventstack import EventStack, EventStackConfig, Module, HTTP, env
from eventstack.lifecycle import OnStartup, OnShutdown
from feature import value

port = HTTP(port=env("TEST_LISTEN_PORT")).port

class Hooks:
    @OnStartup()
    async def start(self):
        self.server = await asyncio.start_server(lambda r,w: w.close(), "127.0.0.1", port)
        print("START", value, port, flush=True)

    @OnShutdown()
    async def stop(self):
        self.server.close()
        await self.server.wait_closed()
        print("STOP", value, port, flush=True)

@Module(providers=[Hooks])
class Root:
    pass

if __name__ == "__main__":
    EventStack(Root, EventStackConfig()).run()
"""

# Trigger the same KeyboardInterrupt on Windows and POSIX without sending a
# console control event to the test runner's process group.
DRIVER = """
import _thread, pathlib, threading, time
from eventstack.cli import main
def interrupt():
    while not pathlib.Path("quit").exists():
        time.sleep(.05)
    _thread.interrupt_main()
threading.Thread(target=interrupt, daemon=True).start()
main()
"""


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.env = dict(os.environ, PYTHONPATH=str(Path(eventstack.__file__).resolve().parents[1]))
        self.env.pop("TEST_LISTEN_PORT", None)
        self.log = self.root / "run.log"

    def start(self, *command):
        with self.log.open("w") as output:
            child = subprocess.Popen([sys.executable, "-u", "-c", DRIVER, *command],
                                     env=self.env, cwd=self.root, stdout=output,
                                     stderr=subprocess.STDOUT)
        def cleanup():
            if child.poll() is None:
                (self.root / "quit").touch()
                try:
                    child.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
        self.addCleanup(cleanup)
        return child

    def expect(self, text, count=1):
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            log = self.log.read_text(errors="replace")
            if log.count(text) >= count:
                return log
            time.sleep(.1)
        self.fail(f"Missing {text}: {log}")

    def test_start(self):
        self.assertEqual(self.start("start").wait(timeout=15), 2)
        self.expect("main.py not found")
        (self.root / "main.py").write_text("import sys\nprint(sys.argv)\nraise SystemExit(7)")
        self.assertEqual(self.start("start").wait(timeout=15), 7)
        self.expect("main.py")

    def test_test_mode(self):
        (self.root / "main.py").write_text("raise RuntimeError('must not start')")
        tests = self.root / "tests"
        tests.mkdir()
        self.assertEqual(self.start("start", "test").wait(timeout=15), 1)
        self.expect("No tests found")
        spec = tests / "test_spec.py"
        spec.write_text(
            "from eventstack.testing import describe, should\n"
            "@describe('Demo')\n"
            "class DemoSpec:\n"
            "    @should('pass async')\n"
            "    async def ok(self): assert 1 + 1 == 2\n"
        )
        self.assertEqual(self.start("start", "test").wait(timeout=15), 0)
        self.expect("should pass async")
        spec.unlink()
        case = tests / "test_app.py"
        case.write_text("import unittest\nclass App(unittest.TestCase):\n    def test_ok(self): pass")
        self.assertEqual(self.start("start", "test").wait(timeout=15), 0)
        self.expect("test_ok")
        case.write_text(case.read_text() + "\n    def test_bad(self): self.fail()")
        self.assertEqual(self.start("start", "test").wait(timeout=15), 1)
        self.expect("FAILED")

    def test_dev(self):
        with socket.socket() as first, socket.socket() as second:
            first.bind(("127.0.0.1", 0))
            second.bind(("127.0.0.1", 0))
            a, b = first.getsockname()[1], second.getsockname()[1]
        (self.root / "main.py").write_text(APP)
        feature = self.root / "feature.py"
        feature.write_text("value = 1")
        env = self.root / ".env"
        env.write_text(f"TEST_LISTEN_PORT={a}")
        child = self.start("start", "dev")
        self.expect(f"START 1 {a}")
        (self.root / ".venv").mkdir()
        (self.root / ".venv" / "ignored.py").touch()
        feature.write_text("value = 2")
        self.expect(f"START 2 {a}")
        feature.write_text("value = ")
        self.expect("SyntaxError")
        self.expect("Waiting for changes")
        feature.write_text("value = 3")
        self.expect(f"START 3 {a}")
        env.write_text("TEST_LISTEN_PORT=invalid")
        self.expect("TEST_LISTEN_PORT (port)")
        env.write_text(f"TEST_LISTEN_PORT={b}")
        self.expect(f"START 3 {b}")
        (self.root / "quit").touch()
        self.assertEqual(child.wait(timeout=15), 0)
        log = self.expect(f"STOP 3 {b}")
        self.assertEqual(log.count("START "), 4, log)
        self.assertEqual(log.count("STOP "), 4, log)
        self.assertNotIn("ignored.py", log)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", b))

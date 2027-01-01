import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import eventstack
from eventstack.cli import main
from eventstack.cli.templates import eventstack_dependency_spec


class CliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.enterContext(contextlib.chdir(self.root))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))

    def test_generated_app_dispatches(self):
        main(["new", "my-app"])
        with contextlib.chdir("my-app"):
            self.assertEqual(list(Path("modules").iterdir()), [Path("modules/__init__.py")])
            startup = Path("main.py").read_bytes()
            main(["generate", "module", "users"])
            main(["g", "m", "order-items"])
            self.assertEqual(Path("main.py").read_bytes(), startup)
            code = """
import sys
sys.path[:0] = ['.', sys.argv[1]]
import asyncio
from main import EventStack, MainModule, config
from eventstack import WebSocket
from eventstack.api import Dispatcher, ApiRequest

assert config.transports == {}
container = EventStack(MainModule, config).container
assert [m.__name__ for m in MainModule.__module_imports__] == ['UsersModule', 'OrderItemsModule']
for prefix in ('users', 'order_items'):
    request = ApiRequest(id='1', action=prefix + '.hello', data={'name': 'Ada'})
    result = asyncio.run(container.resolve(Dispatcher).dispatch(request))
    assert result.success and result.data == 'Hello, Ada!', result
from eventstack.testing import run_tests
assert run_tests('tests') == 0
"""
            package_root = Path(eventstack.__file__).resolve().parents[1]
            result = subprocess.run(
                [sys.executable, "-I", "-c", code, str(package_root)],
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_existing_files_and_invalid_names(self):
        main(["init"])
        main(["g", "m", "users"])
        service = Path("modules/users/service.py")
        service.write_text("custom")
        app = Path("main_module.py").read_bytes()
        for name in ("users", "../escape", "class", "2bad", "a/b"):
            with self.assertRaises(SystemExit):
                main(["g", "module", name])
        with self.assertRaises(SystemExit):
            main(["init"])
        self.assertEqual(service.read_text(), "custom")
        self.assertEqual(Path("main_module.py").read_bytes(), app)

    @patch("eventstack.cli.scaffold.subprocess.run")
    def test_protocol_selection(self, run):
        main(["init"])
        main(["add", "mqtt", "ws", "mqtt"])
        expected_range = eventstack_dependency_spec().removeprefix("eventstack")
        run.assert_called_with(
            ["uv", "add", f"eventstack[mqtt,websocket]{expected_range}"],
            cwd=Path.cwd(),
            check=True,
        )
        config = Path("config.py")
        main(["add", "mqtt"])
        self.assertEqual(config.read_text().count("es.MQTT()"), 1)
        self.assertIn("es.WebSocket()", config.read_text())
        config.write_text("# custom")
        main(["add", "redis"])
        self.assertEqual(config.read_text(), "# custom")
        with self.assertRaises(SystemExit):
            main(["add", "unknown"])

    def test_missing_registration_marker(self):
        main(["init"])
        Path("main_module.py").write_text("# custom module")
        with self.assertRaises(SystemExit):
            main(["g", "module", "orders"])
        self.assertFalse(Path("modules/orders").exists())
        self.assertEqual(Path("main_module.py").read_text(), "# custom module")

    def test_component_generators_global_and_module_scoped(self):
        main(["init"])
        main(["g", "m", "users"])

        # Global generators (with aliases and redundant suffix stripping)
        main(["g", "gu", "auth_guard"])
        main(["g", "mw", "timing"])
        main(["g", "dto", "create-user"])
        main(["g", "c", "billing"])
        main(["g", "s", "email"])
        main(["g", "sub", "orders"])

        expected_global = {
            "guards/auth_guard.py": "class AuthGuard(Guard):",
            "middleware/timing_middleware.py": "class TimingMiddleware(Middleware):",
            "dtos/create_user_dto.py": "class CreateUserDto(Dto):",
            "controllers/billing_controller.py": "class BillingController:",
            "services/email_service.py": "class EmailService:",
            "subscribers/orders_subscriber.py": "class OrdersSubscriber:",
        }
        for rel, marker in expected_global.items():
            path = Path(rel)
            self.assertTrue(path.is_file(), f"Missing {rel}")
            text = path.read_text(encoding="utf-8")
            self.assertIn(marker, text)
            compile(text, rel, "exec")

        # Module-scoped generators
        main(["g", "dto", "users/update-user"])
        main(["g", "guard", "users/owner"])
        main(["g", "middleware", "users/audit"])
        main(["g", "controller", "users/admin"])
        main(["g", "service", "users/token"])
        main(["g", "subscriber", "users/events"])

        expected_mod = [
            "modules/users/dto/update_user_dto.py",
            "modules/users/guards/owner_guard.py",
            "modules/users/middleware/audit_middleware.py",
            "modules/users/admin_controller.py",
            "modules/users/token_service.py",
            "modules/users/events_subscriber.py",
        ]
        for rel in expected_mod:
            path = Path(rel)
            self.assertTrue(path.is_file(), f"Missing {rel}")
            compile(path.read_text(encoding="utf-8"), rel, "exec")

        # Existing file & unknown module rejected cleanly
        with self.assertRaises(SystemExit):
            main(["g", "guard", "auth"])
        with self.assertRaises(SystemExit):
            main(["g", "dto", "missing_mod/foo"])

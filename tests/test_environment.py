import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from eventstack import HTTP, MQTT, Kafka, Redis, WebSocket, env
from eventstack.cli import main


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(contextlib.chdir(root))
        self.enterContext(patch.dict(os.environ, {}, clear=True))

    def test_required_overrides_framework_default(self):
        with self.assertRaisesRegex(ValueError, "CUSTOM_HOST") as failure:
            MQTT(host=env("CUSTOM_HOST"), port=env("CUSTOM_PORT"))
        self.assertIn("CUSTOM_PORT", str(failure.exception))
        self.assertEqual(MQTT(port=env("CUSTOM_PORT", default=1234)).port, 1234)

    def test_prefix_and_override(self):
        Path(".env").write_text("LAB_PORT=1884\nLAB_HOST=device\nLAB_TLS=1\nADDRESS=other\n")
        os.environ["LAB_PORT"] = "1885"
        settings = MQTT(env_prefix="lab_", host=env("ADDRESS"))
        self.assertEqual((settings.host, settings.port, settings.tls), ("other", 1885, True))
        self.assertEqual(MQTT(env_prefix="LAB", port=1234).port, 1234)
        self.assertEqual(MQTT().host, "localhost")
        self.assertEqual(WebSocket(env_prefix="WS").port, 8765)

    def test_invalid_values_never_fall_back(self):
        for value in ("", "   ", "99999", "invalid-private-value"):
            os.environ["CUSTOM_PORT"] = value
            with self.assertRaisesRegex(ValueError, "CUSTOM_PORT") as failure:
                MQTT(port=env("CUSTOM_PORT", default=1883))
            self.assertNotIn("invalid-private-value", str(failure.exception))
        os.environ["API_SSE"] = "maybe"
        with self.assertRaisesRegex(ValueError, "API_SSE"):
            HTTP(env_prefix="API")

    def test_lists_and_secrets(self):
        os.environ.update(K_BOOTSTRAP_SERVERS='["a:9092", "b:9092"]',
                          R_URL="redis://localhost:6379", DEVICE_USERNAME="user",
                          DEVICE_PASSWORD="hidden")
        self.assertEqual(Kafka(env_prefix="K").bootstrap_servers, ["a:9092", "b:9092"])
        self.assertEqual(Redis(env_prefix="R").url.get_secret_value(), os.environ["R_URL"])
        self.assertNotIn("hidden", repr(MQTT(env_prefix="DEVICE")))

    def test_cli(self):
        Path("config.py").write_text(
            "from eventstack import EventStackConfig, MQTT, env\n"
            "config = EventStackConfig(transports={'x': MQTT(host=env('MY_HOST'))})\n"
        )
        with contextlib.redirect_stderr(io.StringIO()) as errors, self.assertRaises(SystemExit) as failure:
            main(["env", "check"])
        self.assertEqual(failure.exception.code, 1)
        self.assertIn("MY_HOST", errors.getvalue())
        os.environ["MY_HOST"] = "localhost"
        with contextlib.redirect_stdout(io.StringIO()):
            main(["env", "check"])

import asyncio
import importlib.util
import socket
import unittest

from eventstack import EventStack, EventStackConfig, HTTP, HealthCheck, Module
from eventstack.testing import TestStack, expect

HAS_AIOHTTP = importlib.util.find_spec("aiohttp") is not None


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class HealthTests(unittest.IsolatedAsyncioTestCase):
    async def test_liveness_and_readiness_lifecycle_and_checks(self) -> None:
        db_ok = True

        class DatabaseService:
            @HealthCheck("database", timeout=1.0)
            async def check_db(self) -> bool:
                return db_ok

        class CacheService:
            @HealthCheck
            def cache(self) -> bool:
                return True

        @Module(providers=[DatabaseService, CacheService])
        class AppModule:
            pass

        stack = TestStack(AppModule)

        # Liveness is always ok
        live = stack.health()
        expect(live["status"]).equal("ok")
        self.assertGreaterEqual(live["uptime_s"], 0.0)

        # Before startup, readiness must be False (503)
        ok_before, payload_before = await stack.ready()
        expect(ok_before).is_false()
        expect(payload_before["status"]).equal("error")

        # After startup, all checks pass -> 200
        async with stack:
            ok, payload = await stack.ready()
            expect(ok).is_true()
            expect(payload["status"]).equal("ok")
            expect(payload["checks"]["database"]["status"]).equal("up")
            expect(payload["checks"]["cache"]["status"]).equal("up")

            # Failing check -> 503 with error details
            db_ok = False
            ok_fail, payload_fail = await stack.ready()
            expect(ok_fail).is_false()
            expect(payload_fail["status"]).equal("error")
            expect(payload_fail["checks"]["database"]["status"]).equal("down")
            expect(payload_fail["checks"]["database"]["error"]).equal("Check returned False")
            expect(payload_fail["checks"]["cache"]["status"]).equal("up")

        # After shutdown, readiness is False again
        ok_after, _ = await stack.ready()
        expect(ok_after).is_false()

    async def test_health_check_exception_and_timeout(self) -> None:
        class BrokenService:
            @HealthCheck("broker", timeout=0.05)
            async def slow_check(self) -> bool:
                await asyncio.sleep(0.5)
                return True

            @HealthCheck("redis")
            async def failing_check(self) -> bool:
                raise ConnectionError("Connection refused")

        @Module(providers=[BrokenService])
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            ok, payload = await stack.ready()
            expect(ok).is_false()
            expect(payload["checks"]["broker"]["status"]).equal("down")
            expect(payload["checks"]["broker"]["error"]).contains("timed out")
            expect(payload["checks"]["redis"]["status"]).equal("down")
            expect(payload["checks"]["redis"]["error"]).equal("Connection refused")

    def test_invalid_health_checks_rejected(self) -> None:
        with self.assertRaises(ValueError):
            HealthCheck("db", timeout=0)
        with self.assertRaises(ValueError):
            HealthCheck("   ")

        class DupA:
            @HealthCheck("db")
            async def check(self) -> bool:
                return True

        class DupB:
            @HealthCheck("db")
            async def check(self) -> bool:
                return True

        @Module(providers=[DupA, DupB])
        class DupModule:
            pass

        with self.assertRaises(ValueError):
            TestStack(DupModule).app

    def test_http_health_option_defaults_true(self) -> None:
        expect(HTTP().health).is_true()
        expect(HTTP(health=False).health).is_false()


@unittest.skipUnless(HAS_AIOHTTP, "aiohttp extra not installed")
class HttpHealthIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_http_health_and_ready_endpoints(self) -> None:
        import aiohttp

        db_up = True

        class DbService:
            @HealthCheck("database")
            async def check(self) -> bool:
                return db_up

        @Module(providers=[DbService])
        class AppModule:
            pass

        port = _free_port()
        config = EventStackConfig(transports={"api": HTTP(port=port)})
        app = EventStack(AppModule, config)

        async with app.lifespan(), aiohttp.ClientSession() as session:
            base = f"http://127.0.0.1:{port}"
            async with session.get(f"{base}/health") as resp:
                self.assertEqual(resp.status, 200)
                data = await resp.json()
                self.assertEqual(data["status"], "ok")

            async with session.get(f"{base}/ready") as resp:
                self.assertEqual(resp.status, 200)
                data = await resp.json()
                self.assertEqual(data["checks"]["database"]["status"], "up")

            db_up = False
            async with session.get(f"{base}/ready") as resp:
                self.assertEqual(resp.status, 503)
                data = await resp.json()
                self.assertEqual(data["checks"]["database"]["status"], "down")


if __name__ == "__main__":
    unittest.main()

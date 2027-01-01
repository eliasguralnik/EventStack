import asyncio
import unittest
from datetime import datetime, timezone

from eventstack import Cron, Module
from eventstack.lifecycle import CronSchedule
from eventstack.testing import TestStack, expect


class CronTests(unittest.IsolatedAsyncioTestCase):
    def test_cron_schedule_next_run_cases(self) -> None:
        # Every 15 minutes
        s1 = CronSchedule.parse("*/15 * * * *")
        base = datetime(2027, 1, 1, 10, 7, 30, tzinfo=timezone.utc)
        expect(s1.next_run(base)).equal(datetime(2027, 1, 1, 10, 15, 0, tzinfo=timezone.utc))

        # Daily at 03:00
        s2 = CronSchedule.parse("0 3 * * *")
        expect(s2.next_run(base)).equal(datetime(2027, 1, 2, 3, 0, 0, tzinfo=timezone.utc))

        # Weekdays Mon-Fri at 09:30 (2027-01-01 is Friday -> next is Mon 2027-01-04)
        s3 = CronSchedule.parse("30 9 * * 1-5")
        expect(s3.next_run(base)).equal(datetime(2027, 1, 4, 9, 30, 0, tzinfo=timezone.utc))

        # Sunday as 0 and 7 are equivalent (2027-01-03 is Sunday)
        s_sun0 = CronSchedule.parse("0 12 * * 0")
        s_sun7 = CronSchedule.parse("0 12 * * 7")
        expected_sun = datetime(2027, 1, 3, 12, 0, 0, tzinfo=timezone.utc)
        expect(s_sun0.next_run(base)).equal(expected_sun)
        expect(s_sun7.next_run(base)).equal(expected_sun)

        # Presets
        expect(CronSchedule.parse("@daily").next_run(base)).equal(
            datetime(2027, 1, 2, 0, 0, 0, tzinfo=timezone.utc)
        )
        expect(CronSchedule.parse("@hourly").next_run(base)).equal(
            datetime(2027, 1, 1, 11, 0, 0, tzinfo=timezone.utc)
        )

    def test_invalid_cron_expressions_rejected_early(self) -> None:
        for bad in ("", "* * *", "60 * * * *", "* 25 * * *", "*/0 * * * *", "5-2 * * * *", "abc * * * *"):
            with self.assertRaises(ValueError):
                Cron(bad)

    async def test_cron_lifecycle_registration_and_cancellation(self) -> None:
        ran = asyncio.Event()

        class CleanupService:
            @Cron("0 3 * * *", tz="UTC")
            async def nightly_cleanup(self) -> None:
                ran.set()

        @Module(providers=[CleanupService])
        class AppModule:
            pass

        async with TestStack(AppModule) as stack:
            # Cron task is registered and active during lifespan
            from eventstack.lifecycle import LifecycleManager

            mgr = stack.get(LifecycleManager)
            expect(len(mgr._cron_hooks)).equal(1)
            expect(len(mgr._interval_tasks)).equal(1)
            expect(mgr._interval_tasks[0].get_name()).contains("cron:")

        # Cleanly cancelled on shutdown
        expect(len(mgr._interval_tasks)).equal(0)


if __name__ == "__main__":
    unittest.main()

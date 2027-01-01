import asyncio
import inspect
from collections.abc import Awaitable, Callable
from datetime import datetime, tzinfo

from ..logger import Logger
from .cron import CronSchedule

logger = Logger("Lifecycle")

LifecycleHook = Callable[[], Awaitable[None]]


class LifecycleManager:
    def __init__(self) -> None:
        self._startup_hooks: list[LifecycleHook] = []
        self._shutdown_hooks: list[LifecycleHook] = []

        self._interval_hooks: list[
            tuple[LifecycleHook, float, bool]
        ] = []
        self._cron_hooks: list[
            tuple[LifecycleHook, CronSchedule, tzinfo | None]
        ] = []

        self._interval_tasks: list[asyncio.Task[None]] = []

        self._started = False
        self._shutting_down = False

    @property
    def is_ready(self) -> bool:
        return self._started and not self._shutting_down

    def register(self, instance: object) -> None:
        for _, method in inspect.getmembers(
            instance,
            inspect.ismethod,
        ):
            is_startup = getattr(
                method,
                "__on_startup__",
                False,
            ) is True

            is_shutdown = getattr(
                method,
                "__on_shutdown__",
                False,
            ) is True

            raw_interval = getattr(
                method,
                "__interval__",
                None,
            )
            interval = (
                raw_interval
                if isinstance(raw_interval, (int, float))
                and not isinstance(raw_interval, bool)
                else None
            )

            immediate = getattr(
                method,
                "__interval_immediate__",
                False,
            ) is True

            cron_meta = getattr(method, "__cron__", None)

            if not is_startup and not is_shutdown and interval is None and cron_meta is None:
                continue

            if not inspect.iscoroutinefunction(method):
                raise TypeError(
                    f"{method.__qualname__} must be async"
                )

            if inspect.signature(method).parameters:
                raise TypeError(
                    f"{method.__qualname__} must not have parameters"
                )

            if is_startup:
                self._startup_hooks.append(method)

            if is_shutdown:
                self._shutdown_hooks.append(method)

            if interval is not None:
                self._interval_hooks.append(
                    (method, interval, immediate)
                )

            if cron_meta is not None:
                schedule, tz = cron_meta
                self._cron_hooks.append((method, schedule, tz))

    async def _run_interval(
        self,
        hook: LifecycleHook,
        seconds: float,
        immediate: bool,
    ) -> None:
        if not immediate:
            await asyncio.sleep(seconds)

        while True:
            try:
                await hook()

            except asyncio.CancelledError:
                raise

            except Exception:
                logger.exception(f"Interval execution failed for {hook.__qualname__}")

            await asyncio.sleep(seconds)

    async def _run_cron(
        self,
        hook: LifecycleHook,
        schedule: CronSchedule,
        tz: tzinfo | None,
    ) -> None:
        while True:
            now = datetime.now(tz)
            next_dt = schedule.next_run(now)
            delay = max(0.0, (next_dt - now).total_seconds())
            await asyncio.sleep(delay)
            try:
                await hook()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception(f"Cron execution failed for {hook.__qualname__}")

    async def startup(self) -> None:
        if self._started:
            return

        for hook in self._startup_hooks:
            logger.debug(f"Starting {hook.__qualname__}")

            await hook()

        for hook, seconds, immediate in self._interval_hooks:
            logger.debug(f"Starting interval {hook.__qualname__} every {seconds}s")

            task = asyncio.create_task(
                self._run_interval(
                    hook,
                    seconds,
                    immediate,
                ),
                name=f"interval:{hook.__qualname__}",
            )

            self._interval_tasks.append(task)

        for hook, schedule, tz in self._cron_hooks:
            logger.debug(f"Starting cron {hook.__qualname__} ({schedule.expression})")
            task = asyncio.create_task(
                self._run_cron(hook, schedule, tz),
                name=f"cron:{hook.__qualname__}",
            )
            self._interval_tasks.append(task)

        self._shutting_down = False
        self._started = True

    async def shutdown(self) -> None:
        self._shutting_down = True
        for task in self._interval_tasks:
            logger.debug(f"Stopping {task.get_name()}")

            task.cancel()

        if self._interval_tasks:
            await asyncio.gather(
                *self._interval_tasks,
                return_exceptions=True,
            )

            self._interval_tasks.clear()

        for hook in reversed(self._shutdown_hooks):
            try:
                logger.debug(f"Stopping {hook.__qualname__}")

                await hook()

            except Exception:
                logger.exception(f"Failed to stop {hook.__qualname__}")

        self._started = False
        self._shutting_down = False
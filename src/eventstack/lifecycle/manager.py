import asyncio
import inspect
import logging

from collections.abc import Awaitable, Callable


logger = logging.getLogger(__name__)

LifecycleHook = Callable[[], Awaitable[None]]


class LifecycleManager:
    def __init__(self) -> None:
        self._startup_hooks: list[LifecycleHook] = []
        self._shutdown_hooks: list[LifecycleHook] = []

        self._interval_hooks: list[
            tuple[LifecycleHook, float, bool]
        ] = []

        self._interval_tasks: list[asyncio.Task[None]] = []

        self._started = False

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

            if not is_startup and not is_shutdown and interval is None:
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
                logger.exception(
                    "Interval execution failed for %s",
                    hook.__qualname__,
                )

            await asyncio.sleep(seconds)

    async def startup(self) -> None:
        if self._started:
            return

        for hook in self._startup_hooks:
            logger.info(
                "Starting %s",
                hook.__qualname__,
            )

            await hook()

        for hook, seconds, immediate in self._interval_hooks:
            logger.info(
                "Starting interval %s every %s seconds",
                hook.__qualname__,
                seconds,
            )

            task = asyncio.create_task(
                self._run_interval(
                    hook,
                    seconds,
                    immediate,
                ),
                name=f"interval:{hook.__qualname__}",
            )

            self._interval_tasks.append(task)

        self._started = True

    async def shutdown(self) -> None:
        for task in self._interval_tasks:
            logger.info(
                "Stopping %s",
                task.get_name(),
            )

            task.cancel()

        if self._interval_tasks:
            await asyncio.gather(
                *self._interval_tasks,
                return_exceptions=True,
            )

            self._interval_tasks.clear()

        for hook in reversed(self._shutdown_hooks):
            try:
                logger.info(
                    "Stopping %s",
                    hook.__qualname__,
                )

                await hook()

            except Exception:
                logger.exception(
                    "Failed to stop %s",
                    hook.__qualname__,
                )

        self._started = False
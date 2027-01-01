import asyncio
import math
import time
from collections.abc import Mapping
from typing import Any

from ..core.container import Container
from ..dto import validate_endpoint_input
from ..exceptions import EventStackException, ExceptionRegistry, RequestTimeoutException
from ..guards import GuardRegistry, Headers, RequestContext, set_request_context
from ..logger import Logger
from ..logger.context import set_request
from ..metrics import Metrics
from ..middleware import MiddlewareRegistry
from ..throttle import (
    MemoryThrottleStore,
    ThrottleRegistry,
    ThrottleStore,
    enforce_throttle,
)
from .dto import ApiRequest, ApiResponse
from .router import ApiRouter

_router_logger = Logger("Router")


class Dispatcher:
    def __init__(
        self,
        router: ApiRouter,
        container: Container | None = None,
        exceptions: ExceptionRegistry | None = None,
        guards: GuardRegistry | None = None,
        middleware: MiddlewareRegistry | None = None,
        throttle: ThrottleRegistry | None = None,
        metrics: Metrics | None = None,
    ) -> None:
        self.router = router
        self.container = container
        self.exceptions = exceptions
        self.guards = guards if guards is not None else GuardRegistry()
        self.middleware = middleware if middleware is not None else MiddlewareRegistry()
        self.throttle = throttle if throttle is not None else ThrottleRegistry()
        self.metrics = metrics
        self._default_throttle_store = MemoryThrottleStore()

    def _handle_known_exception(
        self,
        request: ApiRequest,
        exc: EventStackException,
        duration_ms: float,
    ) -> ApiResponse:
        if exc.status >= 500:
            _router_logger.error(
                f"✗ {request.action} ({exc.status} {exc.code}): {exc.message}",
                duration_ms=duration_ms,
                status=exc.status,
                code=exc.code,
            )
        else:
            _router_logger.warning(
                f"✗ {request.action} ({exc.status} {exc.code}): {exc.message}",
                duration_ms=duration_ms,
                status=exc.status,
                code=exc.code,
            )
        return ApiResponse(
            id=request.id,
            success=False,
            error=exc.message,
            status=exc.status,
            code=exc.code,
            details=exc.details,
        )

    async def dispatch(
        self,
        request: ApiRequest,
        *,
        transport: str | None = None,
        transport_type: type | None = None,
        headers: Mapping[str, Any] | None = None,
        timeout: float | None = None,
        state: Mapping[str, Any] | None = None,
        user: Any = None,
        roles_only: bool = False,
        response_headers: dict[str, str] | None = None,
    ) -> ApiResponse:
        handler = self.router.resolve(
            request.action,
            transport_name=transport,
            transport_type=transport_type,
        )

        if handler is None:
            return ApiResponse(
                id=request.id,
                success=False,
                error="Endpoint not found",
                status=404,
                code="NOT_FOUND",
            )

        merged_headers: dict[str, Any] = dict(request.headers)
        if headers:
            merged_headers.update(headers)
        hdrs = Headers(merged_headers)
        req_id = (
            hdrs.get("x-request-id")
            or (request.id.strip() if isinstance(request.id, str) and request.id.strip() else None)
        )
        transport_label = (
            transport
            or (transport_type.__name__.lower() if transport_type is not None else "internal")
        )
        is_public, route_guards = self.router.guards_for(request.action)
        route_roles = self.router.roles_for(request.action)
        route_middleware = self.router.middleware_for(request.action)
        route_throttle = self.router.throttle_for(request.action)
        effective_throttle = (
            None
            if route_throttle is False
            else (route_throttle if route_throttle is not None else self.throttle.default_rule)
        )
        ctx = RequestContext(
            action=request.action,
            request_id=req_id or request.id,
            transport=transport_label,
            headers=hdrs,
            data=request.data,
            user=user,
            roles=route_roles,
            state=dict(state) if state else {},
        )

        async def _run_endpoint() -> Any:
            await self.guards.execute(
                route_guards,
                ctx,
                container=self.container,
                is_public=is_public,
                roles_only=roles_only,
            )
            if effective_throttle is not None:
                store = (
                    self.container.resolve(ThrottleStore)
                    if self.container is not None and self.container.has(ThrottleStore)
                    else self._default_throttle_store
                )
                await enforce_throttle(effective_throttle, ctx, store)
            validated_kwargs = validate_endpoint_input(
                handler,
                request.data,
                context=ctx,
            )
            return await handler(**validated_kwargs)

        async def _execute() -> Any:
            if self.container is not None:
                async with self.container.scope():
                    return await self.middleware.execute(
                        route_middleware,
                        ctx,
                        _run_endpoint,
                        container=self.container,
                    )
            return await self.middleware.execute(
                route_middleware,
                ctx,
                _run_endpoint,
                container=None,
            )

        with set_request(req_id), set_request_context(ctx):
            _router_logger.debug(f"→ {request.action}")
            start = time.perf_counter()
            if self.metrics is not None:
                self.metrics.add_gauge("eventstack_rpc_in_flight", 1)
            response_status = 500
            try:
                if timeout is not None:
                    result = await asyncio.wait_for(_execute(), timeout=timeout)
                else:
                    result = await _execute()

                duration_ms = round((time.perf_counter() - start) * 1000, 1)
                _router_logger.debug(
                    f"← {request.action} ({duration_ms:.0f}ms)",
                    duration_ms=duration_ms,
                )
                response_status = 200
                return ApiResponse(
                    id=request.id,
                    success=True,
                    data=result,
                )

            except TimeoutError:
                duration_ms = round((time.perf_counter() - start) * 1000, 1)
                response_status = 408
                return self._handle_known_exception(
                    request,
                    RequestTimeoutException(f"Request timed out after {timeout}s"),
                    duration_ms,
                )

            except EventStackException as exc:
                duration_ms = round((time.perf_counter() - start) * 1000, 1)
                response_status = exc.status
                return self._handle_known_exception(request, exc, duration_ms)

            except Exception as exc:
                duration_ms = round((time.perf_counter() - start) * 1000, 1)
                mapped = None
                if self.exceptions is not None:
                    try:
                        mapped = self.exceptions.resolve(exc)
                    except Exception:
                        _router_logger.exception(
                            f"✗ Exception mapper failed for {type(exc).__name__}",
                            duration_ms=duration_ms,
                        )
                if mapped is not None:
                    response_status = mapped.status
                    return self._handle_known_exception(request, mapped, duration_ms)

                _router_logger.exception(
                    f"✗ {request.action} failed",
                    duration_ms=duration_ms,
                )
                response_status = 500
                return ApiResponse(
                    id=request.id,
                    success=False,
                    error="Internal server error",
                    status=500,
                    code="INTERNAL_SERVER_ERROR",
                )
            finally:
                if response_headers is not None:
                    if ctx.request_id:
                        response_headers["X-Request-Id"] = ctx.request_id
                    if "throttle_limit" in ctx.state:
                        response_headers["X-RateLimit-Limit"] = str(ctx.state["throttle_limit"])
                    if "throttle_remaining" in ctx.state:
                        response_headers["X-RateLimit-Remaining"] = str(
                            ctx.state["throttle_remaining"]
                        )
                    if "throttle_retry_after" in ctx.state:
                        response_headers["Retry-After"] = str(
                            max(1, math.ceil(float(ctx.state["throttle_retry_after"])))
                        )
                if self.metrics is not None:
                    elapsed_s = time.perf_counter() - start
                    self.metrics.add_gauge("eventstack_rpc_in_flight", -1)
                    self.metrics.inc(
                        "eventstack_rpc_requests_total",
                        action=request.action,
                        status=response_status,
                    )
                    self.metrics.observe(
                        "eventstack_rpc_duration_seconds",
                        elapsed_s,
                        action=request.action,
                    )

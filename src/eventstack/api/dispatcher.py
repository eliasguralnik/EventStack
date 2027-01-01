import time

from ..core.container import Container
from ..logger import Logger
from ..logger.context import set_request
from .dto import ApiRequest, ApiResponse
from .router import ApiRouter

_router_logger = Logger("Router")


class Dispatcher:
    def __init__(self, router: ApiRouter, container: Container | None = None) -> None:
        self.router = router
        self.container = container

    async def dispatch(
        self,
        request: ApiRequest,
        *,
        transport: str | None = None,
        transport_type: type | None = None,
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
            )

        req_id = request.id.strip() if isinstance(request.id, str) and request.id.strip() else None
        with set_request(req_id):
            _router_logger.debug(f"→ {request.action}")
            start = time.perf_counter()
            try:
                if self.container is not None:
                    async with self.container.scope():
                        result = await handler(**request.data)
                else:
                    result = await handler(**request.data)

                duration_ms = round((time.perf_counter() - start) * 1000, 1)
                _router_logger.debug(
                    f"← {request.action} ({duration_ms:.0f}ms)",
                    duration_ms=duration_ms,
                )
                return ApiResponse(
                    id=request.id,
                    success=True,
                    data=result,
                )

            except Exception:
                duration_ms = round((time.perf_counter() - start) * 1000, 1)
                _router_logger.exception(
                    f"✗ {request.action} failed",
                    duration_ms=duration_ms,
                )
                return ApiResponse(
                    id=request.id,
                    success=False,
                    error="Internal server error",
                )

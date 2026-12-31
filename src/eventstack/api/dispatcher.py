import logging

from ..core.container import Container
from .dto import ApiRequest, ApiResponse
from .router import ApiRouter

logger = logging.getLogger(__name__)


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

        try:
            if self.container is not None:
                async with self.container.scope():
                    result = await handler(**request.data)
            else:
                result = await handler(**request.data)

            return ApiResponse(
                id=request.id,
                success=True,
                data=result,
            )

        except Exception:
            logger.exception(
                "Failed to execute endpoint: %s",
                request.action,
            )

            return ApiResponse(
                id=request.id,
                success=False,
                error="Internal server error",
            )

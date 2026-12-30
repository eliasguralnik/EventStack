import logging

from .dto import ApiRequest, ApiResponse
from .router import ApiRouter


logger = logging.getLogger(__name__)


class Dispatcher:
    def __init__(self, router: ApiRouter) -> None:
        self.router = router

    async def dispatch(self, request: ApiRequest) -> ApiResponse:
        handler = self.router.resolve(request.action)

        if handler is None:
            return ApiResponse(
                id=request.id,
                success=False,
                error="Endpoint not found",
            )

        try:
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
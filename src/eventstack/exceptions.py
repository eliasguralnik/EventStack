"""Protocol-agnostic typed exceptions modeled after NestJS built-in exceptions."""
from __future__ import annotations

from typing import Any


class EventStackException(Exception):
    """Base application exception understood by HTTP, WebSocket, gRPC, and brokers."""

    default_status: int = 500
    default_code: str = "INTERNAL_SERVER_ERROR"
    default_message: str = "Internal Server Error"

    def __init__(
        self,
        message: str | None = None,
        status: int | None = None,
        *,
        code: str | None = None,
        details: Any = None,
    ) -> None:
        self.message = self.default_message if message is None else message
        self.status = self.default_status if status is None else status
        self.code = self.default_code if code is None else code
        self.details = details
        super().__init__(self.message)


HttpException = EventStackException


# --- 4xx Client Exceptions ---


class BadRequestException(EventStackException):
    default_status = 400
    default_code = "BAD_REQUEST"
    default_message = "Bad Request"


class UnauthorizedException(EventStackException):
    default_status = 401
    default_code = "UNAUTHORIZED"
    default_message = "Unauthorized"


class ForbiddenException(EventStackException):
    default_status = 403
    default_code = "FORBIDDEN"
    default_message = "Forbidden"


class NotFoundException(EventStackException):
    default_status = 404
    default_code = "NOT_FOUND"
    default_message = "Not Found"


class MethodNotAllowedException(EventStackException):
    default_status = 405
    default_code = "METHOD_NOT_ALLOWED"
    default_message = "Method Not Allowed"


class NotAcceptableException(EventStackException):
    default_status = 406
    default_code = "NOT_ACCEPTABLE"
    default_message = "Not Acceptable"


class RequestTimeoutException(EventStackException):
    default_status = 408
    default_code = "REQUEST_TIMEOUT"
    default_message = "Request Timeout"


class ConflictException(EventStackException):
    default_status = 409
    default_code = "CONFLICT"
    default_message = "Conflict"


class GoneException(EventStackException):
    default_status = 410
    default_code = "GONE"
    default_message = "Gone"


class PayloadTooLargeException(EventStackException):
    default_status = 413
    default_code = "PAYLOAD_TOO_LARGE"
    default_message = "Payload Too Large"


class UnsupportedMediaTypeException(EventStackException):
    default_status = 415
    default_code = "UNSUPPORTED_MEDIA_TYPE"
    default_message = "Unsupported Media Type"


class UnprocessableEntityException(EventStackException):
    default_status = 422
    default_code = "UNPROCESSABLE_ENTITY"
    default_message = "Unprocessable Entity"


class TooManyRequestsException(EventStackException):
    default_status = 429
    default_code = "TOO_MANY_REQUESTS"
    default_message = "Too Many Requests"


# --- 5xx Server Exceptions ---


class InternalServerErrorException(EventStackException):
    default_status = 500
    default_code = "INTERNAL_SERVER_ERROR"
    default_message = "Internal Server Error"


class NotImplementedException(EventStackException):
    default_status = 501
    default_code = "NOT_IMPLEMENTED"
    default_message = "Not Implemented"


class BadGatewayException(EventStackException):
    default_status = 502
    default_code = "BAD_GATEWAY"
    default_message = "Bad Gateway"


class ServiceUnavailableException(EventStackException):
    default_status = 503
    default_code = "SERVICE_UNAVAILABLE"
    default_message = "Service Unavailable"


class GatewayTimeoutException(EventStackException):
    default_status = 504
    default_code = "GATEWAY_TIMEOUT"
    default_message = "Gateway Timeout"


class ExceptionRegistry:
    """Map external or domain exceptions to EventStackException instances using MRO lookup."""

    def __init__(self, mapping: dict[type[BaseException], Any] | None = None) -> None:
        self._mapping: dict[type[BaseException], Any] = dict(mapping or {})

    def resolve(self, exc: BaseException) -> EventStackException | None:
        for exc_type in type(exc).__mro__:
            handler = self._mapping.get(exc_type)
            if handler is None:
                continue
            if isinstance(handler, type) and issubclass(handler, EventStackException):
                msg = str(exc) or None
                return handler(msg)
            mapped = handler(exc)
            if not isinstance(mapped, EventStackException):
                raise TypeError(
                    f"Exception mapper for {exc_type.__name__} must return an EventStackException"
                )
            return mapped
        return None


__all__ = [
    "BadGatewayException",
    "BadRequestException",
    "ConflictException",
    "EventStackException",
    "ExceptionRegistry",
    "ForbiddenException",
    "GatewayTimeoutException",
    "GoneException",
    "HttpException",
    "InternalServerErrorException",
    "MethodNotAllowedException",
    "NotAcceptableException",
    "NotFoundException",
    "NotImplementedException",
    "PayloadTooLargeException",
    "RequestTimeoutException",
    "ServiceUnavailableException",
    "TooManyRequestsException",
    "UnauthorizedException",
    "UnprocessableEntityException",
    "UnsupportedMediaTypeException",
]

from typing import Any

from pydantic import BaseModel, Field


class ApiRequest(BaseModel):
    id: str
    action: str
    data: dict[str, Any] = Field(default_factory=dict)


class ApiResponse(BaseModel):
    id: str
    success: bool
    data: Any = None
    error: str | None = None
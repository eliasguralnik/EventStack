from pydantic import BaseModel, ConfigDict, Field


class BaseDto(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
    )

class EspDto(BaseDto):
    esp_id: str = Field(min_length=1)

class BackendDto(BaseDto):
    pass
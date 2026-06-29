from pydantic import BaseModel, field_validator
from pydantic_core import PydanticCustomError


class NotificationTokenRequest(BaseModel):
    token: str
    device_type: str

    @field_validator("token", mode="before")
    @classmethod
    def validate_token(cls, v):
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "token must be a string.")
        if not v.strip():
            raise PydanticCustomError("custom", "token is required.")
        return v

    @field_validator("device_type", mode="before")
    @classmethod
    def validate_device_type(cls, v):
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "device_type must be a string.")
        if not v.strip():
            raise PydanticCustomError("custom", "device_type is required.")
        allowed = {"android", "ios", "web"}
        if v.lower() not in allowed:
            raise PydanticCustomError(
                "custom", f"device_type must be one of: {', '.join(allowed)}"
            )
        return v.lower()

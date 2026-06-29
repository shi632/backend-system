from pydantic import BaseModel, field_validator
from pydantic_core import PydanticCustomError


class ForgotPasswordRequest(BaseModel):
    email: str

    @field_validator("email")
    @classmethod
    def validate_email(cls, value):
        if not value or not value.strip():
            raise PydanticCustomError("custom", "Email is required")
        if "@" not in value or "." not in value.split("@")[-1]:
            raise PydanticCustomError("custom", "Invalid email format")
        return value

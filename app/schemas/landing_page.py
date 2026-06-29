from pydantic import BaseModel, EmailStr, field_validator
from pydantic_core import PydanticCustomError


class ContactFormRequest(BaseModel):
    full_name: str
    email: EmailStr
    phone_number: str
    message: str

    @field_validator("full_name", mode="before")
    @classmethod
    def validate_full_name(cls, value):
        if not value or not value.strip():
            raise PydanticCustomError("custom", "Full name is required")
        if len(value.strip()) < 2:
            raise PydanticCustomError(
                "custom", "Full name must be at least 2 characters long"
            )
        return value.strip()

    @field_validator("phone_number", mode="before")
    @classmethod
    def validate_phone_number(cls, value):
        if not value or not value.strip():
            raise PydanticCustomError("custom", "Phone number is required")
        # Remove common separators for validation
        cleaned = value.strip().replace(" ", "").replace("-", "").replace("(", "").replace(")", "")
        if len(cleaned) < 10:
            raise PydanticCustomError(
                "custom", "Phone number must be at least 10 digits"
            )
        return value.strip()

    @field_validator("message", mode="before")
    @classmethod
    def validate_message(cls, value):
        if not value or not value.strip():
            raise PydanticCustomError("custom", "Message is required")
        if len(value.strip()) < 10:
            raise PydanticCustomError(
                "custom", "Message must be at least 10 characters long"
            )
        return value.strip()

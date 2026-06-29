from pydantic import BaseModel, EmailStr, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.validators.common_validators import validate_email_field


class LoginRequest(BaseModel):
    email: EmailStr
    password: str

    @model_validator(mode="before")
    def check_missing_keys(cls, values):
        email = values.get("email", "")
        password = values.get("password", "")

        if "email" not in values or not email:
            raise PydanticCustomError("custom", "Email is required")
        if "password" not in values or not password:
            raise PydanticCustomError("custom", "Password is required")
        # Use common validator for email format
        validate_email_field(email)
        return values


class OTPRequest(BaseModel):
    email: str

    @field_validator("email", mode="before")
    @classmethod
    def validate_email(cls, value):
        return validate_email_field(value)


class OTPVerifyRequest(BaseModel):
    email: str
    otp: str

    @field_validator("email", mode="before")
    @classmethod
    def validate_email(cls, value):
        return validate_email_field(value)

    @field_validator("otp", mode="before")
    @classmethod
    def validate_otp(cls, value):
        if not isinstance(value, str):
            raise PydanticCustomError("custom", "OTP must be a string")
        if not value or not value.strip():
            raise PydanticCustomError("custom", "OTP is required")
        if not value.isdigit() or len(value) != 6:
            raise PydanticCustomError("custom", "OTP must be a 6-digit number")
        return value

    # @field_validator("password", mode='before')
    # def validate_password(cls, value):
    #     if len(value) < 8:
    #         return ErrorResponse(
    #             code=400, message="Password must be at least 8 characters long."
    #         )
    #     if not any(char.isdigit() for char in value):
    #         return response.ErrorResponse(
    #             code=400, message="Password must contain at least one number."
    #         )
    #     if not any(char.isupper() for char in value):
    #         return response.ErrorResponse(
    #             code=400, message='''Password must contain at least one uppercase
    #                                     letter.'''
    #         )
    #     if not any(char.islower() for char in value):
    #         return response.ErrorResponse(
    #             code=400, message="Password must contain at least one
    # lowercase letter."
    #         )
    #     return value

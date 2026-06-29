import re
from datetime import date, datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from pydantic_core import PydanticCustomError

from app.validators.common_validators import PaginationSchema


class WorkforceSize(str, Enum):
    """Allowed workforce-size buckets shown on the marketing form."""

    SIZE_1_25 = "1-25"
    SIZE_26_100 = "26-100"
    SIZE_101_500 = "101-500"
    SIZE_501_1000 = "501-1000"
    SIZE_1000_PLUS = "1000+"


_COUNTRY_CODE_RE = re.compile(r"^\+?\d{1,4}$")
_PHONE_RE = re.compile(r"^\d{6,15}$")


class ConnectionRequestCreate(BaseModel):
    """Payload accepted by `POST /connection-request`."""

    full_name: str = Field(..., min_length=2, max_length=120)
    work_email: EmailStr
    company: Optional[str] = Field(default=None, max_length=200)
    country_code: Optional[str] = Field(
        default=None, max_length=8, examples=["+91", "+1"]
    )
    phone: Optional[str] = Field(default=None, max_length=20)
    workforce_size: Optional[WorkforceSize] = None
    # User-facing label on the form: "What are you trying to fix?"
    message: Optional[str] = Field(
        default=None,
        max_length=2000,
        alias="what_are_you_trying_to_fix",
        description="Optional free-text describing the problem the user wants to solve.",
    )

    model_config = ConfigDict(populate_by_name=True, str_strip_whitespace=True)

    @field_validator("full_name", mode="before")
    @classmethod
    def _validate_full_name(cls, value):
        if not value or not str(value).strip():
            raise PydanticCustomError("custom", "Full name is required")
        cleaned = str(value).strip()
        if len(cleaned) < 2:
            raise PydanticCustomError(
                "custom", "Full name must be at least 2 characters long"
            )
        return cleaned

    @field_validator("company", mode="before")
    @classmethod
    def _validate_company(cls, value):
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None

    @field_validator("country_code", mode="before")
    @classmethod
    def _validate_country_code(cls, value):
        if value is None:
            return None
        cleaned = str(value).strip().replace(" ", "")
        if not cleaned:
            return None
        if not _COUNTRY_CODE_RE.match(cleaned):
            raise PydanticCustomError(
                "custom",
                "Country code must be 1-4 digits, optionally prefixed with '+'",
            )
        return cleaned if cleaned.startswith("+") else f"+{cleaned}"

    @field_validator("phone", mode="before")
    @classmethod
    def _validate_phone(cls, value):
        if value is None:
            return None
        digits = re.sub(r"[\s\-()]", "", str(value).strip())
        if not digits:
            return None
        if not _PHONE_RE.match(digits):
            raise PydanticCustomError(
                "custom", "Phone number must contain 6-15 digits"
            )
        return digits

    @field_validator("message", mode="before")
    @classmethod
    def _normalize_message(cls, value):
        if value is None:
            return None
        cleaned = str(value).strip()
        return cleaned or None

    @field_validator("workforce_size", mode="before")
    @classmethod
    def _normalize_workforce_size(cls, value):
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value


class ConnectionRequestResponse(BaseModel):
    """Public representation of a stored connection request."""

    id: int
    full_name: str
    company: Optional[str] = None
    work_email: EmailStr
    country_code: Optional[str] = None
    phone: Optional[str] = None
    workforce_size: Optional[WorkforceSize] = None
    message: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ConnectionRequestFilters(PaginationSchema):
    """Query-string filters for the authenticated list endpoint."""

    search: Optional[str] = Field(
        default=None,
        description="Partial match on full_name, company, work_email or phone.",
    )
    workforce_size: Optional[WorkforceSize] = None
    from_date: Optional[date] = Field(
        default=None, description="Filter created_at >= from_date (inclusive)."
    )
    to_date: Optional[date] = Field(
        default=None, description="Filter created_at <= to_date (inclusive)."
    )
    is_all: bool = Field(
        default=False,
        description="If true, returns every record and ignores pagination.",
    )


class ConnectionRequestListData(BaseModel):
    page: int
    page_size: int
    total_records: int
    total_pages: int
    connection_requests: List[ConnectionRequestResponse]

"""Step 5 -- Miscellaneous costs."""

from typing import List, Optional

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

from app.utils.utils import normalize_string

from ._common import _validate_non_negative_number


# ===========================================================================
# Request payloads
# ===========================================================================
class BudgetMiscItem(BaseModel):
    id: Optional[int] = None
    description: str
    remarks: Optional[str] = None
    amount: float

    @field_validator("description", mode="before")
    @classmethod
    def _desc(cls, v):
        if not v or not isinstance(v, str):
            raise PydanticCustomError("custom", "description is required.")
        return normalize_string(v)

    @field_validator("remarks", mode="before")
    @classmethod
    def _rem(cls, v):
        if v in (None, ""):
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "remarks must be a string.")
        return normalize_string(v)

    @field_validator("amount", mode="before")
    @classmethod
    def _amt(cls, v):
        return _validate_non_negative_number(v, "amount")


class BudgetMiscBulkUpsert(BaseModel):
    items: List[BudgetMiscItem] = Field(default_factory=list)


# ===========================================================================
# Response shapes
# ===========================================================================
class MiscItemOut(BaseModel):
    id: int
    description: Optional[str] = None
    remarks: Optional[str] = None
    amount: float = 0.0


class MiscOut(BaseModel):
    budget_id: int
    projected_misc_cost: float = 0.0
    items: List[MiscItemOut] = []

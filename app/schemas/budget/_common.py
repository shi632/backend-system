"""Shared building blocks for budget schemas.

Houses the cross-module validator helpers and the small reusable response
refs (`{id, name}` / `{id, code, name}` / status block). Anything imported
by more than one submodule lives here so the per-step files have a clean
dependency graph.
"""

from decimal import Decimal
from typing import Optional

from pydantic import BaseModel
from pydantic_core import PydanticCustomError


# ---------------------------------------------------------------------------
# Shared validators
# ---------------------------------------------------------------------------
def _validate_positive_int(v, field_name: str, allow_zero: bool = True):
    if v is None:
        raise PydanticCustomError("custom", f"{field_name} is required.")
    if not isinstance(v, int) or isinstance(v, bool):
        raise PydanticCustomError("custom", f"{field_name} must be an integer.")
    if allow_zero and v < 0:
        raise PydanticCustomError("custom", f"Invalid {field_name}")
    if not allow_zero and v <= 0:
        raise PydanticCustomError("custom", f"Invalid {field_name}")
    return v


def _validate_non_negative_number(v, field_name: str):
    if v is None:
        raise PydanticCustomError("custom", f"{field_name} is required.")
    if isinstance(v, bool) or not isinstance(v, (int, float, Decimal)):
        raise PydanticCustomError("custom", f"{field_name} must be a number.")
    if float(v) < 0:
        raise PydanticCustomError("custom", f"Invalid {field_name}")
    return v


# ---------------------------------------------------------------------------
# Reusable response refs
# ---------------------------------------------------------------------------
class _IdNameRef(BaseModel):
    """Reusable `{id, name}` reference (project, employee, etc.)."""

    id: Optional[int] = None
    name: Optional[str] = None


class _ClientRef(BaseModel):
    id: Optional[int] = None
    name: Optional[str] = None
    display_name: Optional[str] = None


class _CircleRef(BaseModel):
    id: Optional[int] = None
    code: Optional[str] = None
    name: Optional[str] = None


class _BudgetStatusOut(BaseModel):
    code: Optional[int] = None
    label: Optional[str] = None

"""Shared building blocks for report schemas.

Houses the cross-module base filter, the small reusable ``Ref`` response
shapes (``{id, name}`` / ``{id, code, name}``) and the dynamically built
``VendorType`` enum. Anything imported by more than one report submodule
lives here so per-report files have a clean dependency graph.
"""

from enum import Enum

from pydantic import BaseModel, Field

from app.crud.vendors.constants import VendorType as _VendorTypeConst


# ---------------------------------------------------------------------------
# Pagination base
# ---------------------------------------------------------------------------
class PaginationFilter(BaseModel):
    """Shared pagination params for all paginated reports."""

    page: int = Field(1, ge=1, description="1-based page number.")
    page_size: int = Field(10, ge=1, le=200, description="Rows per page.")


# ---------------------------------------------------------------------------
# Reusable response refs (embedded in report rows)
# ---------------------------------------------------------------------------
class SiteRef(BaseModel):
    """Minimal site reference embedded in report rows."""

    id: int
    site_id: str
    site_name: str


class EmployeeRef(BaseModel):
    """Minimal employee reference embedded in report rows."""

    employee_id: int
    name: str
    designation: str


class ProjectRef(BaseModel):
    """Minimal project reference embedded in report rows."""

    id: int
    project_code: str
    project_name: str


class ClientRef(BaseModel):
    """Minimal client reference embedded in report rows."""

    id: int
    company_name: str
    display_name: str


class CircleRef(BaseModel):
    """Minimal circle reference embedded in report rows."""

    id: int
    code: str
    name: str


class VendorRef(BaseModel):
    """Minimal vendor reference embedded in report rows."""

    id: int
    vendor_code: str
    vendor_name: str


# ---------------------------------------------------------------------------
# Vendor categorisation enum
# ---------------------------------------------------------------------------
# Built dynamically from the canonical constants class in
# ``app.crud.vendors.constants``. Single source of truth: adding a new
# vendor type there immediately makes it a valid filter value here.
# Members:   VendorType.SERVICE, VendorType.TRANSPORTER, ...
# str value: "service", "transporter", ...
VendorType = Enum(
    "VendorType",
    {name: name.lower() for name in _VendorTypeConst.NAMES},
    type=str,
)
VendorType.__doc__ = (
    "Vendor categorisation. Values mirror the integer codes defined in "
    "``app.crud.vendors.constants.VendorType``; consumers pass the "
    "lowercase name (e.g. ``service``, ``transporter``) as the "
    "query-string value."
)

"""Step 3 -- Site targets + Purchase-Order scope.

Request payload (`SiteTargetsBulkUpsert`) covers both site targets and PO
scope in a single Step-3 save. Two response shapes are exposed:

  * `SiteTargetsResponse` -- the Step-3 endpoint's own response (typed
    envelope so the route can declare a `response_model`).
  * `SiteTargetsLegacyOut` / `POsLegacyOut` -- the slimmer per-section
    builders used by `FullBudgetOut` (Step-6 aggregate).
"""

from typing import List, Optional

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

from ._common import _validate_positive_int


# ===========================================================================
# Request payloads
# ===========================================================================
class SiteTargetItem(BaseModel):
    """Sites-per-month target for a single team member of the budget.

    Identified by `row_id` -- the originating `budget_team_members.id`.
    `row_id` is the only stable identifier that covers both real employees
    and dummy / placeholder team rows (where the team member carries no
    `employee_id`). `employee_id` is accepted for backward compatibility:
    if `row_id` is omitted it is resolved from `(budget, employee_id)`,
    which is unambiguous only when the employee appears in exactly one
    role tier of this budget.
    """

    row_id: Optional[int] = None
    employee_id: Optional[int] = None
    sites_per_month: int

    @field_validator("row_id", mode="before")
    @classmethod
    def _row(cls, v):
        if v is None:
            return None
        return _validate_positive_int(v, "row_id", allow_zero=False)

    @field_validator("employee_id", mode="before")
    @classmethod
    def _eid(cls, v):
        if v is None:
            return None
        return _validate_positive_int(v, "employee_id", allow_zero=False)

    @field_validator("sites_per_month", mode="before")
    @classmethod
    def _spm(cls, v):
        return _validate_positive_int(v, "sites_per_month", allow_zero=True)

    @field_validator("sites_per_month", mode="after")
    @classmethod
    def _require_identifier(cls, v, info):
        # At least one of row_id / employee_id must be present so we can
        # match the entry to a concrete team member row.
        data = info.data
        if data.get("row_id") is None and data.get("employee_id") is None:
            raise PydanticCustomError(
                "custom",
                "Either row_id or employee_id is required for each site target.",
            )
        return v


class BudgetPOActivityItem(BaseModel):
    # `po_activity_id` is the `po_type_activities.id` row -- it encodes
    # the (PO, type-bucket, activity, rate) triplet picked by the user.
    # Using this PK instead of a bare `activity_id` removes the ambiguity
    # when the same activity exists under multiple type buckets of the
    # same PO. The client should obtain it from the `po_activity_id`
    # field returned by the GET PO endpoints.
    po_activity_id: int
    quantity: int

    @field_validator("po_activity_id", mode="before")
    @classmethod
    def _pta(cls, v):
        return _validate_positive_int(v, "po_activity_id", allow_zero=False)

    @field_validator("quantity", mode="before")
    @classmethod
    def _qty(cls, v):
        return _validate_positive_int(v, "quantity", allow_zero=True)


class BudgetPOItem(BaseModel):
    po_id: int
    activities: List[BudgetPOActivityItem] = Field(default_factory=list)

    @field_validator("po_id", mode="before")
    @classmethod
    def _po(cls, v):
        return _validate_positive_int(v, "po_id", allow_zero=False)


class SiteTargetsBulkUpsert(BaseModel):
    """Single Step-3 payload covering both site targets and PO scope.

    `site_targets` MUST contain exactly one entry per active team member of
    this budget (strict membership). `pos` follows the usual replace-style
    upsert: existing PO rows not in the payload are soft-deleted; activity
    rows under each PO are likewise replaced.

    `duration` is the overall project duration in months. It is persisted
    on the budget header (`duration_months`) and feeds `total_project_sites`
    and the monthly-availability calculation. Optional in the payload --
    omit to leave the current value unchanged.
    """

    site_targets: List[SiteTargetItem] = Field(default_factory=list)
    pos: List[BudgetPOItem] = Field(default_factory=list)
    duration: Optional[float] = None

    @field_validator("duration", mode="before")
    @classmethod
    def _duration(cls, v):
        if v in (None, ""):
            return None
        if not isinstance(v, (int, float)) or isinstance(v, bool) or v <= 0:
            raise PydanticCustomError(
                "custom", "duration must be a number > 0."
            )
        return float(v)


# ===========================================================================
# Step 3 -- Typed response (used by `SiteTargetsResponse`)
# ===========================================================================
class SiteTargetOut(BaseModel):
    # `id` is None for team members who have no saved site-target row yet --
    # the GET endpoint pre-populates them with sites_per_month=0 so the
    # frontend can render the full editable grid on first load.
    id: Optional[int] = None
    # `row_id` is the originating `budget_team_members.id`. It is the only
    # stable identifier for dummy / placeholder members (where
    # `employee_id` is None) and lets the client correlate site-target rows
    # with the team-step payload across saves.
    row_id: Optional[int] = None
    # None for dummy / placeholder team members that were planned before
    # the actual hire -- their name is carried on `employee_name`.
    employee_id: Optional[int] = None
    employee_name: Optional[str] = None
    is_dummy: bool = False
    # `role` mirrors the team-step grouping so the frontend can render the
    # site-target grid as a hierarchy (head -> circle_head -> pm -> team_lead
    # -> employee). `key` is the short form used in the team payload
    # ("head", "circle_head", ...); `label` is the full enum.
    role: Optional[dict] = None
    sites_per_month: int


class SiteTargetsPOActivityOut(BaseModel):
    id: int
    # `po_activity_id` is the source of truth for round-tripping back to
    # the upsert endpoint; `activity_id` / `activity_name` are derived
    # from `po_type_activities` for display only.
    po_activity_id: int
    activity_id: Optional[int] = None
    activity_name: Optional[str] = None
    quantity: int
    rate_per_activity: float
    per_site_total: float


class SiteTargetsPurchaseOrderRef(BaseModel):
    id: int
    po_number: Optional[str] = None
    po_date: Optional[str] = None


class SiteTargetsPOOut(BaseModel):
    id: int
    purchase_order: SiteTargetsPurchaseOrderRef
    per_site_subtotal: float
    total_revenue: float
    activities: List[SiteTargetsPOActivityOut] = Field(default_factory=list)


class MonthlyTeamMember(BaseModel):
    """Single team-member entry inside a monthly availability block.

    `employee_id` is optional because dummy / placeholder team rows
    (`is_dummy=True`) carry no real employee but still count toward the
    monthly headcount for capacity planning.
    """

    employee_id: Optional[int] = None
    employee_name: Optional[str] = None
    role_type: Optional[str] = None


class MonthlyAvailability(BaseModel):
    """Available team members for a single month after applying exclusions."""

    month: int
    headcount: int
    employees: List[MonthlyTeamMember] = Field(default_factory=list)


class SiteTargetsData(BaseModel):
    budget_id: int
    # Project duration in months -- mirrors `budget.duration_months`. Set
    # via the Step-3 payload so the frontend can keep duration and site
    # targets in sync in a single save.
    duration: float = 0.0
    total_sites_per_month: int
    total_project_sites: int
    projected_revenue: float
    site_targets: List[SiteTargetOut] = Field(default_factory=list)
    # Per-month roster after applying exclusions. One entry per month within
    # `duration_months` (rounded up). With zero exclusions every month lists
    # the full team.
    monthly_availability: List[MonthlyAvailability] = Field(default_factory=list)
    pos: List[SiteTargetsPOOut] = Field(default_factory=list)


class SiteTargetsResponse(BaseModel):
    code: int = 200
    message: str = "Sites targets saved successfully."
    success: bool = True
    # Optional so the same response_model is reusable for ErrorResponse /
    # unauthenticated early-returns (which carry data=None).
    data: Optional[SiteTargetsData] = None


# ===========================================================================
# Legacy slim shapes used by `FullBudgetOut` (Step-6 aggregate)
# ===========================================================================
class SiteTargetLegacyItemOut(BaseModel):
    id: int
    employee_id: Optional[int] = None
    employee_name: Optional[str] = None
    sites_per_month: int = 0


class SiteTargetsLegacyOut(BaseModel):
    budget_id: int
    total_sites_per_month: int = 0
    total_project_sites: int = 0
    site_targets: List[SiteTargetLegacyItemOut] = []


class POActivityLegacyOut(BaseModel):
    id: int
    po_activity_id: int
    activity_id: Optional[int] = None
    activity_name: Optional[str] = None
    quantity: Optional[int] = 0
    rate_per_activity: float = 0.0
    per_site_total: float = 0.0


class POPurchaseOrderRef(BaseModel):
    id: int
    po_number: Optional[str] = None
    po_date: Optional[str] = None


class BudgetPOLegacyOut(BaseModel):
    id: int
    purchase_order: POPurchaseOrderRef
    per_site_subtotal: float = 0.0
    total_revenue: float = 0.0
    activities: List[POActivityLegacyOut] = []


class POsLegacyOut(BaseModel):
    budget_id: int
    projected_revenue: float = 0.0
    total_project_sites: int = 0
    pos: List[BudgetPOLegacyOut] = []

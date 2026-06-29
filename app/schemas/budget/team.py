"""Step 2 -- Team schemas.

Bundles the four team-related concerns that share `TeamAssignmentItem` /
`TeamRoleBlockOut`:

  * Request:    `TeamAssignmentItem`, `TeamRoleBlock`, `TeamMembersByRole`,
                `TeamBulkUpsert`
  * Response:   `TeamMemberRowOut`, `TeamRoleBlockOut`,
                `TeamMembersByRoleOut`, `TeamOut`
  * Candidates: `TeamCandidateRoleRef`, `TeamCandidateSalary`,
                `TeamCandidateOut`, `TeamCandidatesOut`
  * Customization: `TeamCustomizationRoleItem`, `TeamCustomizationUpsert`,
                   `TeamCustomizationUpsertOut`, `TeamCustomizationClearOut`,
                   `TeamCustomizationRoleOut`, `TeamCustomizationMonthOut`,
                   `TeamCustomizationListOut`
"""

from decimal import Decimal
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.utils.utils import normalize_string

from ._common import _validate_positive_int


# ===========================================================================
# Request payloads
# ===========================================================================
class TeamAssignmentItem(BaseModel):
    """One member assigned to a role tier.

    A member is either a *real* employee (`employee_id` set) or a *dummy*
    placeholder for a yet-to-be-hired role (`employee_id` is None and
    `employee_name` carries the placeholder label). Exactly one of the two
    identifying fields must be provided.

    `row_id` lets the client preserve a dummy across subsequent PUTs --
    if echoed back from a previous response, the existing row is updated
    in place instead of being soft-deleted and recreated.
    """

    employee_id: Optional[int] = None
    employee_name: Optional[str] = None
    row_id: Optional[int] = None
    utilisation_percentage: Optional[float] = None
    monthly_ctc: Optional[float] = Field(None, ge=0)

    @field_validator("employee_id", mode="before")
    @classmethod
    def _eid(cls, v):
        if v in (None, ""):
            return None
        return _validate_positive_int(v, "employee_id", allow_zero=False)

    @field_validator("row_id", mode="before")
    @classmethod
    def _rid(cls, v):
        if v in (None, ""):
            return None
        return _validate_positive_int(v, "row_id", allow_zero=False)

    @field_validator("employee_name", mode="before")
    @classmethod
    def _name(cls, v):
        if v in (None, ""):
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "employee_name must be a string.")
        v = normalize_string(v)
        if not v:
            return None
        return v

    @model_validator(mode="after")
    def _require_employee_or_name(self):
        # Real employee XOR dummy placeholder -- never both, never neither.
        if self.employee_id is None and not self.employee_name:
            raise PydanticCustomError(
                "custom",
                "Either employee_id or employee_name (for a dummy member) is required.",
            )
        return self

    @field_validator("monthly_ctc", mode="before")
    @classmethod
    def _ctc(cls, v):
        if v in (None, ""):
            return None
        try:
            f = float(v)
        except (TypeError, ValueError):
            raise PydanticCustomError("custom", "monthly_ctc must be a number.")
        if f < 0:
            raise PydanticCustomError("custom", "monthly_ctc must be >= 0.")
        return f

    @field_validator("utilisation_percentage", mode="before")
    @classmethod
    def _util(cls, v):
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, (int, float, Decimal)):
            raise PydanticCustomError(
                "custom", "utilisation_percentage must be a number."
            )
        f = float(v)
        if f < 0 or f > 100:
            raise PydanticCustomError(
                "custom", "utilisation_percentage must be between 0 and 100."
            )
        return f


class TeamRoleBlock(BaseModel):
    """Per-role-tier block: the employees filling it.

    Headcount is derived from `len(data)` server-side -- the response carries
    it back on the role block.
    """

    data: List[TeamAssignmentItem] = Field(default_factory=list)

    @field_validator("data", mode="after")
    @classmethod
    def _no_duplicate_employees(cls, v):
        # Only enforce uniqueness for real employees -- dummy rows
        # (employee_id=None) are intentionally allowed in any number.
        seen = set()
        for item in v:
            if item.employee_id is None:
                continue
            if item.employee_id in seen:
                raise PydanticCustomError(
                    "custom",
                    f"Duplicate employee id {item.employee_id} in role block.",
                )
            seen.add(item.employee_id)
        return v


class TeamMembersByRole(BaseModel):
    """Role tiers for the team. All tiers are optional; omitted tiers are
    left untouched and tiers explicitly sent as `{"data": []}` are cleared."""

    head: Optional[TeamRoleBlock] = None
    circle_head: Optional[TeamRoleBlock] = None
    pm: Optional[TeamRoleBlock] = None
    team_lead: Optional[TeamRoleBlock] = None
    employee: Optional[TeamRoleBlock] = None


class TeamBulkUpsert(BaseModel):
    """Replace-style upsert keyed by role tier.

    Every role tier is optional. For each role key present in `members`:
      * The role tier is created if it doesn't exist, else updated.
      * Its assignments are replaced with the given `data` list (employees
        not in the list are soft-deleted; new employee ids are inserted).
    Omitted role keys are left untouched. To clear a tier, send
    `{"<role>": {"data": []}}`.
    """

    members: TeamMembersByRole


# ===========================================================================
# Response shapes -- GET/PUT `/budget/{id}/team`
# ===========================================================================
class TeamMemberRowOut(BaseModel):
    """One row inside a role tier's `data` list."""

    row_id: int
    employee_id: Optional[int] = None
    name: str = ""
    is_dummy: bool = False
    monthly_ctc: float = 0.0
    utilisation_percentage: Optional[float] = None


class TeamRoleBlockOut(BaseModel):
    """Per-role tier block (head / circle_head / pm / team_lead / employee)."""

    role_type: str
    headcount: int = 0
    monthly_cost_total: float = 0.0
    duration_months: float = 0.0
    total_cost: float = 0.0
    data: List[TeamMemberRowOut] = []


class TeamMembersByRoleOut(BaseModel):
    """All role tiers; every key is always present (empty block if no rows)."""

    head: TeamRoleBlockOut
    circle_head: TeamRoleBlockOut
    pm: TeamRoleBlockOut
    team_lead: TeamRoleBlockOut
    employee: TeamRoleBlockOut


class TeamOut(BaseModel):
    """Top-level shape for GET/PUT `/budget/{id}/team`."""

    budget_id: int
    total_headcount: int = 0
    projected_manpower_cost: float = 0.0
    members: TeamMembersByRoleOut


# ===========================================================================
# Team-candidates picker -- GET `/budget/{id}/team/candidates`
# ===========================================================================
class TeamCandidatesFilters(BaseModel):
    """Query-string filters for `GET /budget/{id}/team/candidates`."""

    role: str = Field(
        ...,
        description=(
            "Team-picker role key. One of: head, circle_head, pm, team_lead, employee."
        ),
    )
    search: Optional[str] = Field(
        None,
        description=(
            "Optional case-insensitive partial match across employee code, "
            "first/middle/last name, short name, email, and phone."
        ),
    )

    @field_validator("role", mode="before")
    @classmethod
    def _role(cls, v):
        if v in (None, ""):
            raise PydanticCustomError("custom", "role is required.")
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "role must be a string.")
        v = v.strip()
        if not v:
            raise PydanticCustomError("custom", "role is required.")
        return v

    @field_validator("search", mode="before")
    @classmethod
    def _search(cls, v):
        if v in (None, ""):
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "search must be a string.")
        return normalize_string(v)


class TeamCandidateRoleRef(BaseModel):
    """The role tier the picker is filtering for."""

    key: str
    label: str


class TeamCandidateSalary(BaseModel):
    """Monthly CTC for a candidate; `monthly_ctc` is None when absent /
    masked. Kept loose with `Any` so we can preserve the legacy `"********"`
    masked sentinel without forcing a wire-format change."""

    monthly_ctc: Optional[float] = None
    currency: Optional[str] = "INR"


class TeamCandidateOut(BaseModel):
    employee_id: int
    employee_code: Optional[str] = None
    name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    salary: Optional[TeamCandidateSalary] = None


class TeamCandidatesOut(BaseModel):
    """Shape returned by `GET /budget/{id}/team/candidates?role=<key>`."""

    role: TeamCandidateRoleRef
    salary_visible: bool = True
    salary_grant_expires_in: Optional[int] = None
    candidates: List[TeamCandidateOut] = []


# ===========================================================================
# Per-month team customization (role-tier headcount overrides)
# ===========================================================================
class TeamCustomizationRoleItem(BaseModel):
    """One `(role_type, count)` entry for a per-month role customization.

    `role_type` accepts either the canonical DB enum value (e.g.
    ``DELIVERY_HEAD``) or the short team-API key (e.g. ``head``); it is
    normalized to the DB enum form. `count` is the **required headcount**
    for that role in the given month -- can be lower than the planned
    tier headcount (some heads excluded), equal (no change), or higher
    (extra heads added to the month's manpower cost). 0 means the role is
    fully dropped for that month.
    """

    role_type: str = Field(
        ...,
        description=(
            "Role tier. Accepts canonical (DELIVERY_HEAD, CIRCLE_HEAD, "
            "PROJECT_MANAGER, TEAM_LEAD, EMPLOYEE) or short keys (head, "
            "circle_head, pm, team_lead, employee)."
        ),
    )
    count: int = Field(
        ...,
        ge=0,
        description="Required headcount for this role in the given month.",
    )

    @field_validator("role_type", mode="before")
    @classmethod
    def _role(cls, v):
        # Local import keeps this module free of an app->schema->app cycle.
        from app.crud.budget.constants import RoleType

        if v in (None, ""):
            raise PydanticCustomError("custom", "role_type is required.")
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "role_type must be a string.")
        raw = v.strip()
        if not raw:
            raise PydanticCustomError("custom", "role_type is required.")
        key = raw.lower()
        upper = raw.upper()
        # Accept short keys (head / circle_head / ...) or DB enum values.
        if key in RoleType.KEY_TO_ROLE:
            return RoleType.KEY_TO_ROLE[key]
        if upper in RoleType.values():
            return upper
        allowed = sorted(RoleType.values() | set(RoleType.KEY_TO_ROLE.keys()))
        raise PydanticCustomError(
            "custom",
            f"role_type must be one of: {', '.join(allowed)}.",
        )

    @field_validator("count", mode="before")
    @classmethod
    def _count(cls, v):
        return _validate_positive_int(v, "count", allow_zero=True)


class TeamCustomizationUpsert(BaseModel):
    """Per-month role customizations to upsert or clear.

    Used by `POST /budget/{id}/team/customization` (upserts) and
    `DELETE /budget/{id}/team/customization` (clears the listed roles for
    the month). Idempotent at the (month, role_type) grain.
    """

    month: int = Field(..., ge=1, description="1-based month within the budget duration")
    team: List[TeamCustomizationRoleItem] = Field(
        ...,
        min_length=1,
        description=(
            "Role-tier customizations for this month. Each item carries "
            "`role_type` + `count`, where `count` is the required headcount."
        ),
    )

    @field_validator("team")
    @classmethod
    def _dedupe(
        cls, v: list[TeamCustomizationRoleItem]
    ) -> list[TeamCustomizationRoleItem]:
        # Latest entry per role_type wins; lets clients re-send a payload
        # with corrections without 400ing on duplicate keys.
        merged: dict[str, TeamCustomizationRoleItem] = {}
        for item in v:
            merged[item.role_type] = item
        return list(merged.values())


class TeamCustomizationUpsertOut(BaseModel):
    """Shape returned by `POST /budget/{id}/team/customization`.

    Carries the recomputed `projected_manpower_cost` so the frontend can
    refresh the budget summary tile without a follow-up GET.
    """

    budget_id: int
    month: int
    customized: list[TeamCustomizationRoleItem]
    projected_manpower_cost: float


class TeamCustomizationClearOut(BaseModel):
    """Shape returned by `DELETE /budget/{id}/team/customization`.

    `cleared` lists the role tiers whose customization rows were cleared.
    """

    budget_id: int
    month: int
    cleared: list[TeamCustomizationRoleItem]
    projected_manpower_cost: float


class TeamCustomizationRoleOut(BaseModel):
    """One role-tier entry inside a month's team snapshot.

    `id` is populated only when an explicit customization row exists for
    the (month, role) pair; if the month uses the planned tier headcount
    as-is, `id` is None.
    """

    id: Optional[int] = None
    role_type: str
    role_key: Optional[str] = None
    count: int


class TeamCustomizationMonthOut(BaseModel):
    """All role tiers for a single month within the budget's duration."""

    month: int
    team: list[TeamCustomizationRoleOut]


class TeamCustomizationListOut(BaseModel):
    """Shape returned by `GET /budget/{id}/team/customization`."""

    budget_id: int
    duration_months: float
    max_month: int
    months: list[TeamCustomizationMonthOut]

"""Budget approval workflow -- request + response schemas.

Powers:
    POST /budget/{id}/approve   -- approve or reject (single endpoint)
    GET  /budget/{id}/approvals -- approval timeline (creation, submission,
                                   L1 approval, admin approval, full history)
"""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, field_validator
from pydantic_core import PydanticCustomError

from app.crud.budget.constants import BudgetApprovalAction
from app.utils.utils import normalize_string


# ===========================================================================
# Request
# ===========================================================================
class BudgetApprovalActionIn(BaseModel):
    """Body for POST /budget/{id}/approve.

    A single endpoint handles both approval and rejection so the client
    flow is symmetric. The acting user's *level* (L1 vs ADMIN) is derived
    server-side from their role -- it isn't part of the payload, so a
    client can't misrepresent their tier.
    """

    action: int
    comments: Optional[str] = None

    @field_validator("action", mode="before")
    @classmethod
    def _action(cls, v):
        if v in (None, ""):
            raise PydanticCustomError("custom", "action is required.")
        # Accept ints or numeric strings ("1"/"2"); reject anything else.
        if isinstance(v, bool) or not isinstance(v, (int, str)):
            raise PydanticCustomError("custom", "action must be an integer.")
        try:
            code = int(str(v).strip())
        except (TypeError, ValueError):
            raise PydanticCustomError("custom", "action must be an integer.")
        if code not in BudgetApprovalAction.values():
            allowed = ", ".join(
                f"{c}={BudgetApprovalAction.label(c)}"
                for c in sorted(BudgetApprovalAction.values())
            )
            raise PydanticCustomError(
                "custom",
                "action must be one of: " + allowed,
            )
        return code

    @field_validator("comments", mode="before")
    @classmethod
    def _comments(cls, v):
        if v in (None, ""):
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "comments must be a string.")
        return normalize_string(v)


# ===========================================================================
# Response -- shared mini refs
# ===========================================================================
class BudgetApprovalActorRef(BaseModel):
    """Minimal employee reference for an actor in the approval flow."""

    id: int
    name: str = ""
    role: Optional[str] = None


class BudgetApprovalEventOut(BaseModel):
    """One row from the `budget_approvals` audit table.

    Used as the entries inside the `history` list returned by
    `GET /budget/{id}/approvals`.
    """

    id: int
    level: str  # OPS | ADMIN
    action: int  # see BudgetApprovalAction (1=APPROVE, 2=REJECT)
    action_label: Optional[str] = None  # human-readable form of `action`
    actor: Optional[BudgetApprovalActorRef] = None
    comments: Optional[str] = None
    acted_at: Optional[datetime] = None


class BudgetApprovalStageOut(BaseModel):
    """A single approval stage's current state (timestamp + actor)."""

    at: Optional[datetime] = None
    by: Optional[BudgetApprovalActorRef] = None


# ===========================================================================
# Response -- POST /approve
# ===========================================================================
class BudgetApprovalActionOut(BaseModel):
    """Response for a successful approve / reject action."""

    budget_id: int
    status: int
    status_label: str
    level: str
    action: int
    action_label: str
    acted_at: datetime
    actor: BudgetApprovalActorRef


# ===========================================================================
# Response -- GET /approvals (timeline)
# ===========================================================================
class BudgetApprovalTimelineOut(BaseModel):
    """Full approval timeline for a single budget.

    Mirrors the latest-state columns on `project_budgets` (so the UI can
    render the four-stage progress bar from a single payload) and
    includes the append-only `history` from the audit table for full
    transparency on every approve / reject flip.
    """

    budget_id: int
    status: int
    status_label: str

    created: BudgetApprovalStageOut
    submitted: BudgetApprovalStageOut
    l1_approval: BudgetApprovalStageOut
    admin_approval: BudgetApprovalStageOut

    history: List[BudgetApprovalEventOut] = []

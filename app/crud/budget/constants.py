"""Constants for the Budget & Resource Management feature.

Centralizes all enum-like values used across models, schemas, CRUD and routes
-- so a typo in one place doesn't silently break the workflow, and renaming
a status is a one-line change.

Convention:
    * Status values are stored as small integers in the DB (cheaper to index,
      no string comparisons in WHERE clauses, type-safe).
    * Each constant class exposes:
        - `UPPER_SNAKE` integer code constants (e.g. `BudgetStatus.DRAFT`)
        - `LABELS` dict mapping code -> human-readable string
        - `.label(code)` -> string label for API responses
        - `.values()` -> frozenset of valid integer codes
    * Subset groupings (EDITABLE / SUBMITTABLE / LOCKED) live alongside the
      parent class so all status logic is in one file.
"""

from __future__ import annotations


# ---------------------------------------------------------------------------
# Budget header status values (stored as SmallInteger in `project_budgets.status`)
# ---------------------------------------------------------------------------
class BudgetStatus:
    """Canonical lifecycle states for a budget."""

    DRAFT = 1
    SUBMITTED = 2
    APPROVED = 3
    L1_APPROVED = 4
    REJECTED = 5
    CLOSED = 6

    LABELS: dict[int, str] = {
        DRAFT: "DRAFT",
        SUBMITTED: "SUBMITTED",
        APPROVED: "APPROVED",
        L1_APPROVED: "L1_APPROVED",
        REJECTED: "REJECTED",
        CLOSED: "CLOSED",
    }

    @classmethod
    def values(cls) -> frozenset[int]:
        """All valid status codes."""
        return frozenset(cls.LABELS.keys())

    @classmethod
    def labels(cls) -> frozenset[str]:
        """All valid status string labels (for filter param parsing)."""
        return frozenset(cls.LABELS.values())

    @classmethod
    def label(cls, code: int | None) -> str | None:
        """Return the human-readable label for a status code, or None."""
        if code is None:
            return None
        return cls.LABELS.get(int(code))

    @classmethod
    def from_label(cls, label: str | None) -> int | None:
        """Reverse lookup: 'DRAFT' -> 1. Returns None if label is unknown."""
        if label is None:
            return None
        label = str(label).strip().upper()
        for code, name in cls.LABELS.items():
            if name == label:
                return code
        return None


class BudgetStatusGroup:
    """Logical groupings of budget statuses for guard checks."""

    # Header / child rows are mutable only in these states.
    EDITABLE = frozenset({BudgetStatus.DRAFT, BudgetStatus.REJECTED})

    # Statuses that can transition INTO `SUBMITTED`.
    SUBMITTABLE = frozenset({BudgetStatus.DRAFT, BudgetStatus.REJECTED})

    # Terminal / non-mutable states (kept for completeness; not used yet).
    LOCKED = frozenset(
        {
            BudgetStatus.SUBMITTED,
            BudgetStatus.APPROVED,
            BudgetStatus.L1_APPROVED,
            BudgetStatus.CLOSED,
        }
    )


# ---------------------------------------------------------------------------
# Team-member role tiers (Step 2)
# ---------------------------------------------------------------------------
class RoleType:
    """Role tiers used in `budget_team_members.role_type`."""

    DELIVERY_HEAD = "DELIVERY_HEAD"
    CIRCLE_HEAD = "CIRCLE_HEAD"
    PROJECT_MANAGER = "PROJECT_MANAGER"
    TEAM_LEAD = "TEAM_LEAD"
    EMPLOYEE = "EMPLOYEE"

    # Short keys used in the team API request/response payloads.
    # The frontend uses these compact keys; the DB stores the full enum.
    KEY_TO_ROLE: dict[str, str] = {
        "head": DELIVERY_HEAD,
        "circle_head": CIRCLE_HEAD,
        "pm": PROJECT_MANAGER,
        "team_lead": TEAM_LEAD,
        "employee": EMPLOYEE,
    }
    ROLE_TO_KEY: dict[str, str] = {
        DELIVERY_HEAD: "head",
        CIRCLE_HEAD: "circle_head",
        PROJECT_MANAGER: "pm",
        TEAM_LEAD: "team_lead",
        EMPLOYEE: "employee",
    }

    @classmethod
    def values(cls) -> frozenset[str]:
        return frozenset(
            {
                cls.DELIVERY_HEAD,
                cls.CIRCLE_HEAD,
                cls.PROJECT_MANAGER,
                cls.TEAM_LEAD,
                cls.EMPLOYEE,
            }
        )


# ---------------------------------------------------------------------------
# Employee analytics -- performance bucket filter
# ---------------------------------------------------------------------------
class EmployeeAnalyticsStatus:
    """Performance buckets used by `GET /budget/emp/analytics?status=...`.

    Buckets are derived from the sites achievement percentage:
        * `ON_TRACK`        -- achievement >= `THRESHOLD_PERCENT`
        * `UNDER_ALLOCATED` -- achievement <  `THRESHOLD_PERCENT`
    """

    ON_TRACK = "on_track"
    UNDER_ALLOCATED = "under_allocated"

    # Single source of truth for the bucket boundary (percent).
    THRESHOLD_PERCENT: float = 80.0

    @classmethod
    def values(cls) -> frozenset[str]:
        return frozenset({cls.ON_TRACK, cls.UNDER_ALLOCATED})


class DailyAttendanceStatus:
    """Per-day attendance bucket used by `GET /budget/emp/analytics/daily`.

    Derived from the `attendance.checkin_time` / `checkout_time` pair:
        * `FULL_DAY` -- worked >= `FULL_DAY_HOURS`
        * `HALF_DAY` -- worked >= `HALF_DAY_HOURS` (but less than full)
        * `ABSENT`   -- no check-in for the day
    """

    FULL_DAY = "full_day"
    HALF_DAY = "half_day"
    ABSENT = "absent"

    # Thresholds in decimal hours. Tuned to match payroll's working-day
    # convention; tweak here and every classifier picks it up.
    FULL_DAY_HOURS: float = 8.0
    HALF_DAY_HOURS: float = 4.0


# ---------------------------------------------------------------------------
# Budget approval workflow
# ---------------------------------------------------------------------------
class BudgetApprovalLevel:
    """Approval tiers on a submitted budget.

    Two-step ladder: OPS reviews first (L1), then ADMIN gives the final
    sign-off. ADMIN may also approve directly, skipping OPS.

    Stored as a short string in `budget_approvals.level`. The values are
    the canonical source -- never write the raw string anywhere else,
    always reference `BudgetApprovalLevel.OPS` / `.ADMIN`.
    """

    OPS = "OPS"
    ADMIN = "ADMIN"

    @classmethod
    def values(cls) -> frozenset[str]:
        return frozenset({cls.OPS, cls.ADMIN})


class BudgetApprovalAction:
    """Actions an approver can take on a submitted budget.

    Stored as a small integer in `budget_approvals.action`. The numeric
    codes are the canonical source -- never write the raw int anywhere
    else, always reference `BudgetApprovalAction.APPROVE` / `.REJECT`.
    """

    APPROVE: int = 1
    REJECT: int = 2

    # Human-readable label for response payloads / logs / Swagger.
    LABEL: dict[int, str] = {
        APPROVE: "APPROVE",
        REJECT: "REJECT",
    }

    # User-facing past-tense verb for response messages -- kept here so
    # the wording is consistent and there's no inline string anywhere.
    PAST_TENSE: dict[int, str] = {
        APPROVE: "approved",
        REJECT: "rejected",
    }

    @classmethod
    def values(cls) -> frozenset[int]:
        return frozenset({cls.APPROVE, cls.REJECT})

    @classmethod
    def label(cls, action: int) -> str:
        return cls.LABEL.get(action, str(action))

    @classmethod
    def past_tense(cls, action: int) -> str:
        return cls.PAST_TENSE.get(action, cls.label(action).lower())


class BudgetApproverRole:
    """Maps a `current_user['role']` name to the approval level it grants.

    Matched case-insensitively against the role name stored on
    `current_user` (set by `app/utils/authentication.py`). Adding a new
    synonym is a one-line change here -- no other code needs to know.
    """

    # Role names that count as the OPS (L1) approver.
    OPS = frozenset({"ops", "operations"})
    # Role names that count as the final (admin) approver.
    ADMIN = frozenset({"admin", "super admin", "superadmin"})

    @classmethod
    def level_for(cls, role_name: str | None) -> str | None:
        """Return `BudgetApprovalLevel.OPS` / `.ADMIN` for the role, else None."""
        if not role_name:
            return None
        name = str(role_name).strip().lower()
        if name in cls.ADMIN:
            return BudgetApprovalLevel.ADMIN
        if name in cls.OPS:
            return BudgetApprovalLevel.OPS
        return None

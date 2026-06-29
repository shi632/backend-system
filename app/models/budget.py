"""Budget & Resource Management models.

All tables live in the projects database (ProjectsBase).

Cross-database references (employee_id, vendor_id) are stored as BigInteger
without ForeignKey, following the pattern documented in
docs/cross_db_manual_join_pattern.md.

Header (`project_budgets`) holds denormalized snapshot totals so the
budget-list screen renders without aggregating across child tables. Snapshots
must be recomputed inside the same transaction whenever any child table is
mutated -- children remain the source of truth.
"""

from sqlalchemy import (
    TIMESTAMP,
    BigInteger,
    Column,
    Date,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.schema import Index

from app.database.sqlalchemy_models import ProjectsBase

__all__ = [
    "ProjectBudget",
    "BudgetTeamMember",
    "BudgetTeamCustomization",
    "BudgetSiteTarget",
    "BudgetPO",
    "BudgetPOActivity",
    "BudgetVendor",
    "BudgetMaterial",
    "BudgetMiscCost",
    "BudgetApproval",
]


# ---------------------------------------------------------------------------
# 1. Header
# ---------------------------------------------------------------------------
class ProjectBudget(ProjectsBase):
    """Header / summary row for a single budget revision (Step 1 + Step 6 snapshot).

    A budget always belongs to an existing Project / Client / Circle (no draft
    projects). Snapshot columns (`projected_*`, `total_*`) are denormalized
    aggregates of the child tables, recomputed whenever children change.
    """

    __tablename__ = "project_budgets"
    __table_args__ = (
        UniqueConstraint(
            "budget_group_id", "version", name="uq_project_budgets_group_version"
        ),
        Index("ix_project_budgets_project_id", "project_id"),
        Index("ix_project_budgets_client_id", "client_id"),
        Index("ix_project_budgets_circle_id", "circle_id"),
        Index("ix_project_budgets_status", "status"),
        Index("ix_project_budgets_budget_group_id", "budget_group_id"),
        Index("ix_project_budgets_added_by", "added_by"),
        Index("ix_project_budgets_is_active", "is_active"),
        Index("ix_project_budgets_submitted_by", "submitted_by"),
        Index("ix_project_budgets_l1_approved_by", "l1_approved_by"),
        Index("ix_project_budgets_approved_by", "approved_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    budget_group_id = Column(
        BigInteger,
        nullable=False,
        comment="Groups all revisions of one logical budget; equals id for v1",
    )
    version = Column(SmallInteger, nullable=False, server_default="1")

    name = Column(String, nullable=False)

    # Project linkage -- always required (no draft projects).
    project_id = Column(
        BigInteger,
        ForeignKey("projects.id"),
        nullable=False,
    )
    client_id = Column(BigInteger, ForeignKey("clients.id"), nullable=False)
    circle_id = Column(BigInteger, ForeignKey("circles.id"), nullable=False)

    duration_months = Column(Numeric(5, 2), nullable=False)
    start_date = Column(Date, nullable=True)
    currency = Column(String(3), nullable=False, server_default="INR")

    status = Column(
        SmallInteger,
        nullable=False,
        server_default="1",
        comment="BudgetStatus int code (1=DRAFT 2=SUBMITTED 3=APPROVED 4=ACTIVE 5=REJECTED 6=CLOSED)",
    )

    # ---- Snapshot aggregates (recomputed on every child mutation) ----
    projected_revenue = Column(Numeric(18, 2), nullable=False, server_default="0")
    projected_manpower_cost = Column(
        Numeric(18, 2), nullable=False, server_default="0"
    )
    projected_vendor_cost = Column(Numeric(18, 2), nullable=False, server_default="0")
    projected_material_cost = Column(
        Numeric(18, 2), nullable=False, server_default="0"
    )
    projected_misc_cost = Column(Numeric(18, 2), nullable=False, server_default="0")
    projected_total_cost = Column(Numeric(18, 2), nullable=False, server_default="0")
    projected_margin = Column(
        Numeric(18, 2),
        nullable=False,
        server_default="0",
        comment="revenue - total_cost (negative = projected loss)",
    )
    # `Numeric(10, 2)` (range +/- 99,999,999.99). Original `Numeric(7, 2)`
    # could overflow when total_cost greatly exceeded revenue, producing a
    # large negative margin %. `recompute_budget_snapshot` also clamps the
    # computed value as a defence-in-depth.
    margin_percentage = Column(Numeric(10, 2), nullable=False, server_default="0")

    total_headcount = Column(Integer, nullable=False, server_default="0")
    total_sites_per_month = Column(Integer, nullable=False, server_default="0")
    total_project_sites = Column(Integer, nullable=False, server_default="0")

    notes = Column(Text, nullable=True)

    # --- Submission / approval audit (denormalized for fast list reads) ---
    # The `budget_approvals` table is the source of truth for the full
    # history; these columns mirror the *current* state so a single SELECT
    # on `project_budgets` shows when and by whom the budget was
    # submitted / L1-approved / admin-approved without joining.
    submitted_at = Column(TIMESTAMP(timezone=True), nullable=True)
    submitted_by = Column(
        BigInteger,
        nullable=True,
        comment="References employees.employee_id; whoever called /submit",
    )
    l1_approved_at = Column(TIMESTAMP(timezone=True), nullable=True)
    l1_approved_by = Column(
        BigInteger,
        nullable=True,
        comment="Employee id of the ops user who L1-approved",
    )
    # `approved_at` / `approved_by` are the ADMIN (final) approval. Kept
    # under the original names for backward compatibility with existing
    # code paths that already read them.
    approved_at = Column(TIMESTAMP(timezone=True), nullable=True)
    approved_by = Column(
        BigInteger,
        nullable=True,
        comment="Employee id of the admin who gave final approval",
    )

    is_active = Column(SmallInteger, nullable=False, server_default="1")
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


# ---------------------------------------------------------------------------
# 2. Team (Step 2)
#
# Single flat table: one row per (budget_id, role_type, employee_id).
# Headcount and per-tier monthly cost are derived (COUNT / SUM) at read time
# rather than stored, so adding/removing employees doesn't require keeping
# a second snapshot in sync.
# ---------------------------------------------------------------------------
class BudgetTeamMember(ProjectsBase):
    """One row per (budget, role_type, employee).

    A budget's "team" is the set of these rows. Per-tier headcount =
    COUNT(*) GROUP BY role_type; per-tier manpower cost =
    SUM(monthly_cost_per_head * effective_utilisation) * duration_months.
    """

    __tablename__ = "budget_team_members"
    __table_args__ = (
        UniqueConstraint(
            "budget_id",
            "role_type",
            "employee_id",
            name="uq_budget_team_members_budget_role_employee",
        ),
        Index("ix_budget_team_members_budget_id", "budget_id"),
        Index("ix_budget_team_members_role_type", "role_type"),
        Index("ix_budget_team_members_employee_id", "employee_id"),
        Index(
            "ix_budget_team_members_budget_role",
            "budget_id",
            "role_type",
        ),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    budget_id = Column(
        BigInteger,
        ForeignKey("project_budgets.id", ondelete="CASCADE"),
        nullable=False,
    )
    role_type = Column(
        String,
        nullable=False,
        comment="DELIVERY_HEAD / CIRCLE_HEAD / PROJECT_MANAGER / TEAM_LEAD / EMPLOYEE",
    )
    employee_id = Column(
        BigInteger,
        nullable=True,
        comment=(
            "References employees.employee_id in employees DB (cross-DB). "
            "NULL for dummy/placeholder rows where the budget is being "
            "planned before the actual hire -- in that case `name` carries "
            "the placeholder label."
        ),
    )
    name = Column(
        String,
        nullable=True,
        comment=(
            "Free-text label used when `employee_id` is NULL "
            "(dummy / placeholder member). Ignored for real employees -- "
            "their name is resolved from the employees DB."
        ),
    )
    # ---- Encrypted monthly CTC ----
    # Salary is sensitive, so we apply the same envelope-encryption pattern
    # used by `employee_salaries`: per-row DEK wrapped by the KEK in KMS
    # (`dek_wrapped` + `kek_key_id`) and the value itself in
    # `monthly_cost_per_head_enc`. All three are NULL for legacy rows; the
    # snapshot recompute treats NULL as 0 contribution.
    monthly_cost_per_head_enc = Column(
        LargeBinary,
        nullable=True,
        comment="Encrypted monthly CTC for this team-member assignment",
    )
    kek_key_id = Column(
        String(500),
        nullable=True,
        comment="KEK identifier (KMS ARN / local key id) used to wrap dek_wrapped",
    )
    dek_wrapped = Column(
        LargeBinary,
        nullable=True,
        comment="DEK encrypted by KEK; unwrap via KMS to decrypt monthly_cost_per_head_enc",
    )
    utilisation_percentage = Column(
        Numeric(5, 2),
        nullable=True,
        comment="Per-employee utilisation 0-100 (NULL = treated as 100% in cost calc)",
    )
    notes = Column(String, nullable=True)

    is_active = Column(SmallInteger, nullable=False, server_default="1")
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


# ---------------------------------------------------------------------------
# 2b. Team -- per-month exclusions
#
# A team member is assumed PRESENT in every month of the budget by default.
# An exclusion row carves out specific months when they are NOT counted in
# the manpower cost (e.g. employee removed in month 2). Modelling exclusions
# (instead of inclusions) keeps the happy path -- "same headcount across all
# months" -- a zero-row, zero-write operation.
# ---------------------------------------------------------------------------
class BudgetTeamCustomization(ProjectsBase):
    """Per-month override of a role tier's required headcount.

    Stored as ``(budget_id, month_index, role_type, required_count)``. The
    default (no row) is "use the tier's planned headcount as-is". A row
    overrides that month's headcount for the role, so the manpower cost
    delta = ``(required_count - tier_headcount) * avg_per_role_monthly_cost``
    (positive when more heads are needed, negative when fewer).
    """

    __tablename__ = "budget_team_customizations"
    __table_args__ = (
        UniqueConstraint(
            "budget_id",
            "month_index",
            "role_type",
            name="uq_budget_team_customizations_budget_month_role",
        ),
        Index("ix_budget_team_customizations_budget_id", "budget_id"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    # Denormalized budget_id for cheap snapshot recompute (avoid join).
    budget_id = Column(
        BigInteger,
        ForeignKey("project_budgets.id", ondelete="CASCADE"),
        nullable=False,
    )
    role_type = Column(
        String,
        nullable=False,
        comment="One of RoleType values (e.g. DELIVERY_HEAD, CIRCLE_HEAD).",
    )
    required_count = Column(
        Integer,
        nullable=False,
        server_default="0",
        comment=(
            "Required headcount for this role in this month. Can exceed "
            "the planned tier headcount (extra heads added to cost) or be "
            "less (heads removed from cost). 0 means the role is dropped "
            "for the month."
        ),
    )
    month_index = Column(
        SmallInteger,
        nullable=False,
        comment="1-based month within the budget duration",
    )
    notes = Column(String, nullable=True)

    is_active = Column(SmallInteger, nullable=False, server_default="1")
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


# ---------------------------------------------------------------------------
# 3. Sites/Revenue Step 3.1 -- per-employee site target per month
# ---------------------------------------------------------------------------
class BudgetSiteTarget(ProjectsBase):
    """Sites-per-month target for an individual team member of a budget.

    One row per (budget, team_member). The team member MUST be an active row
    in `BudgetTeamMember`. Dummy / placeholder team rows (where
    `BudgetTeamMember.employee_id` is NULL) are supported the same as real
    employees -- `employee_id` here mirrors the source and is NULL for dummy
    members. `total_sites_per_month` on the header is SUM(sites_per_month)
    across these rows.
    """

    __tablename__ = "budget_site_targets"
    __table_args__ = (
        UniqueConstraint(
            "budget_id",
            "budget_team_member_id",
            name="uq_budget_site_targets_budget_team_member",
        ),
        Index("ix_budget_site_targets_budget_id", "budget_id"),
        Index("ix_budget_site_targets_employee_id", "employee_id"),
        Index(
            "ix_budget_site_targets_team_member_id",
            "budget_team_member_id",
        ),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    budget_id = Column(
        BigInteger,
        ForeignKey("project_budgets.id", ondelete="CASCADE"),
        nullable=False,
    )
    budget_team_member_id = Column(
        BigInteger,
        ForeignKey("budget_team_members.id", ondelete="CASCADE"),
        nullable=False,
        comment=(
            "References budget_team_members.id. Stable identifier that works "
            "for both real employees and dummy / placeholder team rows."
        ),
    )
    employee_id = Column(
        BigInteger,
        nullable=True,
        comment=(
            "References employees.employee_id in employees DB (cross-DB). "
            "NULL when the linked team member is a dummy / placeholder row."
        ),
    )
    sites_per_month = Column(Integer, nullable=False, server_default="0")

    is_active = Column(SmallInteger, nullable=False, server_default="1")
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


# ---------------------------------------------------------------------------
# 4. PO scope (Step 3.2 header)
# ---------------------------------------------------------------------------
class BudgetPO(ProjectsBase):
    """A purchase order selected for the budget; parent of activity rows."""

    __tablename__ = "budget_pos"
    __table_args__ = (
        UniqueConstraint(
            "budget_id", "purchase_order_id", name="uq_budget_pos_budget_po"
        ),
        Index("ix_budget_pos_budget_id", "budget_id"),
        Index("ix_budget_pos_purchase_order_id", "purchase_order_id"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    budget_id = Column(
        BigInteger,
        ForeignKey("project_budgets.id", ondelete="CASCADE"),
        nullable=False,
    )
    purchase_order_id = Column(
        BigInteger, ForeignKey("purchase_orders.id"), nullable=False
    )
    per_site_subtotal = Column(
        Numeric(18, 2),
        nullable=False,
        server_default="0",
        comment="Sum of activity per_site_total values (stored)",
    )
    total_revenue = Column(
        Numeric(18, 2),
        nullable=False,
        server_default="0",
        comment="per_site_subtotal * budget.total_project_sites (stored)",
    )

    is_active = Column(SmallInteger, nullable=False, server_default="1")
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


# ---------------------------------------------------------------------------
# 5. PO activity rows (Step 3.2 lines)
# ---------------------------------------------------------------------------
class BudgetPOActivity(ProjectsBase):
    """Activity line under a budget PO; rate is snapshotted from PO at save time.

    `po_activity_id` references `po_type_activities.id` -- the row that
    encodes the chosen (PO, type-bucket, activity) triplet and its rate.
    Using the `po_type_activities` PK as the natural key lets the same
    activity appear more than once under one PO (when it legitimately
    belongs to multiple type buckets) without any ambiguity at rate-resolve
    time. Resolve the underlying `activity_id` / activity name via the
    `po_type_activities` row at read time.
    """

    __tablename__ = "budget_po_activities"
    __table_args__ = (
        UniqueConstraint(
            "budget_po_id",
            "po_activity_id",
            name="uq_budget_po_activities_po_activity",
        ),
        Index("ix_budget_po_activities_budget_po_id", "budget_po_id"),
        Index("ix_budget_po_activities_po_activity_id", "po_activity_id"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    budget_po_id = Column(
        BigInteger,
        ForeignKey("budget_pos.id", ondelete="CASCADE"),
        nullable=False,
    )
    po_activity_id = Column(
        BigInteger,
        ForeignKey("po_type_activities.id"),
        nullable=False,
        comment="FK to po_type_activities.id -- the chosen (PO, type, activity) row",
    )
    quantity = Column(Integer, nullable=False, server_default="0")
    rate_per_activity = Column(
        Numeric(18, 2),
        nullable=False,
        server_default="0",
        comment="Snapshot of PO rate at the time of budget save",
    )
    per_site_total = Column(
        Numeric(18, 2),
        nullable=False,
        server_default="0",
        comment="quantity * rate_per_activity (stored)",
    )

    is_active = Column(SmallInteger, nullable=False, server_default="1")
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


# ---------------------------------------------------------------------------
# 6. Vendor (Step 4.1)
# ---------------------------------------------------------------------------
class BudgetVendor(ProjectsBase):
    """Vendor scope row.

    The vendor can be either:
      * an existing master row (`vendor_id` is set; `vendor_name` is NULL,
        the display name is resolved from the master at read time), or
      * a free-text new vendor (`vendor_id` IS NULL; `vendor_name` carries
        the name typed by the user). A real Vendor master row is NOT created
        here -- vendors are Zoho-synced and that flow lives elsewhere.
    """

    __tablename__ = "budget_vendors"
    __table_args__ = (
        Index("ix_budget_vendors_budget_id", "budget_id"),
        Index("ix_budget_vendors_vendor_id", "vendor_id"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    budget_id = Column(
        BigInteger,
        ForeignKey("project_budgets.id", ondelete="CASCADE"),
        nullable=False,
    )
    vendor_type = Column(String, nullable=False)
    vendor_id = Column(
        BigInteger,
        nullable=True,
        comment=(
            "References vendors.id in employees DB when the user picked an "
            "existing master vendor; NULL for free-text new vendors."
        ),
    )
    vendor_name = Column(
        String,
        nullable=True,
        comment="Free-text vendor name; required when vendor_id is NULL.",
    )
    rate = Column(Numeric(18, 2), nullable=False, server_default="0")
    number_of_sites = Column(Integer, nullable=False, server_default="0")
    total_cost = Column(
        Numeric(18, 2),
        nullable=False,
        server_default="0",
        comment="rate * number_of_sites (stored)",
    )
    notes = Column(String, nullable=True)

    is_active = Column(SmallInteger, nullable=False, server_default="1")
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


# ---------------------------------------------------------------------------
# 7. Material (Step 4.2)
# ---------------------------------------------------------------------------
class BudgetMaterial(ProjectsBase):
    """Material/procurement line item.

    A material row can either reference an existing inventory master item
    (`material_id` set, FK -> `inventory_items.id`) or be a free-text new
    line (`material_id` NULL with `item_name` + `unit` carrying the typed
    values). `item_name`, `unit` and `unit_cost` are snapshotted on save
    so downstream cost figures stay stable even if the inventory master
    changes later -- the inventory link is only used for display /
    re-resolution at read time.
    """

    __tablename__ = "budget_materials"
    __table_args__ = (
        Index("ix_budget_materials_budget_id", "budget_id"),
        Index("ix_budget_materials_vendor_id", "vendor_id"),
        Index(
            "ix_budget_materials_material_id",
            "material_id",
        ),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    budget_id = Column(
        BigInteger,
        ForeignKey("project_budgets.id", ondelete="CASCADE"),
        nullable=False,
    )
    material_id = Column(
        BigInteger,
        ForeignKey("inventory_items.id"),
        nullable=True,
        comment=(
            "Optional FK to inventory_items.id (the inventory master). "
            "NULL when this row is a free-text new material that doesn't "
            "yet exist in the inventory master."
        ),
    )
    item_name = Column(String, nullable=False)
    unit = Column(String, nullable=False, comment="nos / kg / m / box / etc.")
    quantity = Column(Numeric(18, 3), nullable=False, server_default="0")
    unit_cost = Column(Numeric(18, 2), nullable=False, server_default="0")
    total_cost = Column(
        Numeric(18, 2),
        nullable=False,
        server_default="0",
        comment="quantity * unit_cost (stored)",
    )
    vendor_id = Column(
        BigInteger,
        nullable=True,
        comment="Optional preferred vendor; references vendors.id in employees DB",
    )
    notes = Column(String, nullable=True)

    is_active = Column(SmallInteger, nullable=False, server_default="1")
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


# ---------------------------------------------------------------------------
# 8. Misc cost (Step 5)
# ---------------------------------------------------------------------------
class BudgetMiscCost(ProjectsBase):
    """Free-form miscellaneous cost line."""

    __tablename__ = "budget_misc_costs"
    __table_args__ = (Index("ix_budget_misc_costs_budget_id", "budget_id"),)

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    budget_id = Column(
        BigInteger,
        ForeignKey("project_budgets.id", ondelete="CASCADE"),
        nullable=False,
    )
    description = Column(String, nullable=False)
    remarks = Column(String, nullable=True)
    amount = Column(Numeric(18, 2), nullable=False, server_default="0")

    is_active = Column(SmallInteger, nullable=False, server_default="1")
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


# ---------------------------------------------------------------------------
# 9. Approval workflow audit
# ---------------------------------------------------------------------------
class BudgetApproval(ProjectsBase):
    """Full audit trail of every approve / reject event on a budget.

    The current-state mirror columns on `project_budgets`
    (`l1_approved_*`, `approved_*`) are derived from -- and kept in sync
    with -- the latest matching row here. This table is append-only:
    every action by an approver inserts a new row, so the timeline never
    loses history even when the same user approves -> rejects -> approves
    again.
    """

    __tablename__ = "budget_approvals"
    __table_args__ = (
        Index("ix_budget_approvals_budget_id", "budget_id"),
        Index("ix_budget_approvals_approver_id", "approver_id"),
        Index("ix_budget_approvals_action", "action"),
        Index("ix_budget_approvals_level", "level"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    budget_id = Column(
        BigInteger, ForeignKey("project_budgets.id"), nullable=False
    )
    # Which tier the actor was acting as when they took the action.
    # Values come from `BudgetApprovalLevel` (L1 / ADMIN).
    level = Column(
        String(16),
        nullable=False,
        comment="L1 (ops) or ADMIN -- tier of the approver",
    )
    # APPROVE / REJECT -- see `BudgetApprovalAction` (1=APPROVE, 2=REJECT).
    action = Column(
        SmallInteger,
        nullable=False,
        comment="BudgetApprovalAction code: 1=APPROVE, 2=REJECT",
    )
    approver_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    # Snapshot of the role name at action time -- handy when role names
    # are renamed later; the audit trail still shows what they were.
    approver_role = Column(String, nullable=True)
    comments = Column(Text, nullable=True)
    acted_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
    )

    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )

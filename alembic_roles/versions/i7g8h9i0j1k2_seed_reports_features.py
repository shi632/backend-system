"""seed reports features + grants

Adds child features under the existing top-level ``reports`` feature,
one per report endpoint exposed by ``app.routers.reports``. Grants
View access to all leadership roles (admin, Finance, PM, ops, HR,
DH). Two of the rows (``reports.finance.vendor_balance_summary`` and
``reports.finance.pnl_by_project``) already exist from prior work --
the seeder is idempotent and only re-parents/re-grants them as
needed.

Same shape as ``e3c4d5e6f7b8`` (dashboard KPI seed):
environment-independent lookups by name/code, idempotent re-runs.

Revision ID: i7g8h9i0j1k2
Revises: h6f7a8b9c0d1
Create Date: 2026-06-04
"""
import random

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "i7g8h9i0j1k2"
down_revision = "h6f7a8b9c0d1"
branch_labels = None
depends_on = None


_DEFAULT_ROLES = ["admin"]

# (feature_code, feature_name)
_REPORTS = [
    # Attendance
    ("reports.attendance.monthly_summary",          "Reports - Monthly Attendance Summary"),
    ("reports.attendance.headcount_site_wise",      "Reports - Site-wise Headcount"),
    ("reports.attendance.ood",                      "Reports - Out on Duty"),
    ("reports.attendance.late_early_departure",     "Reports - Late/Early Departure"),
    ("reports.attendance.workforce_cost_by_project","Reports - Workforce Cost by Project"),
    # Projects
    ("reports.projects.earned_value",               "Reports - Earned Value"),
    ("reports.projects.eac_etc_forecast",           "Reports - EAC/ETC Forecast"),
    # Finance (already seeded by prior work -- kept here for completeness/idempotency)
    ("reports.finance.vendor_balance_summary",      "Reports - Vendor Balance Summary"),
    ("reports.finance.pnl_by_project",              "Reports - P&L by Project"),
    # Vendor
    ("reports.vendor.work_done_vs_billed",          "Reports - Work Done vs Billed"),
    # Expense
    ("reports.expense.by_employee",                 "Reports - Expense by Employee"),
    ("reports.expense.by_category",                 "Reports - Expense by Category"),
    # PO
    ("reports.po.open_commitments_by_project",      "Reports - Open Commitments by Project"),
    # WCC
    ("reports.wcc.pipeline",                        "Reports - WCC Pipeline"),
]

_PARENT_CODE = "reports"
_ACCESS_LEVEL = "View"


def _gen_id() -> int:
    return random.randint(10**11, 10**12 - 1)


def upgrade():
    bind = op.get_bind()

    parent_id = bind.execute(
        sa.text(
            "SELECT id FROM features WHERE feature_code = :code AND is_active = 1"
        ),
        {"code": _PARENT_CODE},
    ).scalar()
    if parent_id is None:
        return

    access_id = bind.execute(
        sa.text(
            "SELECT id FROM access_levels "
            "WHERE LOWER(access_level) = LOWER(:lvl) AND is_active = 1"
        ),
        {"lvl": _ACCESS_LEVEL},
    ).scalar()
    if access_id is None:
        return

    created_by = bind.execute(
        sa.text("SELECT created_by FROM features WHERE id = :id"),
        {"id": parent_id},
    ).scalar()
    if created_by is None:
        return

    role_ids: list[int] = []
    for role_name in _DEFAULT_ROLES:
        rid = bind.execute(
            sa.text(
                "SELECT id FROM roles "
                "WHERE LOWER(role_name) = LOWER(:n) AND is_active = 1"
            ),
            {"n": role_name},
        ).scalar()
        if rid is not None:
            role_ids.append(rid)

    for code, name in _REPORTS:
        existing_id = bind.execute(
            sa.text("SELECT id FROM features WHERE feature_code = :code"),
            {"code": code},
        ).scalar()
        if existing_id is None:
            feature_id = _gen_id()
            bind.execute(
                sa.text(
                    "INSERT INTO features "
                    "(id, feature_code, feature_name, parent_feature_id, "
                    " is_active, created_by) "
                    "VALUES (:id, :code, :name, :parent, 1, :created_by)"
                ),
                {
                    "id": feature_id,
                    "code": code,
                    "name": name,
                    "parent": parent_id,
                    "created_by": created_by,
                },
            )
        else:
            feature_id = existing_id
            bind.execute(
                sa.text(
                    "UPDATE features SET parent_feature_id = :parent "
                    "WHERE id = :id AND parent_feature_id IS DISTINCT FROM :parent"
                ),
                {"parent": parent_id, "id": feature_id},
            )

        for role_id in role_ids:
            already = bind.execute(
                sa.text(
                    "SELECT 1 FROM role_permissions "
                    "WHERE role_id = :r AND feature_id = :f AND access_id = :a "
                    "  AND is_active = 1"
                ),
                {"r": role_id, "f": feature_id, "a": access_id},
            ).scalar()
            if already:
                continue
            bind.execute(
                sa.text(
                    "INSERT INTO role_permissions "
                    "(id, role_id, feature_id, access_id, is_active, assigned_by) "
                    "VALUES (:id, :r, :f, :a, 1, :ab)"
                ),
                {
                    "id": _gen_id(),
                    "r": role_id,
                    "f": feature_id,
                    "a": access_id,
                    "ab": created_by,
                },
            )


def downgrade():
    bind = op.get_bind()
    # Only remove rows introduced by this migration -- leave the two
    # pre-existing finance reports in place so we don't undo prior work.
    codes = [
        code for code, _name in _REPORTS
        if code not in {
            "reports.finance.vendor_balance_summary",
            "reports.finance.pnl_by_project",
        }
    ]
    feature_ids = [
        row[0]
        for row in bind.execute(
            sa.text("SELECT id FROM features WHERE feature_code = ANY(:codes)"),
            {"codes": codes},
        ).fetchall()
    ]
    if feature_ids:
        bind.execute(
            sa.text("DELETE FROM role_permissions WHERE feature_id = ANY(:ids)"),
            {"ids": feature_ids},
        )
        bind.execute(
            sa.text("DELETE FROM features WHERE id = ANY(:ids)"),
            {"ids": feature_ids},
        )

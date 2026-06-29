"""
Weekly attendance summary email script.

Sends a weekly attendance summary email **with an .xlsx attachment** to:
  1. Every employee's reporting manager (PM) — Excel contains only their direct reports.
  2. Every admin user — Excel contains the entire organisation.

Designed to be triggered by an external scheduler (system cron, k8s CronJob,
GitHub Actions, Render Cron, etc) — same pattern as mark_absent_na.py.

Usage
-----
    # default = previous Mon..Sun in IST
    python -m app.scripts.send_weekly_attendance_summary

    # explicit range
    python -m app.scripts.send_weekly_attendance_summary --start 2026-05-18 --end 2026-05-24

    # safe rehearsal (no emails actually sent)
    python -m app.scripts.send_weekly_attendance_summary --dry-run

    # write the generated workbooks to disk for inspection (works with --dry-run too)
    python -m app.scripts.send_weekly_attendance_summary --dry-run --save-dir /tmp/wfms_xlsx
"""

import os
import sys

# fmt: off
# isort: skip_file
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))
# fmt: on

import argparse
import json
import logging
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

import app.config  # noqa: F401  -- loads env

from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_projects_db,
    get_roles_db,
)
from app.models.model import (
    Attendance,
    Circle,
    Employee,
    EmployeeJobDetail,
    EmployeeRole,
    Role,
)
from app.utils.attendance_excel import attendance_to_row, build_attendance_excel
from app.utils.email_service import send_email
from app.utils.email_templates import (
    attendance_summary_admin_template,
    attendance_summary_pm_template,
)

logger = logging.getLogger(__name__)

# IST = UTC+5:30 (no DST). Fixed offset keeps containers free of tzdata deps.
IST = timezone(timedelta(hours=5, minutes=30))


# ---------------------------------------------------------------------------
# Week range helpers
# ---------------------------------------------------------------------------

def default_week_range() -> Tuple[datetime, datetime]:
    """Return (Mon 00:00, Sun 23:59:59) IST of the most recently *completed* week."""
    today_ist = datetime.now(IST).date()
    days_since_monday = today_ist.weekday() + 7  # last Monday, not this Monday
    last_monday = today_ist - timedelta(days=days_since_monday)
    last_sunday = last_monday + timedelta(days=6)
    week_start = datetime.combine(last_monday, time.min, tzinfo=IST)
    week_end = datetime.combine(last_sunday, time.max, tzinfo=IST)
    return week_start, week_end


def _coerce_range(week_start, week_end) -> Tuple[datetime, datetime]:
    if week_start is None or week_end is None:
        return default_week_range()
    if isinstance(week_start, date) and not isinstance(week_start, datetime):
        week_start = datetime.combine(week_start, time.min, tzinfo=IST)
    if isinstance(week_end, date) and not isinstance(week_end, datetime):
        week_end = datetime.combine(week_end, time.max, tzinfo=IST)
    if week_start.tzinfo is None:
        week_start = week_start.replace(tzinfo=IST)
    if week_end.tzinfo is None:
        week_end = week_end.replace(tzinfo=IST)
    return week_start, week_end


# ---------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------

def _get_admin_employee_ids(roles_db: Session) -> List[int]:
    admin_role = (
        roles_db.query(Role)
        .filter(func.lower(Role.role_name) == "admin", Role.is_active == 1)
        .first()
    )
    if not admin_role:
        return []
    return [
        r.employee_id
        for r in roles_db.query(EmployeeRole)
        .filter(EmployeeRole.role_id == admin_role.id, EmployeeRole.is_active == 1)
        .all()
    ]


def _employee_display_name(emp: Employee) -> str:
    return (
        " ".join(x for x in [emp.first_name, emp.middle_name, emp.last_name] if x)
        or emp.short_name
        or emp.email
        or str(emp.employee_id)
    )


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def send_weekly_attendance_summary(
    week_start: Optional[datetime] = None,
    week_end: Optional[datetime] = None,
    *,
    dry_run: bool = False,
    save_dir: Optional[str] = None,
) -> Dict:
    """
    Build a per-PM Excel and a single org-wide admin Excel, then email them.

    save_dir: if given, every generated .xlsx is also written to that folder
              (useful for local testing — works with --dry-run too).
    """
    week_start, week_end = _coerce_range(week_start, week_end)
    period_label = f"{week_start.strftime('%d %b %Y')} – {week_end.strftime('%d %b %Y')}"
    file_period = f"{week_start.strftime('%Y%m%d')}_{week_end.strftime('%Y%m%d')}"

    stats = {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "employees_covered": 0,
        "attendance_records": 0,
        "pms_emailed": 0,
        "admins_emailed": 0,
        "skipped_no_email": 0,
        "errors": [],
        "dry_run": dry_run,
    }

    employees_db = next(get_employees_db())
    attendance_db = next(get_attendance_db())
    roles_db = next(get_roles_db())
    projects_db = next(get_projects_db())

    if save_dir:
        os.makedirs(save_dir, exist_ok=True)

    try:
        # ------------------------------------------------------------------
        # 1. Load active employees + their active job-details (reporting_manager, circle_id).
        # ------------------------------------------------------------------
        rows = (
            employees_db.query(Employee, EmployeeJobDetail)
            .join(
                EmployeeJobDetail,
                EmployeeJobDetail.employee_id == Employee.employee_id,
            )
            .filter(Employee.is_active == 1)
            .filter(EmployeeJobDetail.is_active == 1)
            .all()
        )

        employees: Dict[int, Employee] = {}
        reporting_to: Dict[int, Optional[int]] = {}
        circle_id_by_emp: Dict[int, Optional[int]] = {}
        for emp, jd in rows:
            employees[emp.employee_id] = emp
            reporting_to[emp.employee_id] = jd.reporting_manager
            circle_id_by_emp[emp.employee_id] = jd.circle_id

        if not employees:
            logger.info("weekly_attendance_summary: no active employees found")
            return stats
        stats["employees_covered"] = len(employees)

        # ------------------------------------------------------------------
        # 2. Look up circle names (projects DB) and reporting-manager display names.
        # ------------------------------------------------------------------
        circle_ids = {c for c in circle_id_by_emp.values() if c}
        circle_name_by_id: Dict[int, str] = {}
        if circle_ids:
            for c in projects_db.query(Circle).filter(Circle.id.in_(circle_ids)).all():
                circle_name_by_id[c.id] = c.name

        rm_ids = {pm for pm in reporting_to.values() if pm}
        rm_name_by_id: Dict[int, str] = {}
        if rm_ids:
            for emp in (
                employees_db.query(Employee).filter(Employee.employee_id.in_(rm_ids)).all()
            ):
                rm_name_by_id[emp.employee_id] = _employee_display_name(emp)

        # ------------------------------------------------------------------
        # 3. Load ALL attendance rows for the period in one query.
        # ------------------------------------------------------------------
        att_rows = (
            attendance_db.query(Attendance)
            .filter(Attendance.employee_id.in_(employees.keys()))
            .filter(
                (Attendance.checkin_time.between(week_start, week_end))
                | (Attendance.checkout_time.between(week_start, week_end))
            )
            .order_by(Attendance.employee_id, Attendance.checkin_time)
            .all()
        )
        stats["attendance_records"] = len(att_rows)

        # ------------------------------------------------------------------
        # 4. Convert each ORM row into a flat dict for the Excel builder, and
        #    bucket them by employee for fast per-PM slicing.
        # ------------------------------------------------------------------
        excel_rows_all: List[Dict] = []
        excel_rows_by_emp: Dict[int, List[Dict]] = defaultdict(list)
        for att in att_rows:
            emp = employees.get(att.employee_id)
            if not emp:
                continue
            circle_name = circle_name_by_id.get(circle_id_by_emp.get(att.employee_id))
            rm_name = rm_name_by_id.get(reporting_to.get(att.employee_id))
            flat = attendance_to_row(
                att,
                employee=emp,
                reporting_manager_name=rm_name,
                circle=circle_name,
            )
            excel_rows_all.append(flat)
            excel_rows_by_emp[att.employee_id].append(flat)

        # ------------------------------------------------------------------
        # 5. Group employees by reporting manager.
        # ------------------------------------------------------------------
        team_by_pm: Dict[int, List[int]] = defaultdict(list)
        for emp_id, pm_id in reporting_to.items():
            if pm_id is None:
                continue
            team_by_pm[pm_id].append(emp_id)

        # ------------------------------------------------------------------
        # 6. Send to each PM with an attached Excel.
        # ------------------------------------------------------------------
        for pm_id, team_emp_ids in team_by_pm.items():
            pm = employees.get(pm_id) or employees_db.query(Employee).filter(
                Employee.employee_id == pm_id, Employee.is_active == 1
            ).first()
            if not pm or not pm.email:
                stats["skipped_no_email"] += 1
                continue

            team_rows: List[Dict] = []
            for eid in team_emp_ids:
                team_rows.extend(excel_rows_by_emp.get(eid, []))
            team_rows.sort(
                key=lambda r: (r.get("employee_name", "").lower(), r.get("date", ""))
            )

            xlsx_bytes = build_attendance_excel(
                team_rows,
                title="Team Attendance",
                period_label=period_label,
            )
            attachment_name = f"team_attendance_{file_period}.xlsx"

            if save_dir:
                path = os.path.join(save_dir, f"pm_{pm_id}_{attachment_name}")
                with open(path, "wb") as f:
                    f.write(xlsx_bytes)
                logger.info("Wrote %s (%d rows)", path, len(team_rows))

            subject, html = attendance_summary_pm_template(
                pm_name=pm.first_name or pm.short_name or "Manager",
                week_start=week_start,
                week_end=week_end,
                team_size=len(team_emp_ids),
                record_count=len(team_rows),
                attachment_name=attachment_name,
            )

            if dry_run:
                logger.info(
                    "[dry-run] PM %s (%s) <- team=%d rows=%d",
                    pm_id, pm.email, len(team_emp_ids), len(team_rows),
                )
                stats["pms_emailed"] += 1
                continue

            try:
                ok = send_email(
                    to_email=pm.email,
                    to_name=pm.first_name or pm.short_name or "Manager",
                    subject=subject,
                    html_content=html,
                    attachments=[{"name": attachment_name, "content": xlsx_bytes}],
                )
                if ok:
                    stats["pms_emailed"] += 1
                else:
                    stats["errors"].append(
                        f"PM {pm_id} ({pm.email}): send_email returned False"
                    )
            except Exception as e:
                stats["errors"].append(f"PM {pm_id} ({pm.email}): {e}")
                logger.exception("Failed to email PM %s", pm_id)

        # ------------------------------------------------------------------
        # 7. Admin org-wide email.
        # ------------------------------------------------------------------
        admin_ids = _get_admin_employee_ids(roles_db)
        if admin_ids:
            org_rows = sorted(
                excel_rows_all,
                key=lambda r: (r.get("employee_name", "").lower(), r.get("date", "")),
            )
            org_xlsx = build_attendance_excel(
                org_rows,
                title="Org Attendance",
                period_label=period_label,
            )
            org_attachment_name = f"org_attendance_{file_period}.xlsx"

            if save_dir:
                path = os.path.join(save_dir, org_attachment_name)
                with open(path, "wb") as f:
                    f.write(org_xlsx)
                logger.info("Wrote %s (%d rows)", path, len(org_rows))

            for admin_id in admin_ids:
                admin = employees.get(admin_id) or employees_db.query(Employee).filter(
                    Employee.employee_id == admin_id, Employee.is_active == 1
                ).first()
                if not admin or not admin.email:
                    stats["skipped_no_email"] += 1
                    continue

                subject, html = attendance_summary_admin_template(
                    admin_name=admin.first_name or admin.short_name or "Admin",
                    week_start=week_start,
                    week_end=week_end,
                    total_employees=stats["employees_covered"],
                    record_count=len(org_rows),
                    attachment_name=org_attachment_name,
                )

                if dry_run:
                    logger.info(
                        "[dry-run] Admin %s (%s) <- rows=%d",
                        admin_id, admin.email, len(org_rows),
                    )
                    stats["admins_emailed"] += 1
                    continue

                try:
                    ok = send_email(
                        to_email=admin.email,
                        to_name=admin.first_name or admin.short_name or "Admin",
                        subject=subject,
                        html_content=html,
                        attachments=[{"name": org_attachment_name, "content": org_xlsx}],
                    )
                    if ok:
                        stats["admins_emailed"] += 1
                    else:
                        stats["errors"].append(
                            f"Admin {admin_id} ({admin.email}): send_email returned False"
                        )
                except Exception as e:
                    stats["errors"].append(f"Admin {admin_id} ({admin.email}): {e}")
                    logger.exception("Failed to email admin %s", admin_id)

        logger.info("weekly_attendance_summary done: %s", stats)
        return stats
    finally:
        employees_db.close()
        attendance_db.close()
        roles_db.close()
        projects_db.close()


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def _parse_date(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d")


def main():
    parser = argparse.ArgumentParser(
        description="Send weekly attendance summary emails (with Excel attachment) to PMs and admins."
    )
    parser.add_argument(
        "--start", type=_parse_date, default=None,
        help="Week start (YYYY-MM-DD).  Default = previous Monday IST.",
    )
    parser.add_argument(
        "--end", type=_parse_date, default=None,
        help="Week end (YYYY-MM-DD).  Default = previous Sunday IST.",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Compute and log everything but do not actually send emails.",
    )
    parser.add_argument(
        "--save-dir", default=None,
        help="If set, every generated .xlsx is also written into this directory "
             "(useful for inspecting output during testing).",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    stats = send_weekly_attendance_summary(
        week_start=args.start,
        week_end=args.end,
        dry_run=args.dry_run,
        save_dir=args.save_dir,
    )
    print(json.dumps(stats, indent=2, default=str))
    return 1 if stats.get("errors") else 0


if __name__ == "__main__":
    sys.exit(main())

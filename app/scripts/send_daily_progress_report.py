"""
Daily progress report (DPR) email script.

Sends a daily progress report email **with an .xlsx attachment** to:
  1. Every employee's reporting manager (PM) — Excel contains only their direct reports' progress.
  2. Every admin user — Excel contains the entire organisation's progress.

Designed to be triggered by an external scheduler (system cron, k8s CronJob,
GitHub Actions, Render Cron, etc).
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
from io import BytesIO
from typing import Dict, List, Optional, Tuple

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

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
    Circle,
    Employee,
    EmployeeJobDetail,
    EmployeeRole,
    Role,
    WorkProgress,
    WorkSite,
    Site,
)
from app.utils.dpr_excel import build_dpr_excel, dpr_to_row
from app.utils.email_service import send_email
from app.utils.email_templates import dpr_admin_template, dpr_pm_template

logger = logging.getLogger(__name__)

# IST = UTC+5:30 (no DST). Fixed offset keeps containers free of tzdata deps.
IST = timezone(timedelta(hours=5, minutes=30))



# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def default_day_range() -> Tuple[datetime, datetime]:
    yesterday_ist = datetime.now(IST).date() - timedelta(days=1)
    day_start = datetime.combine(yesterday_ist, time.min, tzinfo=IST)
    day_end = datetime.combine(yesterday_ist, time.max, tzinfo=IST)
    return day_start, day_end

def _coerce_range(day_start, day_end) -> Tuple[datetime, datetime]:
    if day_start is None or day_end is None:
        return default_day_range()
    if isinstance(day_start, date) and not isinstance(day_start, datetime):
        day_start = datetime.combine(day_start, time.min, tzinfo=IST)
    if isinstance(day_end, date) and not isinstance(day_end, datetime):
        day_end = datetime.combine(day_end, time.max, tzinfo=IST)
    if day_start.tzinfo is None:
        day_start = day_start.replace(tzinfo=IST)
    if day_end.tzinfo is None:
        day_end = day_end.replace(tzinfo=IST)
    return day_start, day_end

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

def send_daily_progress_report(
    day_start: Optional[datetime] = None,
    day_end: Optional[datetime] = None,
    *,
    dry_run: bool = False,
    save_dir: Optional[str] = None,
) -> Dict:
    day_start, day_end = _coerce_range(day_start, day_end)
    period_label = f"{day_start.strftime('%d %b %Y')}"
    if day_start.date() != day_end.date():
        period_label += f" – {day_end.strftime('%d %b %Y')}"
    file_period = f"{day_start.strftime('%Y%m%d')}"

    stats = {
        "day_start": day_start.isoformat(),
        "day_end": day_end.isoformat(),
        "employees_covered": 0,
        "progress_records": 0,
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
            logger.info("daily_progress_report: no active employees found")
            return stats
        stats["employees_covered"] = len(employees)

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

        wp_rows = (
            attendance_db.query(WorkProgress)
            .filter(WorkProgress.employee_id.in_(employees.keys()))
            .filter(
                (WorkProgress.started_at.between(day_start, day_end))
                | (WorkProgress.ended_at.between(day_start, day_end))
                | (WorkProgress.created_at.between(day_start, day_end))
            )
            .order_by(WorkProgress.employee_id, WorkProgress.started_at)
            .all()
        )
        stats["progress_records"] = len(wp_rows)

        work_site_ids = {wp.work_site_id for wp in wp_rows if wp.work_site_id}
        site_by_id = {}
        if work_site_ids:
            work_sites = attendance_db.query(WorkSite).filter(WorkSite.id.in_(work_site_ids)).all()
            site_ids = {ws.site_id for ws in work_sites if ws.site_id}
            if site_ids:
                sites = projects_db.query(Site).filter(Site.id.in_(site_ids)).all()
                site_dict = {s.id: s for s in sites}
                for ws in work_sites:
                    if ws.site_id in site_dict:
                        site_by_id[ws.id] = site_dict[ws.site_id]

        excel_rows_all: List[Dict] = []
        excel_rows_by_emp: Dict[int, List[Dict]] = defaultdict(list)
        for wp in wp_rows:
            emp = employees.get(wp.employee_id)
            if not emp:
                continue
            circle_name = circle_name_by_id.get(circle_id_by_emp.get(wp.employee_id))
            rm_name = rm_name_by_id.get(reporting_to.get(wp.employee_id))
            site = site_by_id.get(wp.work_site_id)
            
            flat = dpr_to_row(
                wp,
                employee=emp,
                reporting_manager_name=rm_name,
                circle=circle_name,
                site=site,
            )
            excel_rows_all.append(flat)
            excel_rows_by_emp[wp.employee_id].append(flat)

        team_by_pm: Dict[int, List[int]] = defaultdict(list)
        for emp_id, pm_id in reporting_to.items():
            if pm_id is None:
                continue
            team_by_pm[pm_id].append(emp_id)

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
            
            if not team_rows:
                continue

            team_rows.sort(
                key=lambda r: (r.get("employee_name", "").lower(), r.get("date", ""))
            )

            xlsx_bytes = build_dpr_excel(
                team_rows,
                title="Team DPR",
                period_label=period_label,
            )
            attachment_name = f"team_dpr_{file_period}.xlsx"

            if save_dir:
                path = os.path.join(save_dir, f"pm_{pm_id}_{attachment_name}")
                with open(path, "wb") as f:
                    f.write(xlsx_bytes)
                logger.info("Wrote %s (%d rows)", path, len(team_rows))

            subject, html = dpr_pm_template(
                pm_name=pm.first_name or pm.short_name or "Manager",
                target_date=day_start,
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

        admin_ids = _get_admin_employee_ids(roles_db)
        if admin_ids and excel_rows_all:
            org_rows = sorted(
                excel_rows_all,
                key=lambda r: (r.get("employee_name", "").lower(), r.get("date", "")),
            )
            org_xlsx = build_dpr_excel(
                org_rows,
                title="Org DPR",
                period_label=period_label,
            )
            org_attachment_name = f"org_dpr_{file_period}.xlsx"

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

                subject, html = dpr_admin_template(
                    admin_name=admin.first_name or admin.short_name or "Admin",
                    target_date=day_start,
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

        logger.info("daily_progress_report done: %s", stats)
        return stats
    finally:
        employees_db.close()
        attendance_db.close()
        roles_db.close()
        projects_db.close()

def _parse_date(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d")

def main():
    parser = argparse.ArgumentParser(
        description="Send daily progress report (DPR) emails (with Excel attachment) to PMs and admins."
    )
    parser.add_argument(
        "--start", type=_parse_date, default=None,
        help="Target date start (YYYY-MM-DD). Default = yesterday IST.",
    )
    parser.add_argument(
        "--end", type=_parse_date, default=None,
        help="Target date end (YYYY-MM-DD). Default = yesterday IST.",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Compute and log everything but do not actually send emails.",
    )
    parser.add_argument(
        "--save-dir", default=None,
        help="If set, every generated .xlsx is also written into this directory.",
    )
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    stats = send_daily_progress_report(
        day_start=args.start,
        day_end=args.end,
        dry_run=args.dry_run,
        save_dir=args.save_dir,
    )
    print(json.dumps(stats, indent=2, default=str))
    return 1 if stats.get("errors") else 0

if __name__ == "__main__":
    sys.exit(main())

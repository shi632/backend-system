import os
import sys
# import app.config

# Add the project root directory to sys.path for module imports
# fmt: off
# isort: skip_file
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))
# fmt: on

import argparse
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import and_, func
from sqlalchemy.orm import Session

from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_roles_db,
)
from app.models.model import (
    Attendance,
    Employee,
    EmployeeRole,
    LeaveApplication,
    Role,
    ScriptExecutionLog,
    WorkProgress,
    OutStationAttendanceLogs
)

from app.schemas.attendance import AttendanceStatus
from app.utils.utils import generate_random_digit_id

# Import required modules and models

STATUS_CODES = {
    "RUNNING": 0,
    "SUCCESS": 1,
    "FAILED": 2,
}


def _parse_date(s: str) -> date:
    return date.fromisoformat(s)


def _daterange(start: date, end: date):
    cur = start
    while cur <= end:
        yield cur
        cur = cur + timedelta(days=1)


def process_mark_absent_na_for_day(
    *,
    target_day: date,
    attendance_db: Session,
    employee_db: Session,
    roles_db: Session,
) -> dict:
    """Process attendance reconciliation for a single day (target_day).

    Rules:
      - If checked in on target_day and no checkout:
          - If any WorkProgress.ended_at on target_day -> set checkout_time = latest ended_at
          - Else -> mark Absent NA
      - If no attendance marked and not on leave -> mark Absent NA

    Returns counts for logging.
    """
    cutoff_time = datetime.combine(
        target_day + timedelta(days=1), time(hour=6, minute=30), tzinfo=timezone.utc
    )

    # Step 1: Fetch all active employees with the "employee" role
    employee_role_ids = (
        roles_db.query(Role.id)
        .filter(func.lower(Role.role_name) == "employee")
        .all()
    )
    employee_role_ids = [role.id for role in employee_role_ids]
    if not employee_role_ids:
        return {"auto_checkout": 0, "absent_na": 0}

    employee_ids_with_role = (
        roles_db.query(EmployeeRole.employee_id)
        .filter(
            EmployeeRole.role_id.in_(employee_role_ids),
            EmployeeRole.is_active == 1,
        )
        .all()
    )
    employee_ids_with_role = [emp.employee_id for emp in employee_ids_with_role]
    if not employee_ids_with_role:
        return {"auto_checkout": 0, "absent_na": 0}

    active_employees = (
        employee_db.query(Employee.employee_id)
        .filter(
            Employee.is_active == 1,
            Employee.employee_id.in_(employee_ids_with_role),
        )
        .all()
    )
    active_employee_ids = [emp.employee_id for emp in active_employees]
    if not active_employee_ids:
        return {"auto_checkout": 0, "absent_na": 0}

    # Step 2: Marked attendance (checked in on target_day)
    marked_attendance = (
        attendance_db.query(Attendance.employee_id)
        .filter(
            func.date(Attendance.checkin_time) == target_day,
            Attendance.employee_id.in_(active_employee_ids),
            Attendance.checkin_time < cutoff_time,
        )
        .all()
    )
    marked_employee_ids = {record.employee_id for record in marked_attendance}

    from app.models.model import AttendanceApproval

    attendance_ids_day = [
        att.id
        for att in attendance_db.query(Attendance.id)
        .filter(
            func.date(Attendance.checkin_time) == target_day,
            Attendance.employee_id.in_(active_employee_ids),
        )
        .all()
    ]

    approved_attendance_ids = set(
        appr.attendance_id
        for appr in attendance_db.query(AttendanceApproval.attendance_id)
        .filter(
            AttendanceApproval.attendance_id.in_(attendance_ids_day),
            AttendanceApproval.status == 1,
        )
        .all()
    )

    # Step 2.1: Auto-checkout or mark Absent NA
    auto_checkout_count = 0

    no_checkout_attendance = (
        attendance_db.query(Attendance)
        .filter(
            func.date(Attendance.checkin_time) == target_day,
            Attendance.employee_id.in_(active_employee_ids),
            Attendance.checkin_time < cutoff_time,
            Attendance.checkout_time.is_(None),
            Attendance.status != AttendanceStatus.ABSENT_NA,
        )
        .all()
    )

    if no_checkout_attendance:
        emp_ids = list({att.employee_id for att in no_checkout_attendance})
        latest_activity_rows = (
            attendance_db.query(
                WorkProgress.employee_id,
                func.max(WorkProgress.ended_at).label("activity_end_time"),
            )
            .filter(
                WorkProgress.employee_id.in_(emp_ids),
                WorkProgress.ended_at.isnot(None),
                func.date(WorkProgress.ended_at) == target_day,
            )
            .group_by(WorkProgress.employee_id)
            .all()
        )
        activity_end_time_by_emp = {
            row.employee_id: row.activity_end_time for row in latest_activity_rows
        }

        for att in no_checkout_attendance:
            if att.id in approved_attendance_ids:
                continue

            activity_end_time = activity_end_time_by_emp.get(att.employee_id)
            if activity_end_time:
                att.checkout_time = activity_end_time
                auto_checkout_count += 1
            else:
                # No completed work activity recorded => mark as Absent NA
                att.status = AttendanceStatus.ABSENT_NA

            att.updated_at = datetime.now(timezone.utc)

        attendance_db.commit()


    # Step 3: Leave
    employees_on_leave = (
        attendance_db.query(LeaveApplication.employee_id)
        .filter(
            and_(
                LeaveApplication.employee_id.in_(active_employee_ids),
                LeaveApplication.from_date <= target_day,
                LeaveApplication.to_date >= target_day,
            )
        )
        .all()
    )
    leave_employee_ids = {record.employee_id for record in employees_on_leave}


    # Step 3.1: On Duty (Outstation)
    
    employees_on_onduty = (
        attendance_db.query(OutStationAttendanceLogs.employee_id)
        .filter(
            and_(
                OutStationAttendanceLogs.employee_id.in_(active_employee_ids),
                OutStationAttendanceLogs.from_date <= target_day,
                OutStationAttendanceLogs.to_date >= target_day,
            )
        )
        .all()
    )
    onduty_employee_ids = {record.employee_id for record in employees_on_onduty}

    # Step 4: Absent NA (active employees without attendance, not on leave, not on on-duty)
    absent_employee_ids = set(active_employee_ids) - marked_employee_ids - leave_employee_ids - onduty_employee_ids
    if not absent_employee_ids:
        return {
            "auto_checkout": auto_checkout_count,
            "absent_na": 0,
        }

    # Step 5: Insert/update Absent NA
    absent_na_count = 0
    for employee_id in absent_employee_ids:
        existing_attendance = (
            attendance_db.query(Attendance)
            .filter(
                Attendance.employee_id == employee_id,
                func.date(Attendance.created_at) == target_day,
            )
            .first()
        )
        if existing_attendance:
            if existing_attendance.id in approved_attendance_ids:
                continue
            existing_attendance.status = AttendanceStatus.ABSENT_NA
            existing_attendance.updated_at = datetime.now(timezone.utc)
            absent_na_count += 1
        else:
            absent_record = Attendance(
                id=generate_random_digit_id(employee_db),
                employee_id=employee_id,
                checkin_time=None,
                checkout_time=None,
                status=AttendanceStatus.ABSENT_NA,
                created_at=datetime.combine(
                    target_day, datetime.min.time(), tzinfo=timezone.utc
                ),
                updated_at=datetime.now(timezone.utc),
            )
            attendance_db.add(absent_record)
            absent_na_count += 1

    attendance_db.commit()

    return {
        "auto_checkout": auto_checkout_count,
        "absent_na": absent_na_count,
    }


def mark_absent_na():
    """Run for yesterday by default, or for a custom date range."""
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--start", type=str, default=None)
    parser.add_argument("--end", type=str, default=None)
    args, _ = parser.parse_known_args()

    if args.start and args.end:
        start_day = _parse_date(args.start)
        end_day = _parse_date(args.end)
    elif args.start and not args.end:
        start_day = _parse_date(args.start)
        end_day = start_day
    else:
        today = datetime.now(timezone.utc).date()
        start_day = today - timedelta(days=1)
        end_day = start_day

    print("Starting the process to mark 'Absent NA' employees...")
    attendance_db: Session = next(get_attendance_db())
    employee_db: Session = next(get_employees_db())
    roles_db: Session = next(get_roles_db())

    script_log = ScriptExecutionLog(
        script_name="mark_absent_na",
        start_time=datetime.now(timezone.utc),
        status=STATUS_CODES["RUNNING"],
        message=None,
    )
    attendance_db.add(script_log)
    attendance_db.commit()

    try:
        total_auto_checkout = 0
        total_absent_na = 0

        for day in _daterange(start_day, end_day):
            counts = process_mark_absent_na_for_day(
                target_day=day,
                attendance_db=attendance_db,
                employee_db=employee_db,
                roles_db=roles_db,
            )
            total_auto_checkout += counts["auto_checkout"]
            total_absent_na += counts["absent_na"]

        script_log.id = generate_random_digit_id(employee_db)
        script_log.status = STATUS_CODES["SUCCESS"]
        script_log.end_time = datetime.now(timezone.utc)
        script_log.message = (
            f"Processed {start_day} to {end_day}. "
            f"AUTO_CHECKOUT={total_auto_checkout}, ABSENT_NA={total_absent_na}."
        )
        attendance_db.commit()

        print(script_log.message)

    except Exception as e:
        script_log.status = STATUS_CODES["FAILED"]
        script_log.end_time = datetime.now(timezone.utc)
        script_log.message = str(e)
        attendance_db.commit()
        print("ERROR:", e)


if __name__ == "__main__":
    mark_absent_na()
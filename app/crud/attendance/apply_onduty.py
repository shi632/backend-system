from datetime import datetime, timedelta
from app.models.model import Attendance, OutStationAttendanceLogs
from app.utils.response import SuccessResponse, ErrorResponse
from app.utils.utils import generate_random_digit_id
from app.schemas.attendance import AttendanceStatus, OnDutyRequest


# New On Duty logic using OutStationAttendanceLogs and out_att_id


def apply_onduty(*, payload: OnDutyRequest, attendance_db, employees_db, current_user):
    """
    Apply On Duty: create a log entry in OutStationAttendanceLogs, then create a single attendance entry for the from_date with out_att_id set to the log id (like apply_leave).
    """
    employee_id = current_user["employee_id"]
    try:
        from_date = datetime.strptime(payload.from_date, "%Y-%m-%d").date()
        to_date = datetime.strptime(payload.to_date, "%Y-%m-%d").date()
    except Exception:
        return ErrorResponse(code=400, message="Invalid date format. Use YYYY-MM-DD.")
    if to_date < from_date:
        return ErrorResponse(code=400, message="to_date cannot be earlier than from_date.")

    # Create OutStationAttendanceLogs entry (all details go here)
    out_att_log = OutStationAttendanceLogs(
        id=generate_random_digit_id(employees_db),
        employee_id=employee_id,
        from_date=from_date,
        to_date=to_date,
        location=payload.location,
        remarks=payload.remarks,
    )
    attendance_db.add(out_att_log)
    attendance_db.flush()  # Get out_att_log.id

    # Create a single attendance entry for the from_date, with out_att_id set
    attendance_entry = Attendance(
        id=generate_random_digit_id(employees_db),
        employee_id=employee_id,
        out_att_id=out_att_log.id,
        checkin_time=datetime.combine(from_date, datetime.min.time()),
        checkout_time=None,
        checkin_latitude=None,
        checkin_longitude=None,
        checkout_latitude=None,
        checkout_longitude=None,
        status=AttendanceStatus.OUTSTATION.value,
        employee_remarks=payload.remarks,
        created_at=datetime.utcnow(),
    )
    attendance_db.add(attendance_entry)
    attendance_db.commit()

    return SuccessResponse(
        code=200,
        message="On Duty applied successfully.",
        data={
            "employee_id": employee_id,
            "out_att_id": out_att_log.id,
            "from_date": from_date,
            "to_date": to_date,
            "created_at": out_att_log.created_at if hasattr(out_att_log, 'created_at') else None,
            "updated_at": out_att_log.updated_at if hasattr(out_att_log, 'updated_at') else None,
        },
    )

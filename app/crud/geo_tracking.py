import base64
import json
import math
from datetime import date, datetime, time, timezone
from typing import Optional

from fastapi import APIRouter
from geopy.distance import geodesic  # Add this import
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session

from app.models.model import (
    Attendance,
    Employee,
    EmployeeJobDetail,
    EmployeeLocation,
    OutStationAttendanceLogs,
    Site,
    WorkProgress,
    WorkSite,
)
from app.schemas.geo_tracking import GeoTrackingInput, GeoTrackingRecord
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import generate_random_digit_id, search_filter

router = APIRouter()

MIN_DISTANCE_METERS = 10.0  # Minimum distance to consider as movement


def store_employee_location(
    *,
    current_user: dict,
    employee_db: Session,
    geo_tracking_db: Session,
    location: GeoTrackingInput,
):
    """
    Stores the current location of an employee if the movement since the last recorded location
    exceeds a minimum threshold. Returns a success response if stored, or a message if not.
    """
    employee_id = current_user["employee_id"]

    # verify employee exists
    employee = (
        employee_db.query(Employee).filter(Employee.employee_id == employee_id).first()
    )
    if not employee:
        return ErrorResponse(code=404, message="Employee not found")

    # get last location
    last_location = (
        geo_tracking_db.query(EmployeeLocation)
        .filter(EmployeeLocation.employee_id == employee_id)
        .order_by(EmployeeLocation.created_at.desc())
        .first()
    )

    # check distance before storing
    if last_location:
        prev_coords = (last_location.latitude, last_location.longitude)
        new_coords = (location.latitude, location.longitude)

        # calculate distance in meters
        distance = geodesic(prev_coords, new_coords).meters

        # ignore if movement is less than minimum distance
        if distance < MIN_DISTANCE_METERS:
            return SuccessResponse(
                code=200,
                message="Location not stored (no significant movement)",
            )

    # store location data
    employee_location = EmployeeLocation(
        id=generate_random_digit_id(employee_db),
        employee_id=employee_id,
        latitude=location.latitude,
        longitude=location.longitude,
    )
    geo_tracking_db.add(employee_location)
    geo_tracking_db.commit()

    return SuccessResponse(
        code=201,
        message="Location stored successfully",
    )


def get_employee_locations_by_date(
    *, geo_tracking_db: Session, employee_id: str, date: str
):
    """
    Retrieves and deduplicates all location records for a given employee on a specific date.
    Consecutive locations within a minimum distance are skipped. Returns a success or error response.
    """
    from sqlalchemy import and_, func

    from app.models.model import EmployeeLocation

    # fetch locations for the employee on the specified date
    locations = (
        geo_tracking_db.query(EmployeeLocation)
        .filter(
            and_(
                EmployeeLocation.employee_id == employee_id,
                func.date(EmployeeLocation.created_at) == date,
            )
        )
        .order_by(EmployeeLocation.created_at.asc())
        .all()
    )

    if not locations:
        return ErrorResponse(
            code=404, message="No locations found for this employee on the given date"
        )

    # deduplicate consecutive locations
    deduped_locations = []
    prev_lat = prev_long = None
    for loc in locations:
        if prev_lat is not None and prev_long is not None:
            # calculate distance from previous location in meters
            distance = geodesic(
                (prev_lat, prev_long), (loc.latitude, loc.longitude)
            ).meters
            # skip if movement is less than minimum distance
            if distance < MIN_DISTANCE_METERS:
                continue
        deduped_locations.append(GeoTrackingRecord.model_validate(loc))
        prev_lat, prev_long = loc.latitude, loc.longitude

    return SuccessResponse(
        code=200, message="Locations fetched successfully", data=deduped_locations
    )


# ---------------------------------------------------------------------------
# Live tracking (active employees + per-employee detail)
# ---------------------------------------------------------------------------


def _humanize_delta(past: datetime, now: datetime) -> str:
    """Return a short "X minutes ago" style label for a past timestamp.

    Tolerates a mix of naive / tz-aware datetimes by normalising both sides
    to UTC-aware before subtracting (naive values are assumed to be UTC, which
    matches how Postgres TIMESTAMPTZ rows are returned)."""
    if past is None:
        return None
    if past.tzinfo is None:
        past = past.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    seconds = int((now - past).total_seconds())
    if seconds < 0:
        seconds = 0
    if seconds < 5:
        return "Just now"
    if seconds < 60:
        return f"{seconds} seconds ago"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = hours // 24
    return f"{days} day{'s' if days != 1 else ''} ago"


def _encode_cursor(last_seen_at: datetime, employee_id: int) -> str:
    payload = {"t": last_seen_at.isoformat(), "id": int(employee_id)}
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()


def _decode_cursor(cursor: str):
    raw = base64.urlsafe_b64decode(cursor.encode()).decode()
    obj = json.loads(raw)
    return datetime.fromisoformat(obj["t"]), int(obj["id"])


def _scoped_employee_ids(*, current_user: dict, employees_db: Session):
    """Resolve the set of employee_ids the caller is allowed to see.

    Route-level permission already gates access to live tracking. Here we
    only narrow the visible set for PMs (their direct reports). All other
    permitted roles see every active employee.
    """
    role = str(current_user.get("role", "")).lower()
    user_id = current_user.get("employee_id")

    if role == "pm":
        rows = (
            employees_db.query(EmployeeJobDetail.employee_id)
            .join(Employee, EmployeeJobDetail.employee_id == Employee.employee_id)
            .filter(
                EmployeeJobDetail.reporting_manager == user_id,
                EmployeeJobDetail.is_active == 1,
                Employee.is_active == 1,
            )
            .all()
        )
        return {r.employee_id for r in rows}, None

    rows = (
        employees_db.query(Employee.employee_id)
        .filter(Employee.is_active == 1)
        .all()
    )
    return {r.employee_id for r in rows}, None


def _resolve_current_site_map(
    *,
    employee_ids,
    target_date: date,
    attendance_db: Session,
    projects_db: Session,
):
    """For each employee, find the most recent WorkProgress for the target date
    and resolve to a {employee_id: site_dict} map."""
    if not employee_ids:
        return {}

    day_start = datetime.combine(target_date, time.min)
    day_end = datetime.combine(target_date, time.max)

    rows = (
        attendance_db.query(
            WorkProgress.employee_id,
            WorkProgress.work_site_id,
            WorkProgress.started_at,
        )
        .filter(
            WorkProgress.employee_id.in_(employee_ids),
            WorkProgress.started_at.isnot(None),
            WorkProgress.started_at >= day_start,
            WorkProgress.started_at <= day_end,
        )
        .order_by(WorkProgress.employee_id, WorkProgress.started_at.desc())
        .all()
    )

    # First row per employee (latest because of DESC order).
    emp_to_worksite = {}
    for r in rows:
        if r.employee_id not in emp_to_worksite:
            emp_to_worksite[r.employee_id] = r.work_site_id

    if not emp_to_worksite:
        return {}

    work_site_ids = list({wsid for wsid in emp_to_worksite.values() if wsid})
    ws_to_site_id = {}
    if work_site_ids:
        ws_rows = (
            attendance_db.query(WorkSite.id, WorkSite.site_id)
            .filter(WorkSite.id.in_(work_site_ids))
            .all()
        )
        ws_to_site_id = {ws.id: ws.site_id for ws in ws_rows}

    site_ids = list({sid for sid in ws_to_site_id.values() if sid})
    site_map = {}
    if site_ids:
        site_rows = (
            projects_db.query(Site.id, Site.site_id, Site.name)
            .filter(Site.id.in_(site_ids))
            .all()
        )
        site_map = {
            s.id: {"id": s.id, "site_id": s.site_id, "site_name": s.name}
            for s in site_rows
        }

    result = {}
    for emp_id, ws_id in emp_to_worksite.items():
        site_pk = ws_to_site_id.get(ws_id)
        if site_pk and site_pk in site_map:
            result[emp_id] = site_map[site_pk]
    return result


def get_active_employees_with_location(
    *,
    current_user: dict,
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
    geo_tracking_db: Session,
    limit: int = 30,
    cursor: Optional[str] = None,
    search: Optional[str] = None,
):
    """Cursor-paginated list of employees who marked attendance today and have
    at least one stored location, with their latest location for the live map.

    Sort: last_seen_at DESC, employee_id ASC (tie-breaker).
    Cursor: base64(JSON({"t": iso_last_seen_at, "id": employee_id})).
    """
    scoped_ids, err = _scoped_employee_ids(
        current_user=current_user, employees_db=employees_db
    )
    if err is not None:
        return err

    now_utc = datetime.now(timezone.utc)
    today = now_utc.date()

    empty_data = {
        "total_count": 0,
        "total_records": 0,
        "total_pages": 0,
        "limit": limit,
        "next_cursor": None,
        "has_more": False,
        "server_time": now_utc,
        "records": [],
    }

    if not scoped_ids:
        return SuccessResponse(
            code=200,
            message="No active employees found.",
            data=empty_data,
        )

    # Employees who checked in today (within scope)
    attendance_rows = (
        attendance_db.query(
            Attendance.employee_id,
            func.min(Attendance.checkin_time).label("checkin_time"),
        )
        .filter(
            Attendance.employee_id.in_(scoped_ids),
            Attendance.checkin_time.isnot(None),
            func.date(Attendance.checkin_time) == today,
        )
        .group_by(Attendance.employee_id)
        .all()
    )
    if not attendance_rows:
        return SuccessResponse(
            code=200,
            message="No employees marked attendance today.",
            data=empty_data,
        )

    checkin_map = {a.employee_id: a.checkin_time for a in attendance_rows}
    active_ids = set(checkin_map.keys())

    # Optional search filter on employee name / code (reuses shared util)
    if search and search.strip():
        search_query = employees_db.query(Employee.employee_id).filter(
            Employee.employee_id.in_(active_ids)
        )
        search_query = search_filter(
            search_query,
            search,
            Employee.short_name,
            Employee.employee_code,
            Employee.first_name,
            Employee.last_name,
        )
        active_ids = {r.employee_id for r in search_query.all()}
        if not active_ids:
            return SuccessResponse(
                code=200,
                message="No active employees match the search.",
                data=empty_data,
            )

    # Build the "latest location per employee" subquery (geo DB).
    # Restrict to today's pings only — prior-day locations must not surface
    # as the current live position.
    today_start = datetime.combine(today, time.min)
    today_end = datetime.combine(today, time.max)
    latest_sq = (
        geo_tracking_db.query(
            EmployeeLocation.employee_id.label("employee_id"),
            func.max(EmployeeLocation.created_at).label("last_seen_at"),
        )
        .filter(
            EmployeeLocation.employee_id.in_(active_ids),
            EmployeeLocation.created_at >= today_start,
            EmployeeLocation.created_at <= today_end,
        )
        .group_by(EmployeeLocation.employee_id)
        .subquery()
    )

    # total_count = active-today employees that have at least one location
    total_count = geo_tracking_db.query(latest_sq).count()

    if total_count == 0:
        empty_data["total_count"] = 0
        empty_data["total_pages"] = 0
        return SuccessResponse(
            code=200,
            message="No live locations available yet for today.",
            data=empty_data,
        )

    loc_query = geo_tracking_db.query(EmployeeLocation).join(
        latest_sq,
        and_(
            EmployeeLocation.employee_id == latest_sq.c.employee_id,
            EmployeeLocation.created_at == latest_sq.c.last_seen_at,
        ),
    )

    # Apply cursor (keyset)
    if cursor:
        try:
            cur_t, cur_id = _decode_cursor(cursor)
        except Exception:
            return ErrorResponse(code=400, message="Invalid cursor.")
        loc_query = loc_query.filter(
            or_(
                EmployeeLocation.created_at < cur_t,
                and_(
                    EmployeeLocation.created_at == cur_t,
                    EmployeeLocation.employee_id > cur_id,
                ),
            )
        )

    loc_query = loc_query.order_by(
        EmployeeLocation.created_at.desc(),
        EmployeeLocation.employee_id.asc(),
    )

    page_rows = loc_query.limit(limit + 1).all()
    has_more = len(page_rows) > limit
    page_rows = page_rows[:limit]
    page_emp_ids = [loc.employee_id for loc in page_rows]

    # Hydrate employee + designation + site + outstation for visible rows only
    emp_map = {}
    designation_map = {}
    site_map = {}
    outstation_set = set()

    if page_emp_ids:
        emp_rows = (
            employees_db.query(
                Employee.employee_id,
                Employee.short_name,
                Employee.employee_code,
            )
            .filter(Employee.employee_id.in_(page_emp_ids))
            .all()
        )
        emp_map = {e.employee_id: e for e in emp_rows}

        designation_rows = (
            employees_db.query(
                EmployeeJobDetail.employee_id,
                EmployeeJobDetail.designation,
            )
            .filter(
                EmployeeJobDetail.employee_id.in_(page_emp_ids),
                EmployeeJobDetail.is_active == 1,
            )
            .all()
        )
        designation_map = {d.employee_id: d.designation for d in designation_rows}

        site_map = _resolve_current_site_map(
            employee_ids=page_emp_ids,
            target_date=today,
            attendance_db=attendance_db,
            projects_db=projects_db,
        )

        outstation_rows = (
            attendance_db.query(OutStationAttendanceLogs.employee_id)
            .filter(
                OutStationAttendanceLogs.employee_id.in_(page_emp_ids),
                OutStationAttendanceLogs.from_date <= today,
                OutStationAttendanceLogs.to_date >= today,
            )
            .all()
        )
        outstation_set = {o.employee_id for o in outstation_rows}

    records = []
    last_row = None
    for loc in page_rows:
        emp = emp_map.get(loc.employee_id)
        records.append(
            {
                "employee_id": loc.employee_id,
                "employee_name": emp.short_name if emp else None,
                "employee_code": emp.employee_code if emp else None,
                "designation": designation_map.get(loc.employee_id),
                "check_in": checkin_map.get(loc.employee_id),
                "location_type": (
                    "out_station" if loc.employee_id in outstation_set else "regular"
                ),
                "site": site_map.get(loc.employee_id),
                "location": {
                    "latitude": loc.latitude,
                    "longitude": loc.longitude,
                    "last_recorded_at": _humanize_delta(loc.created_at, now_utc),
                    "last_recorded_at_iso": loc.created_at,
                },
            }
        )
        last_row = loc

    next_cursor = None
    if has_more and last_row is not None:
        next_cursor = _encode_cursor(last_row.created_at, last_row.employee_id)

    total_pages = math.ceil(total_count / limit) if limit > 0 else 0

    return SuccessResponse(
        code=200,
        message="Active employees fetched successfully.",
        data={
            "total_count": total_count,
            "total_records": len(records),
            "total_pages": total_pages,
            "limit": limit,
            "next_cursor": next_cursor,
            "has_more": has_more,
            "server_time": now_utc,
            "records": records,
        },
    )


def get_employee_live_details(
    *,
    employee_id: int,
    date_str: Optional[str],
    current_user: dict,
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
    geo_tracking_db: Session,
):
    """Detail view used when the user clicks an employee on the live tracking
    screen. Returns the employee's profile snapshot and the latest stored
    location for the requested date."""
    role = str(current_user.get("role", "")).lower()
    user_id = current_user.get("employee_id")

    # Route-level permission already authorises the caller; only narrow the
    # scope for PMs to their direct reports.
    if role == "pm":
        is_report = (
            employees_db.query(EmployeeJobDetail.id)
            .filter(
                EmployeeJobDetail.employee_id == employee_id,
                EmployeeJobDetail.reporting_manager == user_id,
                EmployeeJobDetail.is_active == 1,
            )
            .first()
        )
        if not is_report:
            return ErrorResponse(
                code=403,
                message="You are not authorized to view this employee.",
            )

    if date_str:
        try:
            target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            return ErrorResponse(code=400, message="date must be YYYY-MM-DD.")
    else:
        target_date = datetime.now(timezone.utc).date()

    emp = (
        employees_db.query(Employee)
        .filter(Employee.employee_id == employee_id)
        .first()
    )
    if not emp:
        return ErrorResponse(code=404, message="Employee not found.")

    designation_row = (
        employees_db.query(EmployeeJobDetail.designation)
        .filter(
            EmployeeJobDetail.employee_id == employee_id,
            EmployeeJobDetail.is_active == 1,
        )
        .first()
    )
    designation = designation_row.designation if designation_row else None

    attendance = (
        attendance_db.query(Attendance)
        .filter(
            Attendance.employee_id == employee_id,
            Attendance.checkin_time.isnot(None),
            func.date(Attendance.checkin_time) == target_date,
        )
        .order_by(Attendance.checkin_time.asc())
        .first()
    )

    day_start = datetime.combine(target_date, time.min)
    day_end = datetime.combine(target_date, time.max)
    # Latest location strictly within the requested date (defaults to today)
    # so a previous day's ping never appears as the current live position.
    latest = (
        geo_tracking_db.query(EmployeeLocation)
        .filter(
            EmployeeLocation.employee_id == employee_id,
            EmployeeLocation.created_at >= day_start,
            EmployeeLocation.created_at <= day_end,
        )
        .order_by(EmployeeLocation.created_at.desc())
        .first()
    )

    site_map = _resolve_current_site_map(
        employee_ids=[employee_id],
        target_date=target_date,
        attendance_db=attendance_db,
        projects_db=projects_db,
    )
    site_obj = site_map.get(employee_id)

    outstation = (
        attendance_db.query(OutStationAttendanceLogs.id)
        .filter(
            OutStationAttendanceLogs.employee_id == employee_id,
            OutStationAttendanceLogs.from_date <= target_date,
            OutStationAttendanceLogs.to_date >= target_date,
        )
        .first()
    )

    now_utc = datetime.now(timezone.utc)

    employee_block = {
        "employee_id": emp.employee_id,
        "employee_name": emp.short_name,
        "employee_code": emp.employee_code,
        "designation": designation,
        "check_in": attendance.checkin_time if attendance else None,
        "location_type": "out_station" if outstation else "regular",
        "site": site_obj,
        "location": (
            {
                "latitude": latest.latitude,
                "longitude": latest.longitude,
                "last_recorded_at": _humanize_delta(latest.created_at, now_utc),
                "last_recorded_at_iso": latest.created_at,
            }
            if latest
            else None
        ),
    }

    return SuccessResponse(
        code=200,
        message="Employee location details fetched successfully.",
        data={
            "employee": employee_block,
            "date": target_date.isoformat(),
        },
    )

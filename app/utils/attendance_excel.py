"""
Excel sheet builder for weekly attendance summary emails.

Produces an .xlsx workbook (bytes) with one row per Attendance record.
Designed to be easy to swap when a final template is provided: edit
_EXCEL_COLUMNS and the corresponding _row_from_attendance() — nothing else
needs to change.
"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from typing import Dict, Iterable, List, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.schemas.attendance import AttendanceStatus

# Numeric status code -> human-readable label.  Mirrors AttendanceStatus enum.
_STATUS_LABEL = {
    AttendanceStatus.SUBMITTED.value: "Submitted",
    AttendanceStatus.P.value: "Present",
    AttendanceStatus.A.value: "Absent",
    AttendanceStatus.L.value: "Leave",
    AttendanceStatus.IDLE.value: "Idle",
    AttendanceStatus.H.value: "Holiday",
    AttendanceStatus.WO.value: "Week Off",
    AttendanceStatus.ABSENT_NA.value: "Absent (NA)",
    AttendanceStatus.INCOMPLETE.value: "Incomplete",
    AttendanceStatus.OUTSTATION.value: "Outstation",
}

# Ordered list of (header, key) -> the key is read from the row-dict that
# build_attendance_excel() receives.  Change this list when the user gives the
# final template — that's the only place you need to touch.
_EXCEL_COLUMNS: List[tuple] = [
    ("Employee Code", "employee_code"),
    ("Employee Name", "employee_name"),
    ("Email", "email"),
    ("Circle", "circle"),
    ("Reporting Manager", "reporting_manager_name"),
    ("Date", "date"),
    ("Check-in", "checkin_time"),
    ("Check-out", "checkout_time"),
    ("Hours", "hours"),
    ("Status", "status_label"),
    ("Remarks", "employee_remarks"),
]


def _fmt_dt(dt: Optional[datetime]) -> str:
    if not dt:
        return ""
    return dt.strftime("%Y-%m-%d %H:%M")


def _fmt_date(dt: Optional[datetime]) -> str:
    if not dt:
        return ""
    return dt.strftime("%Y-%m-%d")


def attendance_to_row(
    att,
    *,
    employee,
    reporting_manager_name: Optional[str],
    circle: Optional[str],
) -> Dict:
    """Convert an Attendance ORM row + denormalised lookups into a flat dict."""
    full_name = " ".join(
        x for x in [getattr(employee, "first_name", None),
                    getattr(employee, "middle_name", None),
                    getattr(employee, "last_name", None)] if x
    ) or getattr(employee, "short_name", None) or ""

    # Anchor date: prefer checkin_time, fall back to checkout_time
    anchor = att.checkin_time or att.checkout_time

    hours = ""
    if att.checkin_time and att.checkout_time:
        try:
            delta = att.checkout_time - att.checkin_time
            hours = round(max(0.0, delta.total_seconds() / 3600.0), 2)
        except Exception:
            hours = ""

    return {
        "employee_code": getattr(employee, "employee_code", "") or "",
        "employee_name": full_name,
        "email": getattr(employee, "email", "") or "",
        "circle": circle or "",
        "reporting_manager_name": reporting_manager_name or "",
        "date": _fmt_date(anchor),
        "checkin_time": _fmt_dt(att.checkin_time),
        "checkout_time": _fmt_dt(att.checkout_time),
        "hours": hours,
        "status_label": _STATUS_LABEL.get(att.status, "Unknown"),
        "status_code": att.status if att.status is not None else "",
        "employee_remarks": att.employee_remarks or "",
    }


def build_attendance_excel(
    rows: Iterable[Dict],
    *,
    title: str = "Weekly Attendance",
    period_label: str = "",
) -> bytes:
    """
    Build an .xlsx file from flat row-dicts and return its raw bytes.
    `rows` items must contain the keys listed in _EXCEL_COLUMNS.
    """
    wb = Workbook()
    ws = wb.active
    ws.title = (title[:28] + "…") if len(title) > 30 else title

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="1F2937")
    center = Alignment(horizontal="center", vertical="center")

    current_row = 1

    if period_label:
        ws.cell(row=current_row, column=1, value=f"{title} — {period_label}").font = Font(
            bold=True, size=12
        )
        ws.merge_cells(
            start_row=current_row,
            start_column=1,
            end_row=current_row,
            end_column=len(_EXCEL_COLUMNS),
        )
        current_row += 2  # blank row after title

    header_row = current_row
    for col_idx, (header, _key) in enumerate(_EXCEL_COLUMNS, start=1):
        cell = ws.cell(row=header_row, column=col_idx, value=header)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = center
    current_row += 1

    rows_list = list(rows)
    for r in rows_list:
        for col_idx, (_header, key) in enumerate(_EXCEL_COLUMNS, start=1):
            ws.cell(row=current_row, column=col_idx, value=r.get(key, ""))
        current_row += 1

    # Auto-width: small heuristic
    for col_idx, (header, key) in enumerate(_EXCEL_COLUMNS, start=1):
        max_len = len(header)
        for r in rows_list:
            v = r.get(key, "")
            if v is None:
                continue
            l = len(str(v))
            if l > max_len:
                max_len = l
        ws.column_dimensions[get_column_letter(col_idx)].width = min(max_len + 2, 40)

    # Freeze header row
    ws.freeze_panes = ws.cell(row=header_row + 1, column=1)

    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()

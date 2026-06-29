"""
Excel sheet builder for daily progress report emails.

Produces an .xlsx workbook (bytes) with one row per WorkProgress record.
"""

from __future__ import annotations

from datetime import datetime
from io import BytesIO
from typing import Dict, Iterable, List, Optional

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.models.model import Employee, Site, WorkProgress


_EXCEL_COLUMNS: List[tuple] = [
    ("Employee Code", "employee_code"),
    ("Employee Name", "employee_name"),
    ("Circle", "circle"),
    ("Reporting Manager", "reporting_manager_name"),
    ("Date", "date"),
    ("Site ID", "site_id"),
    ("Site Name", "site_name"),
    ("Started At", "started_at"),
    ("Ended At", "ended_at"),
    ("Hours", "hours"),
    ("Remarks", "remarks"),
]


def dpr_to_row(
    wp: WorkProgress,
    *,
    employee: Employee,
    reporting_manager_name: Optional[str],
    circle: Optional[str],
    site: Optional[Site],
) -> Dict:
    full_name = " ".join(
        x for x in [getattr(employee, "first_name", None),
                    getattr(employee, "middle_name", None),
                    getattr(employee, "last_name", None)] if x
    ) or getattr(employee, "short_name", None) or ""

    anchor = wp.started_at or wp.ended_at or wp.created_at

    hours = ""
    if wp.started_at and wp.ended_at:
        try:
            delta = wp.ended_at - wp.started_at
            hours = round(max(0.0, delta.total_seconds() / 3600.0), 2)
        except Exception:
            pass

    return {
        "employee_code": getattr(employee, "employee_code", "") or "",
        "employee_name": full_name,
        "circle": circle or "",
        "reporting_manager_name": reporting_manager_name or "",
        "date": anchor.strftime("%Y-%m-%d") if anchor else "",
        "site_id": site.site_id if site else str(wp.work_site_id),
        "site_name": site.name if site else "",
        "started_at": wp.started_at.strftime("%Y-%m-%d %H:%M") if wp.started_at else "",
        "ended_at": wp.ended_at.strftime("%Y-%m-%d %H:%M") if wp.ended_at else "",
        "hours": hours,
        "remarks": wp.remarks or "",
    }


def build_dpr_excel(
    rows: Iterable[Dict],
    *,
    title: str = "Daily Progress Report",
    period_label: str = "",
) -> bytes:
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

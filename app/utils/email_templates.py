from app.utils.email_service import EMAIL_FROM_NAME


def account_setup_template(employee_name, email, password):
    subject = "Your Employee Account Has Been Created"
    html_content = f"""
    <p>Hello {employee_name},</p>
    <p>Your employee account has been created.</p>
    <p><b>Login details:</b><br>
    - Email: {email}<br>
    - Password: {password}</p>
    <p>Please log in and change your password after first login.</p>
    <p>Best regards,<br>{EMAIL_FROM_NAME}</p>
    """
    return subject, html_content


def vendor_account_setup_template(vendor_name, email, password):
    subject = "Your Vendor Account Has Been Created"
    html_content = f"""
    <p>Hello {vendor_name},</p>
    <p>Your vendor account has been enabled on our Workforce Management portal.
    You can now sign in to view your assigned work, trips, and bills.</p>
    <p><b>Login details:</b><br>
    - Email: {email}<br>
    - Password: {password}</p>
    <p>Please log in and change your password after the first login.</p>
    <p>Best regards,<br>{EMAIL_FROM_NAME}</p>
    """
    return subject, html_content


def salary_otp_template(viewer_name: str, otp: str, expires_in_minutes: int = 5):
    subject = "Your salary access verification code"
    html_content = f"""
    <p>Hello {viewer_name},</p>
    <p>You requested access to view employee salary information.</p>
    <p>Use the verification code below to confirm this request:</p>
    <p style="font-size:22px; font-weight:bold; letter-spacing:4px;">{otp}</p>
    <p>This code expires in {expires_in_minutes} minutes and can be used once.</p>
    <p>If you did not request this, you can ignore this email and consider
    rotating your account password.</p>
    <p>Best regards,<br>{EMAIL_FROM_NAME}</p>
    """
    return subject, html_content


# ---------------------------------------------------------------------------
# Weekly attendance summary
# ---------------------------------------------------------------------------

# Status code -> short label shown in column headers.  Mirrors AttendanceStatus
# enum in app/schemas/attendance.py.  Keep ordering stable so columns line up.
_ATTENDANCE_STATUS_COLUMNS = [
    ("P", "Present"),
    ("A", "Absent"),
    ("L", "Leave"),
    ("H", "Holiday"),
    ("WO", "Week Off"),
    ("IDLE", "Idle"),
    ("OUT", "Outstation"),
    ("INC", "Incomplete"),
    ("NA", "Absent (NA)"),
    ("SUB", "Submitted"),
]


def _render_summary_table(rows):
    """
    rows: list of dicts with keys:
        employee_code, employee_name,
        P, A, L, H, WO, IDLE, OUT, INC, NA, SUB,
        total_hours (float, rounded), days_recorded (int)
    """
    if not rows:
        return "<p style='color:#666;'><em>No attendance records found for this period.</em></p>"

    header_cells = (
        "<th style='padding:6px 10px;border:1px solid #ddd;background:#f3f4f6;text-align:left;'>Employee</th>"
        "<th style='padding:6px 10px;border:1px solid #ddd;background:#f3f4f6;text-align:left;'>Code</th>"
    )
    for short, full in _ATTENDANCE_STATUS_COLUMNS:
        header_cells += (
            f"<th title='{full}' style='padding:6px 8px;border:1px solid #ddd;"
            f"background:#f3f4f6;text-align:center;'>{short}</th>"
        )
    header_cells += (
        "<th style='padding:6px 10px;border:1px solid #ddd;background:#f3f4f6;text-align:right;'>Hours</th>"
        "<th style='padding:6px 10px;border:1px solid #ddd;background:#f3f4f6;text-align:right;'>Days</th>"
    )

    body_rows = []
    for r in rows:
        cells = (
            f"<td style='padding:6px 10px;border:1px solid #eee;'>{r.get('employee_name', '')}</td>"
            f"<td style='padding:6px 10px;border:1px solid #eee;color:#555;'>{r.get('employee_code', '')}</td>"
        )
        for short, _ in _ATTENDANCE_STATUS_COLUMNS:
            v = r.get(short, 0) or 0
            cells += (
                f"<td style='padding:6px 8px;border:1px solid #eee;text-align:center;"
                f"{'color:#9ca3af;' if not v else ''}'>{v}</td>"
            )
        cells += (
            f"<td style='padding:6px 10px;border:1px solid #eee;text-align:right;'>{r.get('total_hours', 0)}</td>"
            f"<td style='padding:6px 10px;border:1px solid #eee;text-align:right;'>{r.get('days_recorded', 0)}</td>"
        )
        body_rows.append(f"<tr>{cells}</tr>")

    table = (
        "<table style='border-collapse:collapse;font-family:Arial,sans-serif;"
        "font-size:13px;margin-top:8px;'>"
        f"<thead><tr>{header_cells}</tr></thead>"
        f"<tbody>{''.join(body_rows)}</tbody>"
        "</table>"
    )
    return table


def attendance_summary_pm_template(
    pm_name: str,
    week_start,
    week_end,
    *,
    team_size: int = 0,
    record_count: int = 0,
    attachment_name: str = "attendance_summary.xlsx",
):
    """Email sent to a reporting manager. The detailed data is in the attached Excel."""
    period = f"{week_start.strftime('%d %b %Y')} – {week_end.strftime('%d %b %Y')}"
    subject = f"Weekly attendance summary for your team ({period})"
    html_content = f"""
    <p>Hello {pm_name},</p>
    <p>Please find attached the weekly attendance summary for your team for the period
    <b>{period}</b>.</p>
    <ul style='margin:6px 0 12px 18px;color:#374151;'>
      <li>Team members covered: <b>{team_size}</b></li>
      <li>Attendance records: <b>{record_count}</b></li>
      <li>Attached file: <b>{attachment_name}</b></li>
    </ul>
    <p>Open the attached spreadsheet for the full breakdown — employee, date,
    check-in, check-out, hours, status and remarks.</p>
    <p>If something looks off, please review the pending approvals in the WFMS portal.</p>
    <p>Best regards,<br>{EMAIL_FROM_NAME}</p>
    """
    return subject, html_content


def attendance_summary_admin_template(
    admin_name: str,
    week_start,
    week_end,
    *,
    total_employees: int = 0,
    record_count: int = 0,
    attachment_name: str = "attendance_summary.xlsx",
):
    """Org-wide email sent to admins. Detailed data is in the attached Excel."""
    period = f"{week_start.strftime('%d %b %Y')} – {week_end.strftime('%d %b %Y')}"
    subject = f"[Admin] Org-wide weekly attendance summary ({period})"
    html_content = f"""
    <p>Hello {admin_name},</p>
    <p>Please find attached the organisation-wide attendance summary for the period
    <b>{period}</b>.</p>
    <ul style='margin:6px 0 12px 18px;color:#374151;'>
      <li>Active employees covered: <b>{total_employees}</b></li>
      <li>Attendance records: <b>{record_count}</b></li>
      <li>Attached file: <b>{attachment_name}</b></li>
    </ul>
    <p>Open the attached spreadsheet for the full breakdown — employee, date,
    check-in, check-out, hours, status and remarks.</p>
    <p>Best regards,<br>{EMAIL_FROM_NAME}</p>
    """
    return subject, html_content


# ---------------------------------------------------------------------------
# Daily Progress Report
# ---------------------------------------------------------------------------

def dpr_pm_template(
    pm_name: str,
    target_date,
    *,
    team_size: int = 0,
    record_count: int = 0,
    attachment_name: str = "daily_progress_report.xlsx",
):
    period = target_date.strftime('%d %b %Y')
    subject = f"Daily Progress Report for your team ({period})"
    html_content = f"""
    <p>Hello {pm_name},</p>
    <p>Please find attached the daily progress report (DPR) for your team for <b>{period}</b>.</p>
    <ul style='margin:6px 0 12px 18px;color:#374151;'>
      <li>Team members covered: <b>{team_size}</b></li>
      <li>Progress records: <b>{record_count}</b></li>
      <li>Attached file: <b>{attachment_name}</b></li>
    </ul>
    <p>Open the attached spreadsheet for the full breakdown — employee, site, start/end time, and remarks.</p>
    <p>Best regards,<br>{EMAIL_FROM_NAME}</p>
    """
    return subject, html_content


def dpr_admin_template(
    admin_name: str,
    target_date,
    *,
    total_employees: int = 0,
    record_count: int = 0,
    attachment_name: str = "daily_progress_report.xlsx",
):
    period = target_date.strftime('%d %b %Y')
    subject = f"[Admin] Org-wide Daily Progress Report ({period})"
    html_content = f"""
    <p>Hello {admin_name},</p>
    <p>Please find attached the organisation-wide daily progress report (DPR) for <b>{period}</b>.</p>
    <ul style='margin:6px 0 12px 18px;color:#374151;'>
      <li>Active employees covered: <b>{total_employees}</b></li>
      <li>Progress records: <b>{record_count}</b></li>
      <li>Attached file: <b>{attachment_name}</b></li>
    </ul>
    <p>Open the attached spreadsheet for the full breakdown.</p>
    <p>Best regards,<br>{EMAIL_FROM_NAME}</p>
    """
    return subject, html_content

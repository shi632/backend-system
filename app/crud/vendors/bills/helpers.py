"""
Vendor-bills module helpers — role gating, CSV parsing, period preset
resolution, period label formatting.

Bill status code constants live in `app.crud.vendors.bills.constants`
(`VendorBillStatus`). This file holds the non-constant helpers.
"""

from calendar import monthrange
from datetime import date, datetime, timedelta
from typing import Optional


def parse_csv_ints(raw: Optional[str]) -> list:
    """Turn '1,2, 3' into [1, 2, 3]."""
    if not raw:
        return []
    out = []
    for part in str(raw).split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError:
            continue
    return out


def parse_csv_strs(raw: Optional[str]) -> list:
    if not raw:
        return []
    return [p.strip() for p in str(raw).split(",") if p.strip()]


def resolve_period_preset(
    period: Optional[str],
    from_date: Optional[str],
    to_date: Optional[str],
) -> tuple:
    """
    Returns (start_date, end_date) as date objects (or None) — explicit
    from_date/to_date win over the `period` preset.
    """
    start = _parse_date(from_date)
    end = _parse_date(to_date)
    if start or end:
        return start, end
    if not period:
        return None, None
    today = date.today()
    p = period.strip().lower()
    if p == "this_month":
        s = today.replace(day=1)
        e = today.replace(day=monthrange(today.year, today.month)[1])
        return s, e
    if p == "last_month":
        first_this = today.replace(day=1)
        e = first_this - timedelta(days=1)
        s = e.replace(day=1)
        return s, e
    if p == "last_30_days":
        return today - timedelta(days=30), today
    return None, None


def _parse_date(raw: Optional[str]):
    if not raw:
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def format_period_label(period_start, period_end) -> Optional[str]:
    """Format the 'Period / Ref' column shown on the bills list page."""
    if not period_start and not period_end:
        return None
    if period_start and not period_end:
        return period_start.strftime("%b %d %Y")
    if not period_start and period_end:
        return period_end.strftime("%b %d %Y")
    if period_start.year == period_end.year and period_start.month == period_end.month:
        if period_start.day == 1 and period_end.day == monthrange(period_end.year, period_end.month)[1]:
            return period_start.strftime("%B %Y")
        return f"{period_start.strftime('%b %d')}–{period_end.strftime('%d %Y')}"
    return f"{period_start.strftime('%b %d %Y')}–{period_end.strftime('%b %d %Y')}"


def is_role_allowed_for_bills(current_user) -> bool:
    """Same role gate as work approvals — pm / ops / finance / admin."""
    if not isinstance(current_user, dict):
        return False
    role = str(current_user.get("role", "")).strip().lower()
    return role in {"pm", "ops", "finance", "admin"}

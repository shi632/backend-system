"""Shared helpers for response builders.

These are pure functions used across the per-step builder modules:
no DB access, no I/O.
"""

from typing import Optional

from app.models.model import Employee


def _to_float(v) -> float:
    """Decimal/None-safe float conversion for monetary fields."""
    return float(v) if v is not None else 0.0


def _employee_name(emp: Optional[Employee]) -> Optional[str]:
    if not emp:
        return None
    parts = [emp.first_name, emp.middle_name, emp.last_name]
    return " ".join(p for p in parts if p) or None


def _ref(refs: dict, bucket: str, key) -> Optional[object]:
    """Safe ref-map lookup."""
    if key is None:
        return None
    return refs.get(bucket, {}).get(key)

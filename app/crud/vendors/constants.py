"""
Vendor module constants — vendor type codes.

Vendors store one of the int codes below in `Vendor.vendor_type_id` (single
type per vendor). The codes are the source of truth — labels are for display
only. To add a new type:
  1. Add a new class attribute (next free integer).
  2. Add the matching display label in LABELS.
  No DB migration needed for new codes.
"""

from typing import Optional


class VendorType:
    """Fixed enum of vendor types. Codes match what the API accepts."""

    SERVICE = 1
    TRANSPORTER = 2
    MONTHLY_CAB = 3
    PROCUREMENT = 4
    TIME_ACTIVITY = 5

    LABELS = {
        SERVICE: "Service (Subcontractor)",
        TRANSPORTER: "Transporter",
        MONTHLY_CAB: "Monthly Cab",
        PROCUREMENT: "Procurement (Material)",
        TIME_ACTIVITY: "Time Activity (Resource)",
    }

    NAMES = {
        "SERVICE": SERVICE,
        "TRANSPORTER": TRANSPORTER,
        "MONTHLY_CAB": MONTHLY_CAB,
        "PROCUREMENT": PROCUREMENT,
        "TIME_ACTIVITY": TIME_ACTIVITY,
    }

    @classmethod
    def label(cls, code) -> Optional[str]:
        """Display label for a vendor type code (None if code is None)."""
        if code is None:
            return None
        try:
            return cls.LABELS[int(code)]
        except (KeyError, TypeError, ValueError):
            return "Unknown"

    @classmethod
    def is_valid(cls, code) -> bool:
        if code is None:
            return False
        try:
            return int(code) in cls.LABELS
        except (TypeError, ValueError):
            return False

    @classmethod
    def block(cls, code) -> Optional[dict]:
        """Standardized response block: { code, label }."""
        if code is None:
            return None
        try:
            code_int = int(code)
        except (TypeError, ValueError):
            return None
        if code_int not in cls.LABELS:
            return {"code": code_int, "label": "Unknown"}
        return {"code": code_int, "label": cls.LABELS[code_int]}

    @classmethod
    def resolve_csv(cls, csv_value) -> list:
        """
        Parse a CSV of int codes OR label-style strings into valid int codes.
        Accepts e.g. '1,2', 'Transporter,Monthly Cab', 'transporter'.
        Unknown values are dropped.
        """
        if not csv_value:
            return []
        out = []
        label_to_code_lower = {v.lower(): k for k, v in cls.LABELS.items()}
        name_to_code_lower = {k.lower(): v for k, v in cls.NAMES.items()}
        short_label_to_code = {
            v.split("(")[0].strip().lower(): k for k, v in cls.LABELS.items()
        }
        for part in str(csv_value).split(","):
            token = part.strip()
            if not token:
                continue
            try:
                code = int(token)
                if code in cls.LABELS:
                    out.append(code)
                    continue
            except ValueError:
                pass
            code = label_to_code_lower.get(token.lower())
            if code:
                out.append(code)
                continue
            code = short_label_to_code.get(token.lower())
            if code:
                out.append(code)
                continue
            code = name_to_code_lower.get(token.lower())
            if code:
                out.append(code)
        return out

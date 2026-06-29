"""
Vendor transport trip status constants.

Trips share the same lifecycle codes as vendor work assignments (1..7) and
additionally support DRAFT (0) for the "Save as Draft" flow.

  0 = DRAFT              — saved as a draft (editable, deletable)
  1 = PENDING_ACCEPTANCE — submitted, awaiting acceptance
  2 = IN_PROGRESS        — accepted, ongoing
  3 = READY_TO_SUBMIT    — ended, awaiting submission for L1 review
  4 = L1_REVIEW          — sent to PM for first-level review
  5 = L1_APPROVED        — PM approved, awaiting finance/admin L2 acceptance
  6 = L2_ACCEPTED        — finance/admin accepted (billable)
  7 = BILLED             — included in a generated vendor bill
"""


class VendorTripStatus:
    """Status codes for vendor_transport_trips.status."""

    DRAFT = 0
    PENDING_ACCEPTANCE = 1
    IN_PROGRESS = 2
    READY_TO_SUBMIT = 3
    L1_REVIEW = 4
    L1_APPROVED = 5
    L2_ACCEPTED = 6
    BILLED = 7

    LABELS = {
        DRAFT: "DRAFT",
        PENDING_ACCEPTANCE: "PENDING_ACCEPTANCE",
        IN_PROGRESS: "IN_PROGRESS",
        READY_TO_SUBMIT: "READY_TO_SUBMIT",
        L1_REVIEW: "L1_REVIEW",
        L1_APPROVED: "L1_APPROVED",
        L2_ACCEPTED: "L2_ACCEPTED",
        BILLED: "BILLED",
    }

    @classmethod
    def name(cls, code) -> str:
        """Symbolic name for a status code (e.g. 'L2_ACCEPTED'). 'UNKNOWN' on miss."""
        if code is None:
            return "UNKNOWN"
        try:
            return cls.LABELS[int(code)]
        except (KeyError, TypeError, ValueError):
            return "UNKNOWN"

    @classmethod
    def is_valid(cls, code) -> bool:
        if code is None:
            return False
        try:
            return int(code) in cls.LABELS
        except (TypeError, ValueError):
            return False

    @classmethod
    def codes(cls) -> list:
        """All status codes in numeric order."""
        return sorted(cls.LABELS.keys())


class VehicleType:
    """
    Vehicle classification for vendor trips.

    Stored as the lowercase label string in `vendor_transport_trips.vehicle_type`.
    """

    PRIVATE = "private"
    COMMERCIAL = "commercial"

    LABELS = {
        PRIVATE: "Private",
        COMMERCIAL: "Commercial",
    }

    @classmethod
    def values(cls) -> list:
        return list(cls.LABELS.keys())

    @classmethod
    def normalize(cls, value):
        """
        Accept any case / display form ('Private', 'PRIVATE', 'commercial', etc.)
        and return the canonical lowercase value, or None if blank.
        Raises ValueError for any other token.
        """
        if value is None:
            return None
        token = str(value).strip().lower()
        if not token:
            return None
        if token in cls.LABELS:
            return token
        raise ValueError(
            f"Invalid vehicle_type '{value}'. Allowed: {', '.join(cls.values())}."
        )

    @classmethod
    def label(cls, value) -> str | None:
        if value is None:
            return None
        return cls.LABELS.get(str(value).strip().lower())

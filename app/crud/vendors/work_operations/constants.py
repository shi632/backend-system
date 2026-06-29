"""
Vendor work-assignment status constants.

Vendor work has its own status lifecycle (different from employee work):
  1 = PENDING_ACCEPTANCE — work assigned, vendor hasn't accepted yet
  2 = IN_PROGRESS        — vendor accepted, work ongoing
  3 = READY_TO_SUBMIT    — vendor ended the work, awaiting submission
  4 = L1_REVIEW          — sent to PM for first-level review
  5 = L1_APPROVED        — PM approved, awaiting finance/admin L2 acceptance
  6 = L2_ACCEPTED        — finance/admin accepted (final, ready for billing)
  7 = BILLED             — included in a generated vendor bill (drops out of approvals view)
"""


class VendorWorkStatus:
    """Status codes for vendor_work_assignments.status."""

    PENDING_ACCEPTANCE = 1
    IN_PROGRESS = 2
    READY_TO_SUBMIT = 3
    L1_REVIEW = 4
    L1_APPROVED = 5
    L2_ACCEPTED = 6
    BILLED = 7

    LABELS = {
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

    @classmethod
    def code_from_name(cls, name):
        """Reverse lookup: 'PENDING_ACCEPTANCE' → 1. None on miss."""
        if not name:
            return None
        for code, label in cls.LABELS.items():
            if label == str(name).strip().upper():
                return code
        return None

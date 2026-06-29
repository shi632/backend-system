"""
Constants for WCC (Work Completion Certificate) System
"""


# WCC Status codes
class WCCStatus:
    """Status codes for WCC lifecycle"""
    NOT_READY = 0                    # Work done not yet submitted (default)
    READY_FOR_SUBMISSION = 1         # Work done submitted, ready for WCC submission
    SUBMITTED = 2                    # WCC submitted to client
    ACCEPTED = 3                     # WCC accepted by client
    REJECTED = 4                     # WCC rejected by client
    REJECTED_WITH_AMENDMENT = 5      # WCC rejected but can be amended and resubmitted


# Status labels mapping
WCC_STATUS_LABELS = {
    WCCStatus.NOT_READY: "NOT_READY",
    WCCStatus.READY_FOR_SUBMISSION: "READY_FOR_SUBMISSION",
    WCCStatus.SUBMITTED: "SUBMITTED",
    WCCStatus.ACCEPTED: "ACCEPTED",
    WCCStatus.REJECTED: "REJECTED",
    WCCStatus.REJECTED_WITH_AMENDMENT: "REJECTED_WITH_AMENDMENT",
}


# WCC Event actions
class WCCEventAction:
    """Action types for wcc_events table"""
    CREATED = "CREATED"
    SUBMITTED = "SUBMITTED"
    UPDATED = "UPDATED"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    REJECTED_WITH_AMENDMENT = "REJECTED_WITH_AMENDMENT"
    COMMENT = "COMMENT"


def get_wcc_status_label(status_code: int) -> str:
    """Get WCC status label from code"""
    return WCC_STATUS_LABELS.get(status_code, "UNKNOWN")


def get_wcc_status_code(status_label: str) -> int:
    """Get WCC status code from label string"""
    status_label = status_label.strip().upper()
    return getattr(WCCStatus, status_label, None)

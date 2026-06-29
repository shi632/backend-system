"""
Constants for Work Done Submission System
"""

# Import work assignment statuses from work module
from app.crud.work.helpers import STATUSES as WORK_STATUSES


# Work Done Status - used for both wd_status and submission status
class WorkDoneStatus:
    """Status codes for work done submission lifecycle"""
    NOT_ADDED = 0  # Work assignment not added to submission page
    IN_DRAFT = 1   # Added to submission page / Submission in draft (editable)
    SUBMITTED = 2  # Final submission (frozen)
    REVERTED = 3   # Admin action to reopen


# Work Done Submission Event actions
class EventAction:
    """Action types for work_done_submission_events"""
    CREATED = "CREATED"
    SUBMITTED = "SUBMITTED"
    REVERTED = "REVERTED"

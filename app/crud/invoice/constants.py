"""Invoice constants."""


class InvoiceStatus:
    """Invoice lifecycle status codes."""
    # 1=SUBMITTED, 2=ACCEPTED, 3=REJECTED, 4=PAID
    SUBMITTED = 1
    ACCEPTED = 2
    REJECTED = 3
    PAID = 4


class InvoiceEventAction:
    """Invoice event action types."""
    CREATED = "CREATED"
    SUBMITTED = "SUBMITTED"
    UPDATED = "UPDATED"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    PAID = "PAID"
    COMMENT = "COMMENT"


INVOICE_STATUS_LABELS = {
    InvoiceStatus.SUBMITTED: "SUBMITTED",
    InvoiceStatus.ACCEPTED: "ACCEPTED",
    InvoiceStatus.REJECTED: "REJECTED",
    InvoiceStatus.PAID: "PAID",
}

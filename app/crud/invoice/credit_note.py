
"""
Credit Note Operations
Create and update credit notes for invoices, with versioning (is_active)
"""

from sqlalchemy.orm import Session
from datetime import datetime, timezone
from app.models.model import CreditNote
from app.schemas.credit_note import CreditNoteCreate, CreditNoteUpdate
from app.utils.response import SuccessResponse, ErrorResponse
from app.utils.utils import generate_random_digit_id



def create_credit_note_entry(db: Session, employees_db:Session, data: CreditNoteCreate, current_user: dict):
    """
    Create a new credit note for an invoice. Deactivates all previous credit notes for the invoice (is_active=0), then creates a new one (is_active=1).
    Args:
        db: SQLAlchemy session
        employees_db: SQLAlchemy session for employees
        data: CreditNoteCreate schema
        current_user: Authenticated user dict
    Returns:
        SuccessResponse or ErrorResponse
    """
    # Validate required fields
    if not data.invoice_id or not data.credit_note or not data.credit_number or not data.credit_date or not data.credit_amount:
        return ErrorResponse(code=400, message="Missing required credit note fields", success=False)
    # Deactivate existing credit notes for this invoice
    db.query(CreditNote).filter(
        CreditNote.invoice_id == data.invoice_id,
        CreditNote.is_active == 1
    )
    db.commit()

    # Create new credit note
    credit_note = CreditNote(
        id=generate_random_digit_id(employees_db),
        invoice_id=data.invoice_id,
        credit_note=data.credit_note,
        credit_number=data.credit_number,
        credit_date=data.credit_date,
        credit_amount=data.credit_amount,
        is_active=1,
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc)
    )
    db.add(credit_note)
    db.commit()
    db.refresh(credit_note)
    return SuccessResponse(code=200, message="Credit note created", data={"credit_note": {
        "id": credit_note.id,
        "invoice_id": credit_note.invoice_id,
        "credit_note": credit_note.credit_note,
        "credit_number": credit_note.credit_number,
        "credit_date": credit_note.credit_date,
        "credit_amount": credit_note.credit_amount,
        "is_active": credit_note.is_active,
        "created_at": credit_note.created_at,
        "updated_at": credit_note.updated_at
    }}, success=True)



"""
Credit Note Operations
Create and update credit notes for invoices, with versioning (is_active)
"""

from sqlalchemy.orm import Session
from datetime import datetime, timezone
from fastapi import HTTPException

from app.models.model import CreditNote
from app.schemas.credit_note import CreditNoteCreate, CreditNoteUpdate


def update_credit_note_entry(db: Session, employees_db: Session, credit_note_id: int, data: CreditNoteUpdate, current_user: dict):
    """
    Update a credit note by deactivating the old one and creating a new record for the invoice. Only one credit note per invoice is active at a time (is_active=1).
    Args:
        db: SQLAlchemy session
        employees_db: SQLAlchemy session for employees
        credit_note_id: ID of the credit note to update
        data: CreditNoteUpdate schema
        current_user: Authenticated user dict
    Returns:
        SuccessResponse or ErrorResponse
    """
    # Find and deactivate the old credit note
    credit_note = db.query(CreditNote).filter(
        CreditNote.id == credit_note_id,
        CreditNote.is_active == 1
    ).first()
    if not credit_note:
        return ErrorResponse(code=404, message="Active credit note not found", success=False)
    credit_note.is_active = 0
    db.commit()

    # Create new credit note with updated fields
    new_credit_note = CreditNote(
        id=generate_random_digit_id(employees_db),
        invoice_id=credit_note.invoice_id,
        credit_note=data.credit_note or credit_note.credit_note,
        credit_number=data.credit_number or credit_note.credit_number,
        credit_date=data.credit_date or credit_note.credit_date,
        credit_amount=data.credit_amount or credit_note.credit_amount,
        is_active=1,
        created_at=credit_note.created_at,
        updated_at=datetime.now(timezone.utc)
    )
    db.add(new_credit_note)
    db.commit()
    db.refresh(new_credit_note)
    return SuccessResponse(code=200, message="Credit note updated", data={"credit_note": {
        "id": new_credit_note.id,
        "invoice_id": new_credit_note.invoice_id,
        "credit_note": new_credit_note.credit_note,
        "credit_number": new_credit_note.credit_number,
        "credit_date": new_credit_note.credit_date,
        "credit_amount": new_credit_note.credit_amount,
        "is_active": new_credit_note.is_active,
        "created_at": new_credit_note.created_at,
        "updated_at": new_credit_note.updated_at
    }}, success=True)


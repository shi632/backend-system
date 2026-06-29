from pydantic import BaseModel, Field
from typing import Optional
from datetime import date

class CreditNoteCreate(BaseModel):
    invoice_id: int
    credit_note: Optional[str] = None
    credit_number: Optional[str] = None
    credit_date: Optional[date] = None
    credit_amount: Optional[float] = None

class CreditNoteUpdate(BaseModel):
    credit_note: Optional[str] = None
    credit_number: Optional[str] = None
    credit_date: Optional[date] = None
    credit_amount: Optional[float] = None

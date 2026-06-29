from datetime import date, datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.schemas.work import CircleResponse, ProjectResponse

# Response schema for claims list
CLAIM_STATUS = {0: "Submitted", 1: "Approved", 2: "Rejected"}


class ClaimListItemResponse(BaseModel):
    id: int
    date: date
    employee: dict
    claim_purpose: str | None = None
    claim_category: str | None = None
    site: dict | None = None
    travelling_from: str | None = None
    travelling_to: str | None = None
    amount_site: float | None = None
    expense: dict | None = None
    remarks: str | None = None
    travelling_with: dict | None = None
    action: str | None = None

    class Config:
        from_attributes = True


class ExpenseTypeInput(BaseModel):
    expense_type: List[str]
    travelling_with: Optional[List[int]] = None
    travelling_from: List[str]
    travelling_to: List[str]
    amount: float
    remarks: Optional[str] = None

    @field_validator("travelling_with", mode="before")
    @classmethod
    def validate_travelling_with(cls, v):

        # Accept None, empty string, single int, or list
        if v is None or (isinstance(v, str) and not v.strip()):
            return []
        if isinstance(v, int):

            return [v]
        if isinstance(v, str):
            # Try to parse comma-separated string or JSON array string
            import json

            try:
                # Try JSON array
                parsed = json.loads(v)

                if isinstance(parsed, list):
                    return parsed
                elif isinstance(parsed, int):
                    return [parsed]
            except Exception:

                # Fallback: comma-separated
                return [int(x) for x in v.split(",") if x.strip().isdigit()]
        if isinstance(v, list):

            return [int(x) for x in v if x is not None]

        raise PydanticCustomError(
            "custom", "travelling_with must be a list of integers."
        )

    @field_validator("expense_type", mode="before")
    @classmethod
    def validate_expense_type(cls, v):
        if v is None or (isinstance(v, str) and not v.strip()):
            raise PydanticCustomError("custom", "expense_type is required.")
        return v

    @field_validator("travelling_from", mode="before")
    @classmethod
    def validate_travelling_from(cls, v):
        if v is None or (isinstance(v, str) and not v.strip()):
            raise PydanticCustomError("custom", "travelling_from is required.")
        return v

    @field_validator("travelling_to", mode="before")
    @classmethod
    def validate_travelling_to(cls, v):
        if v is None or (isinstance(v, str) and not v.strip()):
            raise PydanticCustomError("custom", "travelling_to is required.")
        return v

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, v):
        if v is None or v == "":
            raise PydanticCustomError("custom", "amount is required.")
        try:
            return float(v)
        except Exception:
            raise PydanticCustomError("custom", "amount must be a float value.")

    @field_validator("remarks", mode="before")
    @classmethod
    def validate_remarks(cls, v):
        if v is None or (isinstance(v, str) and not v.strip()):
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "remarks must be a string.")
        return v


class ClaimInput(BaseModel):
    date: date
    circle_id: int
    project_id: int
    site_id: int
    expenses: List[ExpenseTypeInput]

    @field_validator("date", mode="before")
    @classmethod
    def validate_date(cls, v):
        if v is None or (isinstance(v, str) and not v.strip()):
            raise PydanticCustomError("custom", "date is required.")
        try:
            # Pydantic will handle conversion, but you can add extra format check if needed
            return date.fromisoformat(v) if isinstance(v, str) else v
        except Exception:
            raise PydanticCustomError("custom", "date must be in YYYY-MM-DD format.")

    @field_validator("circle_id", "project_id", "site_id", mode="before")
    @classmethod
    def validate_ids(cls, v, info):
        if v is None:
            raise PydanticCustomError("custom", f"{info.field_name} is required.")
        if not isinstance(v, int):
            raise PydanticCustomError(
                "custom", f"{info.field_name} must be an integer."
            )
        return v


# Response schemas remain unchanged


class SiteResponse(BaseModel):
    id: int
    site_id: str
    name: str


class ExpenseTypeResponse(BaseModel):
    expense_type: str
    travelling_with: List[Optional[int]]
    travelling_from: Optional[str]
    travelling_to: Optional[str]
    amount: float
    approved_amount: Optional[float]
    remarks: Optional[str]
    filepaths: List[str]
    status: str


class ClaimResponse(BaseModel):
    id: int
    work_progress_id: int
    employee_id: int
    date: date
    circle: Optional[CircleResponse]
    project: Optional[ProjectResponse]
    site: Optional[SiteResponse]
    expenses: List[ExpenseTypeResponse]
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class ClaimApprovalStep(str, Enum):
    PM = "PM"
    HR = "HR"
    OPS = "OPS"
    ADMIN = "ADMIN"
    FINANCE = "FINANCE"


class ClaimApprovalStatus(int, Enum):
    PENDING = 0
    APPROVED = 1
    REJECTED = 2


class ClaimApprovalRequest(BaseModel):
    amount: float
    remarks: Optional[str] = ""

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        if "amount" not in values or values["amount"] is None:
            raise PydanticCustomError("custom", "amount is required")
        if (
            "remarks" in values
            and values["remarks"] is not None
            and not isinstance(values["remarks"], str)
        ):
            raise PydanticCustomError("custom", "remarks must be a string")
        if "remarks" in values and values["remarks"] == "":
            values["remarks"] = None
        return values


class ClaimApprovalResponse(BaseModel):
    id: Optional[int]
    claim_id: int
    step: ClaimApprovalStep
    approver_id: Optional[int]
    status: Optional[ClaimApprovalStatus]
    approved_at: Optional[datetime]
    remarks: Optional[str]


class ClaimApprovalLogResponse(BaseModel):
    step: str
    status: str
    remarks: Optional[str]
    approved_at: Optional[datetime]
    approver_id: Optional[int]


class ClaimExpenseSiteApprovalResponse(BaseModel):
    expense_id: int
    expense_type: str
    amount: float
    remarks: Optional[str]
    pm_approved_amount: Optional[float]
    pm_remarks: Optional[str]
    ops_approved_amount: Optional[float]
    ops_remarks: Optional[str]


class ClaimExpenseApprovalRequest(BaseModel):
    expense_id: int
    amount: float
    remarks: str | None = None


class ClaimBatchApprovalRequest(BaseModel):
    claim_id: int
    expenses: list[ClaimExpenseApprovalRequest]


class ClaimMultiBatchApprovalRequest(BaseModel):
    claims: list[ClaimBatchApprovalRequest]


class ClaimBySiteResponse(BaseModel):
    claim_id: int
    expenses: list[ClaimExpenseSiteApprovalResponse]


class ClaimSummaryResponse(BaseModel):
    claim_id: int
    date: date
    site_id: int | None = None
    site_name: str | None = None
    travelling_from: str | None = None
    travelling_to: str | None = None
    total_amount: float
    status: str

    class Config:
        from_attributes = True


class DisburseAmountRequest(BaseModel):
    amount_disbursed: float
    remarks: str | None = None

    @field_validator("amount_disbursed", mode="before")
    @classmethod
    def validate_amount_disbursed(cls, value, field):
        if value is None:
            raise PydanticCustomError("custom", f"{field.field_name} is required")
        try:
            value = float(value)
        except Exception:
            raise PydanticCustomError("custom", f"{field.field_name} must be a float")
        if value <= 0:
            raise PydanticCustomError(
                "custom", f"{field.field_name} must be greater than 0"
            )
        return value

    @field_validator("remarks", mode="before")
    @classmethod
    def validate_remarks(cls, value, field):
        if value is None:
            return None
        if not isinstance(value, str):
            raise PydanticCustomError("custom", f"{field.field_name} must be a string")
        if not value.strip():
            return None
        return value


def validate_file_id(val):
    if not isinstance(val, str):
        raise PydanticCustomError("custom", "File ID must be a string.")
    if not val or val.strip() == "":
        raise PydanticCustomError("custom", "File ID is required.")
    return val.strip()


def validate_mapped_columns(val):
    if not isinstance(val, dict):
        raise PydanticCustomError("custom", "Mapped columns must be a dictionary.")
    if not val:
        raise PydanticCustomError("custom", "Mapped columns cannot be empty.")
    return val


class BulkDisbursementPreviewRequest(BaseModel):
    file_id: str = Field(...)
    mapped_columns: dict

    @field_validator("file_id", mode="before")
    def validate_file_id(cls, val):
        return validate_file_id(val)

    @field_validator("mapped_columns", mode="before")
    def validate_mapped_columns(cls, val):
        return validate_mapped_columns(val)


class ClaimSiteType(str, Enum):
    SINGLE = "single_site"
    MULTIPLE = "multiple_site"
    GENERAL = "general"


class ClaimExpenseCategory(str, Enum):
    LOCAL = "local"
    OUTSTATION = "outstation"


class AttachmentRef(BaseModel):
    fileKey: str = Field(..., min_length=1)


class TravelCompanionRef(BaseModel):
    id: int
    name: Optional[str] = None


class TravelExpensePayload(BaseModel):
    travel_mode: str
    amount: float
    travelling_with: Optional[List[TravelCompanionRef]] = Field(default_factory=list)
    start_location: Optional[str] = None
    end_location: Optional[str] = None
    attachments: List[AttachmentRef] = Field(default_factory=list)


class DAExpensePayload(BaseModel):
    amount: float
    attachments: List[AttachmentRef] = Field(default_factory=list)


class OtherExpensePayload(BaseModel):
    amount: float
    attachments: List[AttachmentRef] = Field(default_factory=list)


class HotelExpensePayload(BaseModel):
    amount: float
    attachments: List[AttachmentRef] = Field(default_factory=list)


class ExpenseTypePayload(BaseModel):
    travel: List[TravelExpensePayload] = Field(default_factory=list)
    da: List[DAExpensePayload] = Field(default_factory=list)
    hotel: List[HotelExpensePayload] = Field(default_factory=list)
    other: List[OtherExpensePayload] = Field(default_factory=list)


class ClaimSiteSelection(BaseModel):
    id: int
    # For multiple-site claims
    purchase_order_ids: Optional[List[int]] = None
    @field_validator("purchase_order_ids", mode="before")
    @classmethod
    def normalize_purchase_order_ids(cls, v):
        if v is None or (isinstance(v, str) and not v.strip()):
            return []
        if isinstance(v, int):
            return [v]
        if isinstance(v, str):
            import json
            try:
                parsed = json.loads(v)
                if isinstance(parsed, list):
                    return [int(x) for x in parsed if x is not None]
                if isinstance(parsed, int):
                    return [parsed]
            except Exception:
                return [int(x) for x in v.split(",") if x.strip().isdigit()]
        if isinstance(v, list):
            return [int(x) for x in v if x is not None]
        raise PydanticCustomError(
            "custom", "purchase_order_ids must be a list of integers."
        )
    # For single-site claims (disambiguate when multiple WorkSites exist for same date/site)
    work_site_id: Optional[int] = None


class ClaimFormPayload(BaseModel):
    date: date
    type: ClaimSiteType
    purpose: Optional[str] = None
    site_id: List[ClaimSiteSelection]
    project_id: int
    expense_category: ClaimExpenseCategory
    circle_id: int
    expense_type: ExpenseTypePayload
    remarks: Optional[str] = None

    @field_validator("purpose", "remarks", mode="before")
    def normalize_optional_text(cls, value):
        if value is None:
            return None
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("site_id")
    def validate_sites(cls, value, info):
        # Sites are optional for general claims, but required for single/multiple
        return value

    @model_validator(mode="after")
    def validate_type_requirements(cls, values):
        site_count = len(values.site_id)
        
        if values.type == ClaimSiteType.SINGLE:
            if site_count != 1:
                raise PydanticCustomError(
                    "custom", "single_site claims must have exactly one site."
                )
            sel = values.site_id[0]
            if getattr(sel, "work_site_id", None) is None:
                raise PydanticCustomError(
                    "custom", "work_site_id is required for single_site claims."
                )

        elif values.type == ClaimSiteType.MULTIPLE:
            if site_count < 2:
                raise PydanticCustomError(
                    "custom", "multiple_site claims must have at least two sites."
                )
            if not values.purpose or not values.purpose.strip():
                raise PydanticCustomError(
                    "custom", "purpose is required for multiple_site claims."
                )
        
        elif values.type == ClaimSiteType.GENERAL:
            # For general claims, sites are optional and can be multiple
            # No specific validation needed for site count
            pass
        
        else:
            # Validate that site_id is required for non-general claims
            if values.type in [ClaimSiteType.SINGLE, ClaimSiteType.MULTIPLE] and not values.site_id:
                raise PydanticCustomError("custom", "At least one site is required.")
        
        return values

    def referenced_file_keys(self) -> set[str]:
        keys: set[str] = set()
        for travel in self.expense_type.travel:
            keys.update(att.fileKey for att in travel.attachments)
        for da_item in self.expense_type.da:
            keys.update(att.fileKey for att in da_item.attachments)
        for hotel_item in self.expense_type.hotel:
            keys.update(att.fileKey for att in hotel_item.attachments)
        for other_item in self.expense_type.other:
            keys.update(att.fileKey for att in other_item.attachments)
        return keys


class ClaimStatsResponse(BaseModel):
    """
    Response schema for claims statistics.
    """
    total_records: int = Field(..., description="Total number of claims")
    total_amount: float = Field(..., description="Total amount of all claim expenses")
    disbursed_amount: float = Field(..., description="Total disbursed amount")
    pending_amount: float = Field(..., description="Pending amount (total - disbursed)")

    class Config:
        from_attributes = True


class ExpenseStatsResponse(BaseModel):
    """
    Response schema for expense statistics.
    """
    total_claims: int = Field(..., description="Total number of claims")
    total_claimed_amount: float = Field(..., description="Total amount of all expenses")
    approved_by_pm: int = Field(..., description="Number of claims approved by PM")
    pending_review: int = Field(..., description="Number of claims pending PM review")

    class Config:
        from_attributes = True

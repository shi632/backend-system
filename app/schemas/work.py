from datetime import datetime
from enum import Enum
from typing import List, Optional

from pydantic import BaseModel, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.schemas.inventory import ItemUsageInput
from app.utils.response import AddedByResponse
from app.validators.common_validators import PaginationSchema

# Input Schemas


class ActivityInput(BaseModel):
    id: int

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        if "id" not in values or values["id"] is None:
            raise PydanticCustomError("custom", "Activity ID is required")
        if not isinstance(values["id"], int):
            raise PydanticCustomError("custom", "Activity ID must be an integer")
        return values


class TypeInput(BaseModel):
    id: int
    activity: List[ActivityInput]

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        if "id" not in values or values["id"] is None:
            raise PydanticCustomError("custom", "Type ID is required")
        if not isinstance(values["id"], int):
            raise PydanticCustomError("custom", "Type ID must be an integer")
        if (
            "activity" not in values
            or not isinstance(values["activity"], list)
            or not values["activity"]
        ):
            raise PydanticCustomError("custom", "Activity list is required")
        return values


class SiteInput(BaseModel):
    id: int

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        if "id" not in values or values["id"] is None:
            raise PydanticCustomError("custom", "Site ID is required")
        if not isinstance(values["id"], int):
            raise PydanticCustomError("custom", "Site ID must be an integer")
        return values


class MemberInput(BaseModel):
    id: int

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        if "id" not in values or values["id"] is None:
            raise PydanticCustomError("custom", "Member ID is required")
        if not isinstance(values["id"], int) or isinstance(values["id"], bool):
            raise PydanticCustomError("custom", "Member ID must be an integer")
        return values


class EmployeeInput(BaseModel):
    members: List[MemberInput] = Field(
        ...,
        description=(
            "List of employee members. Provide one entry for an individual "
            "assignment, or 2+ entries for a team assignment (all members "
            "share the same site(s), type(s) and activity(ies) and are "
            "grouped under a single server-generated team_id)."
        ),
        examples=[[{"id": 101}], [{"id": 101}, {"id": 102}, {"id": 103}]],
    )
    site: List[SiteInput]
    type: List[TypeInput]

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        members = values.get("members")
        if not isinstance(members, list) or not members:
            raise PydanticCustomError("custom", "Members list is required")
        # Duplicate-id check; type validation is handled by MemberInput
        ids = [m.get("id") if isinstance(m, dict) else getattr(m, "id", None)
               for m in members]
        if any(i is None for i in ids):
            raise PydanticCustomError("custom", "Each member must have an id")
        if len(ids) != len(set(ids)):
            raise PydanticCustomError(
                "custom", "Duplicate employee IDs in members are not allowed"
            )
        if (
            "site" not in values
            or not isinstance(values["site"], list)
            or not values["site"]
        ):
            raise PydanticCustomError("custom", "Site list is required")
        if (
            "type" not in values
            or not isinstance(values["type"], list)
            or not values["type"]
        ):
            raise PydanticCustomError("custom", "Type list is required")
        return values

    @property
    def employee_ids(self) -> List[int]:
        """List of employee IDs in this block."""
        return [m.id for m in self.members]

    @property
    def is_team(self) -> bool:
        """True when this block represents a team assignment (>=2 members)."""
        return len(self.members) >= 2


class AssignWorkRequest(BaseModel):
    po_id: int
    client_id: int
    project_id: int
    circle_id: int
    employee: List[EmployeeInput]

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "po_id": 12,
                    "client_id": 3,
                    "project_id": 7,
                    "circle_id": 4,
                    "employee": [
                        {
                            "members": [{"id": 101}],
                            "site": [{"id": 55}],
                            "type": [
                                {
                                    "id": 9,
                                    "activity": [{"id": 21}, {"id": 22}],
                                }
                            ],
                        },
                        {
                            "members": [
                                {"id": 102},
                                {"id": 103},
                                {"id": 104},
                            ],
                            "site": [{"id": 60}],
                            "type": [
                                {
                                    "id": 9,
                                    "activity": [{"id": 21}],
                                }
                            ],
                        },
                    ],
                }
            ]
        }
    }

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        if "client_id" not in values or values["client_id"] is None:
            raise PydanticCustomError("custom", "Client ID is required")
        if not isinstance(values["client_id"], int):
            raise PydanticCustomError("custom", "Client ID must be an integer")
        if "project_id" not in values or values["project_id"] is None:
            raise PydanticCustomError("custom", "Project ID is required")
        if not isinstance(values["project_id"], int):
            raise PydanticCustomError("custom", "Project ID must be an integer")
        if "circle_id" not in values or values["circle_id"] is None:
            raise PydanticCustomError("custom", "Circle ID is required")
        if not isinstance(values["circle_id"], int):
            raise PydanticCustomError("custom", "Circle ID must be an integer")
        if (
            "employee" not in values
            or not isinstance(values["employee"], list)
            or not values["employee"]
        ):
            raise PydanticCustomError("custom", "Employee list is required")
        if "po_id" not in values or values["po_id"] is None:
            raise PydanticCustomError("custom", "PO ID is required")
        if not isinstance(values["po_id"], int):
            raise PydanticCustomError("custom", "PO ID must be an integer")
        return values


# input schemas for self assignment of work
class SelfAssignRequest(BaseModel):
    po_id: int
    client_id: int
    project_id: int
    circle_id: int
    site: List[SiteInput]
    type: List[TypeInput]


class ActivityResponse(BaseModel):
    id: int
    name: str


class TypeResponse(BaseModel):
    id: int
    name: str
    activity: List[ActivityResponse]


class SiteResponse(BaseModel):
    id: int
    site_id: str
    name: str


class EmployeeResponse(BaseModel):
    id: int
    name: str
    site: List[SiteResponse]
    type: List[TypeResponse]
    status: str
    assigned_by: AddedByResponse
    created_at: datetime


class ClientResponse(BaseModel):
    id: int
    name: str


class ProjectResponse(BaseModel):
    id: int
    name: str


class CircleResponse(BaseModel):
    id: int
    name: str


class AssignWorkResponse(BaseModel):
    id: int
    client: ClientResponse
    project: ProjectResponse
    circle: CircleResponse
    employee: List[EmployeeResponse]


class WorkExitRequest(BaseModel):
    work_site_id: int
    type_id: int
    latitude: float
    longitude: float
    status: int
    remarks: Optional[str] = None

    @field_validator("work_site_id", mode="before")
    @classmethod
    def validate_work_site_id(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "work_site_id is required.")
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "work_site_id must be an integer.")
        return v

    @field_validator("type_id", mode="before")
    @classmethod
    def validate_type_id(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "type_id is required.")
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "type_id must be an integer.")
        return v

    @field_validator("latitude", mode="before")
    @classmethod
    def validate_latitude(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "latitude is required.")
        try:
            lat = float(v)
        except Exception:
            raise PydanticCustomError("custom", "latitude must be a float value.")
        if not (-90 <= lat <= 90):
            raise PydanticCustomError("custom", "latitude must be between -90 and 90.")
        return lat

    @field_validator("longitude", mode="before")
    @classmethod
    def validate_longitude(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "longitude is required.")
        try:
            lon = float(v)
        except Exception:
            raise PydanticCustomError("custom", "longitude must be a float value.")
        if not (-180 <= lon <= 180):
            raise PydanticCustomError(
                "custom", "longitude must be between -180 and 180."
            )
        return lon

    @field_validator("status", mode="before")
    @classmethod
    def validate_status(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "status is required.")
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "status must be an integer.")
        return v

    @field_validator("remarks", mode="before")
    @classmethod
    def validate_remarks(cls, v):
        if not v:
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "remarks must be a string.")
        return v


class WorkApprovalStep(str, Enum):
    PM = "PM"
    OPS = "OPS"
    ADMIN = "ADMIN"


class WorkApprovalStatus(int, Enum):
    PENDING = 0
    APPROVED = 1
    REJECTED = 2


class WorkApprovalRequest(BaseModel):
    work_site_id: int
    type_id: int
    employee_id: int
    status: WorkApprovalStatus
    remarks: Optional[str] = ""

    @field_validator("type_id", mode="before")
    @classmethod
    def validate_type_id(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "type_id is required")
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "type_id must be an integer")
        return v

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        if "work_site_id" not in values or values["work_site_id"] is None:
            raise PydanticCustomError("custom", "work_site_id is required")
        if not isinstance(values["work_site_id"], int):
            raise PydanticCustomError("custom", "work_site_id must be an integer")
        if "employee_id" not in values or values["employee_id"] is None:
            raise PydanticCustomError("custom", "employee_id is required")
        if not isinstance(values["employee_id"], int):
            raise PydanticCustomError("custom", "employee_id must be an integer")
        if "status" not in values or values["status"] is None:
            raise PydanticCustomError("custom", "status is required")
        # Accept both int and enum for status
        if not isinstance(values["status"], (int, WorkApprovalStatus)):
            raise PydanticCustomError(
                "custom", "status must be an integer or enum value"
            )
        if (
            "remarks" in values
            and values["remarks"] is not None
            and not isinstance(values["remarks"], str)
        ):
            raise PydanticCustomError("custom", "remarks must be a string")
        if "remarks" in values and values["remarks"] == "":
            values["remarks"] = None
        return values


class WorkApprovalResponse(BaseModel):
    id: Optional[int]
    work_site_id: int
    type_id: Optional[int]
    employee_id: int
    step: WorkApprovalStep
    approver_id: Optional[int]
    status: Optional[WorkApprovalStatus]
    approved_at: Optional[datetime]
    remarks: Optional[str]


class WorkAssignmentFilters(PaginationSchema):
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    date: Optional[str] = None
    # start_date: Optional[str] = None
    employee_id: Optional[str] = None
    assigned_by: Optional[str] = None
    project_id: Optional[str] = None
    site_id: Optional[str] = None
    type_id: Optional[str] = None
    activity_id: Optional[str] = None
    status: Optional[str] = None
    po_id: Optional[str] = None
    visit_no: Optional[str] = None
    columns: Optional[str] = None
    is_all: Optional[bool] = False
    circle_code: Optional[str] = None
    # --- Added for search filter ---
    search: Optional[str] = None  # Search by employee code, name, project, site, circle


class AssignedWorkSitesFilters(PaginationSchema):
    """Query params for ``GET /work/site/assigned``.

    Mirrors the ``search`` + ``status`` semantics of
    :class:`WorkAssignmentFilters` so callers get the same UX:

    * ``search``  -- case-insensitive partial match against site name
                     and project name (joined through ``work_sites``).
    * ``status``  -- CSV of either numeric ``STATUSES`` codes
                     (e.g. ``"3,5"``) or status names
                     (e.g. ``"WIP,COMPLETED"``). Filters on the rolled-
                     up *site* status surfaced in the response, not the
                     raw per-assignment status, so the chip the user
                     filters by matches the chip they see.
    """

    search: Optional[str] = None
    status: Optional[str] = None



class TypeIdInput(BaseModel):
    id: int
    name: str

    @model_validator(mode="before")
    @classmethod
    def check_required_fields(cls, values):
        if "id" not in values or values["id"] is None:
            raise PydanticCustomError("custom", "Type ID is required")
        if not isinstance(values["id"], int):
            raise PydanticCustomError("custom", "Type ID must be an integer")
        if "name" not in values or values["name"] is None:
            raise PydanticCustomError("custom", "Type name is required")
        if not isinstance(values["name"], str):
            raise PydanticCustomError("custom", "Type name must be a string")
        return values


class WorkReassignRequest(BaseModel):
    old_employee_id: int
    new_employee_id: int
    work_site_id: int
    type_id: List[TypeIdInput]

    @field_validator("old_employee_id", mode="before")
    @classmethod
    def validate_old_employee_id(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "old_employee_id is required.")
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "old_employee_id must be an integer.")
        return v

    @field_validator("new_employee_id", mode="before")
    @classmethod
    def validate_new_employee_id(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "new_employee_id is required.")
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "new_employee_id must be an integer.")
        return v

    @field_validator("work_site_id", mode="before")
    @classmethod
    def validate_work_site_id(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "work_site_id is required.")
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "work_site_id must be an integer.")
        return v

    @field_validator("type_id", mode="before")
    @classmethod
    def validate_type_id(cls, v):
        if v is None or not isinstance(v, list) or not v:
            raise PydanticCustomError("custom", "type_id must be a non-empty list.")
        return v


class WorkCancelRequest(BaseModel):
    employee_id: int
    work_site_id: int
    type_id: List[TypeIdInput]

    @field_validator("employee_id", mode="before")
    @classmethod
    def validate_employee_id(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "employee_id is required.")
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "employee_id must be an integer.")
        return v

    @field_validator("work_site_id", mode="before")
    @classmethod
    def validate_work_site_id(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "work_site_id is required.")
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "work_site_id must be an integer.")
        return v

    @field_validator("type_id", mode="before")
    @classmethod
    def validate_type_id(cls, v):
        if v is None or not isinstance(v, list) or not v:
            raise PydanticCustomError("custom", "type_id must be a non-empty list.")
        return v


class WorkEndTypeInput(BaseModel):
    type_id: int
    status: int
    remarks: Optional[str] = None

    @field_validator("type_id", mode="before")
    @classmethod
    def validate_type_id(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "type_id is required.")
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "type_id must be an integer.")
        return v

    @field_validator("status", mode="before")
    @classmethod
    def validate_status(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "status is required.")
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "status must be an integer.")
        return v

    @field_validator("remarks", mode="before")
    @classmethod
    def validate_remarks(cls, v):
        if not v:
            return None
        if not isinstance(v, str):
            raise PydanticCustomError("custom", "remarks must be a string.")
        return v


class WorkEndRequest(BaseModel):
    work_site_id: int
    latitude: float
    longitude: float
    types: List[WorkEndTypeInput]
    # Items consumed during the work day. Optional — empty list = no
    # inventory used. Validated + recorded inside end_work as OUT movements
    # in inventory_item_movements (project_db). See app.schemas.inventory.
    items_used: Optional[List[ItemUsageInput]] = Field(default_factory=list)

    @field_validator("work_site_id", mode="before")
    @classmethod
    def validate_work_site_id(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "work_site_id is required.")
        if not isinstance(v, int):
            raise PydanticCustomError("custom", "work_site_id must be an integer.")
        return v

    @field_validator("latitude", mode="before")
    @classmethod
    def validate_latitude(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "latitude is required.")
        try:
            lat = float(v)
        except Exception:
            raise PydanticCustomError("custom", "latitude must be a float value.")
        if not (-90 <= lat <= 90):
            raise PydanticCustomError("custom", "latitude must be between -90 and 90.")
        return lat

    @field_validator("longitude", mode="before")
    @classmethod
    def validate_longitude(cls, v):
        if v is None:
            raise PydanticCustomError("custom", "longitude is required.")
        try:
            lon = float(v)
        except Exception:
            raise PydanticCustomError("custom", "longitude must be a float value.")
        if not (-180 <= lon <= 180):
            raise PydanticCustomError(
                "custom", "longitude must be between -180 and 180."
            )
        return lon

    @field_validator("types", mode="before")
    @classmethod
    def validate_types(cls, v):
        if v is None or not isinstance(v, list) or not v:
            raise PydanticCustomError("custom", "types must be a non-empty list.")
        return v

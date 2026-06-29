# Minimal filter for client project listing
from datetime import datetime
from typing import Optional
from pydantic import BaseModel


from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError

from app.schemas.client import ClientResponse
from app.schemas.sites import SiteResponse
from app.utils.utils import normalize_string
from app.validators.common_validators import PaginationSchema


class ProjectActivityIn(BaseModel):
    name: str


class ProjectTypeIn(BaseModel):
    name: str
    activity: List[ProjectActivityIn]


class ProjectCircleIn(BaseModel):
    id: int


class ProjectCreate(BaseModel):
    client_id: int
    name: str
    circle: List[ProjectCircleIn]

    @field_validator("name", mode="before")
    @classmethod
    def name_is_required(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Name must be a string")
        if not val or not val.strip():
            raise PydanticCustomError("custom", "Name is required")
        return normalize_string(val)

    @field_validator("client_id", mode="before")
    @classmethod
    def client_id_is_required(cls, val):
        if not isinstance(val, int):
            raise PydanticCustomError("custom", "Client ID must be an integer")
        return val

    @field_validator("circle", mode="before")
    @classmethod
    def circle_is_required(cls, val):
        if not isinstance(val, list):
            raise PydanticCustomError("custom", "Circle must be a list")
        if not val:
            raise PydanticCustomError("custom", "Circle is required")

        # Validate each circle entry
        for circle in val:
            if not isinstance(circle, dict):
                raise PydanticCustomError(
                    "custom", "Each circle must be a valid object"
                )
            if "id" not in circle:
                raise PydanticCustomError(
                    "custom", "Each circle must have an 'id' attribute"
                )
            if not isinstance(circle["id"], int):
                raise PydanticCustomError("custom", "Circle ID must be an integer")
        return val


# @field_validator("type", mode="before")
# @classmethod
# def type_is_optional_and_valid(cls, val):
#     if not val:
#         return None
#     if not isinstance(val, list):
#         raise PydanticCustomError("custom", "Type must be a list")
#     # Validate each type entry
#     for project_type in val:
#         if not isinstance(project_type, dict):
#             raise PydanticCustomError("custom", "Each type must be a valid object")
#         if "name" not in project_type:
#             raise PydanticCustomError(
#                 "custom", "Each type must have a 'name' attribute"
#             )
#         if not isinstance(project_type["name"], str):
#             raise PydanticCustomError("custom", "Type name must be a string")
#         if not project_type["name"].strip():
#             raise PydanticCustomError("custom", "Type name is required")
#         # Check if 'activity' attribute exists and is a list
#         if "activity" not in project_type:
#             raise PydanticCustomError(
#                 "custom", "Each type must have an 'activity' attribute"
#             )
#         if not isinstance(project_type["activity"], list):
#             raise PydanticCustomError("custom", "Type activity must be a list")
#         for activity in project_type["activity"]:
#             if not isinstance(activity, dict):
#                 raise PydanticCustomError(
#                     "custom", "Each activity must be a valid object"
#                 )
#             if "name" not in activity:
#                 raise PydanticCustomError(
#                     "custom", "Each activity must have a 'name' attribute"
#                 )
#             if not isinstance(activity["name"], str):
#                 raise PydanticCustomError(
#                     "custom", "Activity name must be a string"
#                 )
#             if not activity["name"].strip():
#                 raise PydanticCustomError("custom", "Activity name is required")
#     return val


# class ActivityUpdate(BaseModel):
#     id: int  # Now compulsory


# class TypeUpdate(BaseModel):
#     id: int  # Now compulsory
#     activity: List[ActivityUpdate]

class UtilsFilter(BaseModel):
    is_active: Optional[int] = None
    search: Optional[str] = None



class CircleUpdate(BaseModel):
    id: int


class ProjectUpdate(BaseModel):
    client_id: int
    name: str
    circle: List[CircleUpdate]

    @field_validator("name", mode="before")
    @classmethod
    def name_is_required(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Name must be a string")
        if not val or not val.strip():
            raise PydanticCustomError("custom", "Name is required")
        return val

    @field_validator("client_id", mode="before")
    @classmethod
    def client_id_is_required(cls, val):
        if not isinstance(val, int):
            raise PydanticCustomError("custom", "Client ID must be an integer")
        return val

    @field_validator("circle", mode="before")
    @classmethod
    def circle_is_required(cls, val):
        if not isinstance(val, list):
            raise PydanticCustomError("custom", "Circle must be a list")
        if not val:
            raise PydanticCustomError("custom", "Circle is required")
        for circle in val:
            if not isinstance(circle, dict):
                raise PydanticCustomError(
                    "custom", "Each circle must be a valid object"
                )
            if "id" not in circle:
                raise PydanticCustomError(
                    "custom", "Each circle must have an 'id' attribute"
                )
            if not isinstance(circle["id"], int):
                raise PydanticCustomError("custom", "Circle ID must be an integer")
        return val


# @field_validator("type", mode="before")
# @classmethod
# def type_is_required_and_valid(cls, val):
#     if val is None:
#         return []
#     if not isinstance(val, list):
#         raise PydanticCustomError("custom", "Type must be a list")
#     for project_type in val:
#         if not isinstance(project_type, dict):
#             raise PydanticCustomError("custom", "Each type must be a valid object")
#         if "id" not in project_type or project_type["id"] is None:
#             raise PydanticCustomError(
#                 "custom", "Each type must have an 'id' attribute for update"
#             )
#         if not isinstance(project_type["id"], int):
#             raise PydanticCustomError("custom", "Type ID must be an integer")
#         if "activity" not in project_type:
#             raise PydanticCustomError(
#                 "custom", "Each type must have an 'activity' attribute"
#             )
#         if not isinstance(project_type["activity"], list):
#             raise PydanticCustomError("custom", "Type activity must be a list")
#         if not project_type["activity"]:
#             continue  # Allow empty activity list, do not return or error
#         for activity in project_type["activity"]:
#             if not isinstance(activity, dict):
#                 raise PydanticCustomError(
#                     "custom", "Each activity must be a valid object"
#                 )
#             if "id" not in activity or activity["id"] is None:
#                 raise PydanticCustomError(
#                     "custom", "Each activity must have an 'id' attribute for update"
#                 )
#             if not isinstance(activity["id"], int):
#                 raise PydanticCustomError(
#                     "custom", "Activity ID must be an integer"
#                 )
#     return val


class ProjectActivityOut(BaseModel):
    id: int
    name: str


class ProjectTypeOut(BaseModel):
    id: int
    name: str
    activity: List[ProjectActivityOut]


class ProjectCircleOut(BaseModel):
    id: int
    code: str
    name: str


class AddedByDetails(BaseModel):
    id: int
    name: str


# class ClientDetails(BaseModel):
#     id: int
#     name: str
#     display_name: str


class SiteDetails(BaseModel):
    id: int
    site_id: str
    site_name: str


class ProjectResponse(BaseModel):
    id: int
    name: str
    client: Optional[ClientResponse] = None  # Added client details
    circle: Optional[List[ProjectCircleOut]] = None
    is_active: Optional[int] = None
    site: Optional[List[SiteResponse]] = None  # Added site details
    created_by: Optional[AddedByDetails] = None
    created_at: Optional[datetime] = None
    zoho_tag_option_id: Optional[str] = None
    zoho_synced_at: Optional[datetime] = None

    class Config:
        from_attributes = True


class ProjectFilters(PaginationSchema):
    is_active: Optional[int] = None
    project_name: Optional[str] = None
    client_id: Optional[str] = None
    circle_id: Optional[str] = None
    search: Optional[str] = None
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    columns: Optional[str] = None
    is_all: Optional[bool] = False
    is_pending: Optional[bool] = Field(
        default=None,
        description=(
            "Filter by client assignment status. "
            "true → only Zoho-imported projects awaiting client assignment (client_id IS NULL). "
            "false → only projects with a client assigned. "
            "Omit for both."
        ),
    )


class ProjectSyncRequest(BaseModel):
    """Body for POST /project/sync/zoho."""

    sync_type: Literal["full", "incremental"] = Field(
        default="full",
        description=(
            "full = fetch all + soft-delete linked rows missing in Zoho; "
            "incremental = skip soft-delete pass."
        ),
    )


class AssignClientToProject(BaseModel):
    """Body for POST /project/{id}/assign-client."""

    client_id: int = Field(
        ..., description="Target client_id to link this Zoho-imported project to."
    )

    @field_validator("client_id", mode="before")
    @classmethod
    def check_client_id(cls, val):
        if val is None:
            raise PydanticCustomError("custom", "client_id is required.")
        if not isinstance(val, int):
            raise PydanticCustomError("custom", "client_id must be an integer.")
        return val


class AssignCirclesToProject(BaseModel):
    """
    Body for POST /project/{id}/assign-circles.

    Replace-set semantics: the project's active circle list becomes EXACTLY
    what's sent. Circles in `circle_ids` that aren't currently assigned are
    inserted/reactivated; currently-active circles missing from the list
    are soft-deactivated.
    """

    circle_ids: List[int] = Field(
        ...,
        min_length=1,
        description="Non-empty list of circle ids to assign to the project.",
    )

    @field_validator("circle_ids", mode="before")
    @classmethod
    def check_circle_ids(cls, val):
        if val is None:
            raise PydanticCustomError("custom", "circle_ids is required.")
        if not isinstance(val, list):
            raise PydanticCustomError("custom", "circle_ids must be a list.")
        if len(val) == 0:
            raise PydanticCustomError(
                "custom", "circle_ids must contain at least one circle_id."
            )
        for cid in val:
            if not isinstance(cid, int):
                raise PydanticCustomError(
                    "custom", "Each circle_id must be an integer."
                )
        return val

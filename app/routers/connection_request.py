from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.crud.connection_request import (
    create_connection_request,
    get_connection_requests,
)
from app.database.sqlalchemy_models import get_projects_db
from app.schemas.connection_request import (
    ConnectionRequestCreate,
    ConnectionRequestFilters,
)
from app.utils.authentication import get_current_user
from app.utils.rate_limit import limiter
from app.utils.response import ResponseModel

router = APIRouter()


@router.post(
    "/request",
    response_model=ResponseModel,
    summary="Submit a connection / book-a-demo request",
)
@limiter.limit("5/hour;20/day")
def submit_connection_request(
    request: Request,
    payload: ConnectionRequestCreate,
    db: Session = Depends(get_projects_db),
):
    """Public endpoint - no authentication required.

    Stores a lead from the marketing site (contact / book-a-demo form).
    Rate-limited per client IP to deter spam / abuse.
    """
    return create_connection_request(db=db, payload=payload)


@router.get(
    "/requests",
    response_model=ResponseModel,
    summary="List submitted connection requests (auth required)",
)
def list_connection_requests(
    filters: ConnectionRequestFilters = Depends(),
    db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
):
    """Authenticated endpoint. Returns paginated connection-request leads."""
    if not current_user.data:
        return current_user
    return get_connection_requests(db=db, filters=filters.model_dump())

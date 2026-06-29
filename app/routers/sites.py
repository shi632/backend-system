from fastapi import APIRouter, Depends, File, Query, UploadFile
from sqlalchemy.orm import Session

from app.crud.bulk_site_upload import (
    get_bulk_upload_columns,
    import_bulk_sites,
    preview_bulk_sites,
    validate_site_uploaded_file,
)
from app.crud.sites import (
    create_site,
    delete_site,
    get_all_sites,
    get_site_by_id,
    get_sites_by_circle_id,
    get_sites_by_project_id,
    update_site,
)
from app.database.sqlalchemy_models import (
    get_attendance_db,
    get_employees_db,
    get_projects_db,
)
from app.schemas.sites import (
    SiteBulkImport,
    SiteBulkPreview,
    SiteCreate,
    SiteFilters,
    SiteUpdate
    
)
from app.schemas.projects import UtilsFilter
from app.utils.authentication import get_current_user
from app.utils.permissions import require_permission
from app.utils.response import SuccessResponse

router = APIRouter()


@router.get("/all", response_model=SuccessResponse)
def get_all_sites_route(
    filters: SiteFilters = Depends(),
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("site", "view")),
):
    if not current_user.data:
        return current_user
    return get_all_sites(
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        filters=filters.dict(),
    )


@router.get("/{id:int}", response_model=SuccessResponse)
def get_site_by_id_route(
    id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("site", "view")),
):
    if not current_user.data:
        return current_user
    return get_site_by_id(
        db=db, employees_db=employees_db, current_user=current_user.data, site_id=id
    )


@router.post("/create", response_model=SuccessResponse)
def create_site_route(
    payload: SiteCreate,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("site", "create")),
):
    if not current_user.data:
        return current_user
    return create_site(
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.put("/{id:int}", response_model=SuccessResponse)
def update_site_route(
    id: int,
    payload: SiteUpdate,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("site", "edit")),
):
    if not current_user.data:
        return current_user
    return update_site(
        site_id=id,
        payload=payload,
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
    )


@router.delete("/{id:int}", response_model=SuccessResponse)
def delete_site_route(
    id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("site", "delete")),
):
    if not current_user.data:
        return current_user
    return delete_site(
        db=db,
        employees_db=employees_db,
        attendance_db=attendance_db,
        current_user=current_user.data,
        site_id=id,
    )


@router.get("/circle/{circle_id:int}", response_model=SuccessResponse)
def get_sites_by_circle_id_route(
    circle_id: int,
    db: Session = Depends(get_projects_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("site", "view")),
):
    if not current_user.data:
        return current_user

    return get_sites_by_circle_id(
        db=db, current_user=current_user.data, circle_id=circle_id
    )


@router.get("/project/{project_id:int}", response_model=SuccessResponse)
def get_sites_by_project_id_route(
    project_id: int,
    db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    attendance_db: Session = Depends(get_attendance_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("site", "view")),
    filters:UtilsFilter = Depends(),
):
    if not current_user.data:
        return current_user

    return get_sites_by_project_id(
        db=db,
        employees_db=employees_db,
        current_user=current_user.data,
        project_id=project_id,
        attendance_db=attendance_db,
        filters=filters,
    )



@router.get("/bulk-upload/template")
def bulk_upload_columns(
    permission: None = Depends(require_permission("site", "create")),
):
    """
    API to get all columns for site bulk upload.
    """
    return get_bulk_upload_columns()


@router.post("/bulk/upload", response_model=SuccessResponse)
async def bulk_validate_sites_file(
    file: UploadFile = File(...),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("site", "create")),
):
    """
    Step 1: Receive file, store it temporarily, and return columns for mapping.
    """
    if not current_user.data:
        return current_user

    return await validate_site_uploaded_file(file=file, current_user=current_user.data)


@router.post("/bulk/preview", response_model=SuccessResponse)
async def bulk_preview_sites(
    payload: SiteBulkPreview,
    current_user: dict = Depends(get_current_user),
    project_db: Session = Depends(get_projects_db),
    permission: None = Depends(require_permission("site", "create")),
):
    """
    Step 1: Receive file, store it temporarily, and return columns for mapping.
    """
    if not current_user.data:
        return current_user

    return await preview_bulk_sites(
        payload=payload, project_db=project_db, current_user=current_user.data
    )


@router.post("/bulk/import")
async def import_bulk_sites_api(
    payload: SiteBulkImport,
    project_db: Session = Depends(get_projects_db),
    employees_db: Session = Depends(get_employees_db),
    current_user: dict = Depends(get_current_user),
    permission: None = Depends(require_permission("site", "create")),
):
    """
    Step 3: Import the validated and previewed bulk sites into the database.
    """
    if not current_user.data:
        return current_user

    return await import_bulk_sites(
        payload=payload,
        project_db=project_db,
        employees_db=employees_db,
        current_user=current_user.data,
    )

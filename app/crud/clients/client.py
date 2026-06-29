from sqlalchemy import Date, cast, func
from sqlalchemy.orm import Session

from app.models.model import Client, Employee, Project
from app.schemas.client import ClientCreate, ClientResponse
from app.utils.response import AddedByResponse, ErrorResponse, SuccessResponse
from app.utils.utils import csv_filter, generate_random_digit_id, search_filter


def get_all_clients(
    *,
    db: Session,
    employees_db: Session,
    current_user,
    filters: dict,
):
    # Extract all parameters from query_params (from ClientFilters.dict())
    is_active = filters.get("is_active")
    company_name = filters.get("company_name")
    display_name = filters.get("display_name")
    gst_number = filters.get("gst_number")
    state = filters.get("state")
    search = filters.get("search")
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    columns = filters.get("columns")
    page = filters.get("page")
    page_size = filters.get("page_size")
    is_all = filters.get("is_all", False)

    client_query = db.query(Client)
    if is_active is not None:
        client_query = client_query.filter(Client.is_active == is_active)
    client_query = csv_filter(
        client_query, Client.company_name, company_name, func_lower=True
    )
    client_query = csv_filter(
        client_query, Client.display_name, display_name, func_lower=True
    )
    client_query = csv_filter(client_query, Client.gst_number, gst_number)
    client_query = csv_filter(client_query, Client.state, state, func_lower=True)
    # --- Search filter (partial match across multiple fields) ---
    client_query = search_filter(client_query, search, Client.company_name, Client.display_name, Client.gst_number)
    if from_date and to_date:
        client_query = client_query.filter(cast(Client.created_at, Date) >= from_date)
        client_query = client_query.filter(cast(Client.created_at, Date) <= to_date)
    total_count = db.query(Client).count()
    total_records = client_query.count()

    if (from_date and not to_date) or (to_date and not from_date):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
            success=False,
        )

    # --- Pagination logic with is_all ---
    if is_all:
        clients = client_query.order_by(Client.created_at.desc()).all()
        total_pages = 1
        page = 1
        page_size = len(clients)
    else:
        total_pages = (total_records + page_size - 1) // page_size
        offset = (page - 1) * page_size
        clients = (
            client_query.order_by(Client.created_at.desc())
            .offset(offset)
            .limit(page_size)
            .all()
        )

    # Manual join: fetch all added_by IDs, then fetch employees in one query
    added_by_ids = list({c.added_by for c in clients})
    employees_map = {}
    if added_by_ids:
        employees = (
            employees_db.query(Employee.employee_id, Employee.short_name)
            .filter(Employee.employee_id.in_(added_by_ids))
            .all()
        )
        employees_map = {e.employee_id: e.short_name for e in employees}

    # Define allowed columns and their mapping to response fields
    allowed_columns = {
        "id": "id",
        "company_name": "company_name",
        "display_name": "display_name",
        "gst_number": "gst_number",
        "place_of_supply": "state",
        "is_active": "is_active",
        "added_by": "added_by",
        # add more if needed
    }

    columns_list = [
        "company_name",
        "display_name",
        "gst_number",
        "place_of_supply",
        "added_by",
    ]
    total_columns = len(columns_list)
    default_columns = ["company_name", "display_name", "gst_number", "place_of_supply"]

    columns_param = columns
    if columns_param:
        requested_columns = [
            col.strip() for col in columns_param.split(",") if col.strip()
        ]
        if "id" not in requested_columns:
            requested_columns.insert(0, "id")
        if "is_active" not in requested_columns:
            requested_columns.append("is_active")
    else:
        requested_columns = None

    if requested_columns:
        user_requested = [
            col for col in requested_columns if col not in ("id", "is_active")
        ]
        invalid_columns = [col for col in user_requested if col not in allowed_columns]
        if invalid_columns:
            return ErrorResponse(
                code=400,
                message=f"Invalid columns requested: {', '.join(invalid_columns)}",
                success=False,
            )

    response = []
    if requested_columns:
        for client in clients:
            client_data = {
                "id": client.id,
                "company_name": client.company_name,
                "display_name": client.display_name,
                "gst_number": client.gst_number,
                "place_of_supply": client.state,
                "is_active": client.is_active,
                "added_by": {
                    "id": client.added_by,
                    "name": employees_map.get(client.added_by),
                },
            }
            filtered_data = {}
            for col in requested_columns:
                if col == "id":
                    filtered_data["id"] = client.id
                elif col == "is_active":
                    filtered_data["is_active"] = client.is_active
                elif col in allowed_columns:
                    filtered_data[col] = client_data.get(col)
            response.append(filtered_data)
    else:
        for client in clients:
            response.append(
                ClientResponse.model_validate(
                    {
                        **client.__dict__,
                        "added_by": AddedByResponse(
                            id=client.added_by, name=employees_map.get(client.added_by)
                        ),
                    }
                )
            )

    return SuccessResponse(
        code=200,
        message="Clients fetched successfully.",
        data={
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "total_records": len(response),
            "total_pages": total_pages,
            "columns": columns_list,
            "total_columns": total_columns,
            "default_columns": default_columns,
            "clients": response,
        },
        success=True,
    )


def get_client_by_id(
    *, db: Session, employees_db: Session, current_user, client_id: int
):
    client = db.query(Client).filter(Client.id == client_id).first()
    if not client:
        return ErrorResponse(
            code=404,
            message="Client not found.",
            success=False,
        )
    # Manual join for added_by
    employee = (
        employees_db.query(Employee.employee_id, Employee.short_name)
        .filter(Employee.employee_id == client.added_by)
        .first()
    )
    added_by = AddedByResponse(
        id=client.added_by, name=employee.short_name if employee else None
    )
    response = ClientResponse.model_validate({**client.__dict__, "added_by": added_by})
    return SuccessResponse(
        code=200,
        message="Client fetched successfully.",
        data=response,
        success=True,
    )


def create_client(
    *, payload: ClientCreate, db: Session, employees_db: Session, current_user
):
    existing_client = (
        db.query(Client)
        .filter(
            (func.lower(Client.gst_number) == payload.gst_number.lower())
            | (func.lower(Client.company_name) == payload.company_name.lower()),
            Client.is_active == 1,
        )
        .first()
    )
    if existing_client:
        if existing_client.company_name.lower() == payload.company_name.lower():
            return ErrorResponse(
                code=400,
                message="Client with the same company name already exists.",
                success=False,
            )
        if existing_client.gst_number.lower() == payload.gst_number.lower():
            return ErrorResponse(
                code=400,
                message="Client with the same GST number already exists.",
                success=False,
            )
    client_id = generate_random_digit_id(employees_db)
    new_client = Client(
        id=client_id,
        company_name=payload.company_name,
        display_name=payload.display_name,
        gst_number=payload.gst_number,
        state=payload.state,
        address=payload.address,
        alternate_address=payload.alternate_address,
        is_active=1,
        added_by=current_user["employee_id"],
    )
    db.add(new_client)
    db.commit()
    db.refresh(new_client)
    # Manual join for added_by
    employee = (
        employees_db.query(Employee.employee_id, Employee.short_name)
        .filter(Employee.employee_id == new_client.added_by)
        .first()
    )
    added_by = AddedByResponse(
        id=new_client.added_by, name=employee.short_name if employee else None
    )
    response = ClientResponse.model_validate(
        {**new_client.__dict__, "added_by": added_by}
    )
    return SuccessResponse(
        code=201,
        message="Client created successfully.",
        data=response,
        success=True,
    )


def update_client(
    *,
    payload: ClientCreate,
    db: Session,
    employees_db: Session,
    current_user,
    client_id: int,
):
    client = (
        db.query(Client).filter(Client.id == client_id, Client.is_active == 1).first()
    )
    if not client:
        return ErrorResponse(
            code=404,
            message="Client not found.",
            success=False,
        )
    if client.zoho_contact_id:
        return ErrorResponse(
            code=400,
            message="This client is linked to Zoho. Edit it in Zoho Books and run sync to update here.",
            success=False,
        )
    existing_client = (
        db.query(Client)
        .filter(
            (func.lower(Client.gst_number) == payload.gst_number.lower())
            | (func.lower(Client.company_name) == payload.company_name.lower()),
            Client.id != client_id,
            Client.is_active == 1,
        )
        .first()
    )
    if existing_client:
        if existing_client.company_name.lower() == payload.company_name.lower():
            return ErrorResponse(
                code=400,
                message="Another client with the same company name already exists.",
                success=False,
            )
        if existing_client.gst_number.lower() == payload.gst_number.lower():
            return ErrorResponse(
                code=400,
                message="Another client with the same GST number already exists.",
                success=False,
            )
    if (
        client.company_name == payload.company_name
        and client.display_name == payload.display_name
        and client.gst_number == payload.gst_number
        and client.state == payload.state
        and client.address == payload.address
        and client.alternate_address == payload.alternate_address
    ):
        return ErrorResponse(
            code=400,
            message="No changes detected.",
            success=False,
        )
    client.company_name = payload.company_name
    client.display_name = payload.display_name
    client.gst_number = payload.gst_number
    client.state = payload.state
    client.address = payload.address
    client.alternate_address = payload.alternate_address
    db.commit()
    db.refresh(client)
    # Manual join for added_by
    employee = (
        employees_db.query(Employee.employee_id, Employee.short_name)
        .filter(Employee.employee_id == client.added_by)
        .first()
    )
    added_by = AddedByResponse(
        id=client.added_by, name=employee.short_name if employee else None
    )
    response = ClientResponse.model_validate({**client.__dict__, "added_by": added_by})
    return SuccessResponse(
        code=200,
        message="Client updated successfully.",
        data=response,
        success=True,
    )


def delete_client(*, db: Session, employees_db: Session, current_user, client_id: int):
    client = (
        db.query(Client).filter(Client.id == client_id, Client.is_active == 1).first()
    )
    if not client:
        return ErrorResponse(
            code=404,
            message="Client not found.",
            success=False,
        )
    if client.zoho_contact_id:
        return ErrorResponse(
            code=400,
            message="This client is linked to Zoho. Delete it in Zoho Books and run sync to soft-delete here.",
            success=False,
        )
    # Check if client is associated with any active project (code style updated)
    associated_project = (
        db.query(Project)
        .filter(Project.client_id == client_id, Project.is_active == 1)
        .first()
    )
    if associated_project:
        return ErrorResponse(
            code=400,
            message="Client cannot be deleted as it is associated with one or more active projects.",
            success=False,
        )
    client.is_active = 0
    db.commit()
    db.refresh(client)
    # Manual join for added_by
    employee = (
        employees_db.query(Employee.employee_id, Employee.short_name)
        .filter(Employee.employee_id == client.added_by)
        .first()
    )
    added_by = AddedByResponse(
        id=client.added_by, name=employee.short_name if employee else None
    )
    response = ClientResponse.model_validate({**client.__dict__, "added_by": added_by})
    return SuccessResponse(
        code=200,
        message="Client deleted successfully.",
        data=response,
        success=True,
    )

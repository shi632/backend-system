from datetime import datetime

from sqlalchemy import Date
from sqlalchemy.orm import Session
from sqlalchemy.sql import cast

from app.models.model import (
    Circle,
    ClaimExpense,
    Claims,
    Disbursement,
    Employee,
    EmployeeJobDetail,
)
from app.schemas.claims import DisburseAmountRequest
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import get_date_range_from_filter, search_filter


def get_disbursement_list(
    *,
    filters: dict = None,
    reimbursement_db: Session,
    employees_db: Session,
    projects_db: Session,
    page: int = 1,
    page_size: int = 10,
    is_export: bool = False,  # New parameter
):
    filters = filters or {}
    is_export = filters.get("is_export", is_export)
    # Date filter logic
    date_filter = filters.get("date_filter")
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    date_val = filters.get("date")
    if date_filter:
        from_date, to_date = get_date_range_from_filter(date_filter)
    # Query Claims with only date filters
    query = reimbursement_db.query(Claims)
    if date_val:
        query = query.filter(cast(Claims.created_at, Date) == date_val)
    elif from_date and to_date:
        query = query.filter(
            cast(Claims.created_at, Date) >= from_date,
            cast(Claims.created_at, Date) <= to_date,
        )

    # Search: employee name (short_name / code / first_name / last_name) + claim_unique_id
    search = filters.get("search")
    if search:
        from sqlalchemy import or_ as _or

        emp_search_query = employees_db.query(Employee.employee_id)
        emp_search_query = search_filter(
            emp_search_query,
            search,
            Employee.short_name,
            Employee.employee_code,
            Employee.first_name,
            Employee.last_name,
        )
        matching_employee_ids = [row.employee_id for row in emp_search_query.all()]

        search_term = f"%{search}%"
        if matching_employee_ids:
            query = query.filter(
                _or(
                    Claims.claim_unique_id.ilike(search_term),
                    Claims.employee_id.in_(matching_employee_ids),
                )
            )
        else:
            query = query.filter(Claims.claim_unique_id.ilike(search_term))

    query = query.order_by(Claims.created_at.desc())
    total_records = query.count()
    if is_export:
        claims = query.all()
        page = 1
        page_size = total_records
        total_pages = 1
    else:
        claims = query.offset((page - 1) * page_size).limit(page_size).all()
        total_pages = (total_records + page_size - 1) // page_size
    claim_ids = [c.id for c in claims]

    # Get all employees, job details, circles
    employee_ids = [c.employee_id for c in claims]
    employees = {
        e.employee_id: e
        for e in employees_db.query(Employee)
        .filter(Employee.employee_id.in_(employee_ids))
        .all()
    }
    # Join Employee and EmployeeJobDetail for all employees in claims
    job_details_list = (
        employees_db.query(EmployeeJobDetail, Employee)
        .join(Employee, EmployeeJobDetail.employee_id == Employee.employee_id)
        .filter(EmployeeJobDetail.employee_id.in_(employee_ids))
        .all()
    )
    job_details = {j.employee_id: j for j, _ in job_details_list}
    # Fetch all reporting managers for these job details
    reporting_manager_ids = [
        j.reporting_manager for j, _ in job_details_list if j.reporting_manager
    ]
    reporting_managers = {
        e.employee_id: e
        for e in employees_db.query(Employee)
        .filter(Employee.employee_id.in_(reporting_manager_ids))
        .all()
    }
    circle_ids = [j.circle_id for j, _ in job_details_list]
    circles = {
        c.id: c
        for c in projects_db.query(Circle).filter(Circle.id.in_(circle_ids)).all()
    }
    # Get all claim expenses for these claims
    all_expenses = (
        reimbursement_db.query(ClaimExpense)
        .filter(ClaimExpense.claim_id.in_(claim_ids))
        .all()
    )
    expenses_by_claim = {}
    for exp in all_expenses:
        expenses_by_claim.setdefault(exp.claim_id, []).append(exp)
    # Get all disbursements for these claims for payment history
    all_disbursements = (
        reimbursement_db.query(Disbursement)
        .filter(Disbursement.claim_id.in_(claim_ids))
        .order_by(Disbursement.disbursed_at.asc())
        .all()
    )
    disbursements_by_claim = {}
    for d in all_disbursements:
        disbursements_by_claim.setdefault(d.claim_id, []).append(d)
    result = []
    for claim in claims:
        emp = employees.get(claim.employee_id)
        job = job_details.get(claim.employee_id)
        circle = circles.get(job.circle_id) if job else None
        reporting_manager = (
            reporting_managers.get(job.reporting_manager)
            if job and job.reporting_manager
            else None
        )
        total_amount = sum(
            exp.amount_of_expense for exp in expenses_by_claim.get(claim.id, [])
        )
        disb_list = disbursements_by_claim.get(claim.id, [])
        latest_disb = disb_list[-1] if disb_list else None
        # Payment history for this claim, with pending_amount after each disbursement
        payment_history = []
        cumulative_disbursed = 0
        for d in disb_list:
            cumulative_disbursed += d.amount_disbursed or 0
            pending_amt = total_amount - cumulative_disbursed
            payment_history.append(
                {
                    "amount_disbursed": d.amount_disbursed,
                    "remarks": d.remarks,
                    "disbursed_by": d.disbursed_by,
                    "disbursed_at": d.disbursed_at,
                    "pending_amount": pending_amt,
                }
            )
        latest_disbursed = (
            sum(d.amount_disbursed or 0 for d in disb_list) if disb_list else 0
        )
        total_amount - latest_disbursed
        result.append(
            {
                "id": claim.id,
                "claim_unique_id": claim.claim_unique_id,
                "claim_type": claim.claim_type,
                "employee": {
                    "id": emp.employee_id if emp else None,
                    "employee_email": emp.email if emp else None,
                    "employee_name": emp.short_name if emp else None,
                },
                "reporting_manager": {
                    "id": reporting_manager.employee_id if reporting_manager else None,
                    "name": reporting_manager.short_name if reporting_manager else None,
                },
                "circle": {
                    "id": circle.id if circle else None,
                    "code": circle.code if circle else None,
                    "name": circle.name if circle else None,
                },
                "total_amount": total_amount,
                "amount_disbursed": latest_disbursed,
                # "pending_amount": pending_amount,
                "remarks": latest_disb.remarks if latest_disb else None,
                "payment_history": payment_history,
            }
        )
    return SuccessResponse(
        code=200,
        message="Disbursement list fetched successfully.",
        data={
            "page": page,
            "page_size": page_size,
            "total_records": total_records,
            "total_pages": (
                total_pages
                if is_export
                else (total_records + page_size - 1) // page_size
            ),
            "records": result,
        },
        success=True,
    )


def disburse_amount(
    *,
    claim_id: int,
    payload: DisburseAmountRequest,
    employee_db: Session,
    reimbursement_db: Session,
    current_user: dict,
):
    # Only admin or finance can disburse
    role = str(current_user.get("role", "")).lower()
    if role not in ("admin", "finance"):
        return ErrorResponse(
            code=403,
            message="Only admin or finance can disburse amount.",
            success=False,
        )
    if not payload or payload.amount_disbursed is None:
        return ErrorResponse(
            code=400, message="amount_disbursed is required.", success=False
        )
    # Always create a new disbursement record (do not update previous)
    claim = reimbursement_db.query(Claims).filter(Claims.id == claim_id).first()
    if not claim:
        return ErrorResponse(code=404, message="Claim not found.", success=False)
    from app.utils.utils import generate_random_digit_id

    total_amount = sum(
        exp.amount_of_expense
        for exp in reimbursement_db.query(ClaimExpense)
        .filter(ClaimExpense.claim_id == claim_id)
        .all()
    )
    # Check for over-disbursement
    prev_disbursed = sum(
        d.amount_disbursed or 0
        for d in reimbursement_db.query(Disbursement)
        .filter(Disbursement.claim_id == claim_id)
        .all()
    )
    if prev_disbursed + payload.amount_disbursed > total_amount:
        return ErrorResponse(
            code=400,
            message=f"Disbursing this amount ({payload.amount_disbursed}) would exceed the total claim amount ({total_amount}). Already disbursed: {prev_disbursed}.",
            success=False,
        )
    disb = Disbursement(
        id=generate_random_digit_id(employee_db),
        claim_id=claim_id,
        employee_id=claim.employee_id,
        amount_claimed=total_amount,
        amount_disbursed=payload.amount_disbursed,
        remarks=payload.remarks,
        disbursed_by=current_user["employee_id"],
        disbursed_at=datetime.utcnow(),
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    reimbursement_db.add(disb)
    reimbursement_db.commit()
    return SuccessResponse(
        code=200,
        message="Amount disbursed successfully.",
        data={
            "id": disb.id,
            "claim_id": disb.claim_id,
            "amount_disbursed": disb.amount_disbursed,
            "remarks": disb.remarks,
        },
        success=True,
    )

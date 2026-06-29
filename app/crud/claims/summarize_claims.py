from datetime import date

from sqlalchemy.orm import Session

from app.models.model import ClaimExpense, Claims, ClaimSite, Employee, Site
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import get_date_range_from_filter

CLAIM_STATUS = {0: "Submitted", 1: "Approved", 2: "Rejected"}


def summarize_claims(
    *,
    employee_id: int,
    reimbursement_db: Session,
    employees_db: Session,
    projects_db: Session,
    date_filter: str = None,
    from_date: date = None,
    to_date: date = None,
    page: int = 1,
    page_size: int = 10,
    is_export: bool = False,
):
    # Validate employee
    employee = (
        employees_db.query(Employee).filter(Employee.employee_id == employee_id).first()
    )
    if not employee:
        return ErrorResponse(code=404, message="Employee not found.", success=False)

    # Normalise pagination — the route passes Query(None) defaults straight
    # through, so the function-signature defaults (1/10) never kick in.
    page = page or 1
    page_size = page_size or 10

    # Date range logic — must mirror /claims/all so that clicking an employee
    # from the list and landing on the summary returns the same data set.
    # /claims/all:
    #   • filters on Claims.claim_date (the date the expense is for)
    #   • has NO default date — when nothing is sent, ALL claims are returned
    # Earlier this endpoint defaulted to the current month and filtered on
    # created_at, so any employee whose claims sat outside the current month
    # came back as 404 even though the list view showed them having claims.
    if date_filter:
        from_date, to_date = get_date_range_from_filter(date_filter)

    # Fetch claims for employee (optionally narrowed to a date range)
    claims_query = reimbursement_db.query(Claims).filter(
        Claims.employee_id == employee_id
    )
    if from_date and to_date:
        claims_query = claims_query.filter(
            Claims.claim_date >= from_date,
            Claims.claim_date <= to_date,
        )
    claims_query = claims_query.order_by(Claims.created_at.desc())

    if is_export:
        claims = claims_query.all()
        total_records = len(claims)
        total_count = total_records
        total_pages = 1
        page = 1
        page_size = total_records or 1
    else:
        total_records = claims_query.count()
        total_count = (
            reimbursement_db.query(Claims).filter(Claims.employee_id == employee_id).count()
        )
        total_pages = (total_records + page_size - 1) // page_size if page_size else 1
        # Empty result is a valid state (employee exists but no claims in the
        # selected range) — return an empty list with the standard pagination
        # envelope instead of a 404, so the FE keeps its table shape.
        if total_records == 0:
            return SuccessResponse(
                code=200,
                message="No claims found for this employee in the specified date range.",
                data={
                    "page": page,
                    "page_size": page_size,
                    "total_count": total_count,
                    "total_records": 0,
                    "total_pages": 0,
                    "records": [],
                },
                success=True,
            )
        claims = claims_query.offset((page - 1) * page_size).limit(page_size).all()
    claim_ids = [c.id for c in claims]
    claim_sites = (
        reimbursement_db.query(ClaimSite)
        .filter(ClaimSite.claim_id.in_(claim_ids))
        .all()
    )
    site_ids = [cs.site_id for cs in claim_sites]
    sites_map = {
        s.id: s for s in projects_db.query(Site).filter(Site.id.in_(site_ids)).all()
    }
    claim_expenses = (
        reimbursement_db.query(ClaimExpense)
        .filter(ClaimExpense.claim_id.in_(claim_ids))
        .all()
    )
    expenses_by_claim = {}
    for exp in claim_expenses:
        expenses_by_claim.setdefault(exp.claim_id, []).append(exp)
    # Map claim_id to all its sites
    claim_to_sites = {}
    for cs in claim_sites:
        claim_to_sites.setdefault(cs.claim_id, []).append(cs)
    result = []
    for claim in claims:
        sites_for_claim = claim_to_sites.get(claim.id, [])
        expenses = expenses_by_claim.get(claim.id, [])
        num_sites = len(sites_for_claim) if sites_for_claim else 1
        expense_per_site = {
            exp.id: (
                exp.amount_of_expense / num_sites
                if num_sites
                else exp.amount_of_expense
            )
            for exp in expenses
        }
        site_amounts = {cs.site_id: 0 for cs in sites_for_claim}
        for exp in expenses:
            for cs in sites_for_claim:
                site_amounts[cs.site_id] += expense_per_site[exp.id]
        # Flat sites array
        sites_arr = [
            {
                "site_id": cs.site_id,
                "site_name": (
                    sites_map.get(cs.site_id).name
                    if sites_map.get(cs.site_id)
                    else None
                ),
                "amount_site": site_amounts[cs.site_id],
            }
            for cs in sites_for_claim
        ]
        # Flat expenses array
        expenses_arr = [
            {
                "expense_id": exp.id,
                "expense_type": exp.expense_type,
                "claimed_amount": exp.amount_of_expense,
                "amount_per_site": expense_per_site[exp.id],
            }
            for exp in expenses
        ]
        total_amount = sum(exp.amount_of_expense for exp in expenses)
        travelling_from = expenses[0].travelling_from if expenses else None
        travelling_to = expenses[0].travelling_to if expenses else None
        # Status logic
        status_val = claim.status
        if status_val in [None, 0, "0", "", "None"]:
            status_str = "Submitted"
        elif isinstance(status_val, str) and status_val.startswith("Approved by"):
            status_str = status_val
        elif status_val in CLAIM_STATUS:
            status_str = CLAIM_STATUS[status_val]
        elif str(status_val).isdigit() and int(status_val) in CLAIM_STATUS:
            status_str = CLAIM_STATUS[int(status_val)]
        else:
            status_str = str(status_val)
        result.append(
            {
                "claim_id": claim.id,
                "date": claim.created_at.date() if claim.created_at else None,
                "employee": {
                    "employee_id": employee.employee_id,
                    "employee_code": employee.employee_code,
                    "employee_name": f"{employee.first_name} {employee.last_name or ''}".strip(),
                },
                "claim_type": claim.claim_type,
                "sites": sites_arr,
                "expenses": expenses_arr,
                "travelling_from": travelling_from,
                "travelling_to": travelling_to,
                "total_amount": total_amount,
                "status": status_str,
            }
        )
    return SuccessResponse(
        code=200,
        message="Claims summary fetched successfully.",
        data={
            "page": page,
            "page_size": page_size,
            "total_count": total_count,
            "total_records": total_records,
            "total_pages": total_pages,
            "records": result,
        },
        success=True,
    )

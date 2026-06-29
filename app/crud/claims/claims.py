from sqlalchemy import Date, cast, func
from sqlalchemy.orm import Session

from app.models.model import (
    ClaimExpense,
    ClaimFile,
    Claims,
    ClaimSite,
    Employee,
    EmployeeJobDetail,
    EmployeeRole,
    ExpenseTravelCompanion,
    Site,
)
from app.schemas.claims import ClaimApprovalStep
from app.utils.response import ErrorResponse, SuccessResponse
from app.utils.utils import csv_filter, get_date_range_from_filter, search_filter

CLAIM_STATUS = {0: "Pending", 1: "Approved", 2: "Rejected"}
CLAIM_STATUS_REVERSE = {v: k for k, v in CLAIM_STATUS.items()}


def get_all_claims(
    *,
    filters,
    reimbursement_db: Session,
    employees_db: Session,
    projects_db: Session,
    current_user,
    page: int = 1,
    page_size: int = 10,
):
    # --- Date filter logic (like attendance details) ---
    is_export = filters.get("is_export", False)
    date_filter = filters.get("date_filter")
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    date_val = filters.get("date")

    if date_filter:
        from_date, to_date = get_date_range_from_filter(date_filter)

    if (from_date and not to_date) or (to_date and not from_date):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
            data={},
        )

    # --- Query construction ---
    query = reimbursement_db.query(Claims)
    if date_val:
        query = query.filter(cast(Claims.claim_date, Date) == date_val)
    elif from_date and to_date:
        query = query.filter(
            cast(Claims.claim_date, Date) >= from_date,
            cast(Claims.claim_date, Date) <= to_date,
        )

    # Other filters
    employee_id = filters.get("employee_id")
    site_id = filters.get("site_id")
    claim_purpose = filters.get("claim_purpose")
    claim_category = filters.get("claim_category")
    expense_type = filters.get("expense_type")
    from_city_name = filters.get("from_city_name")
    to_city_name = filters.get("to_city_name")
    approval_status = filters.get("approval_status")
    amount_filter = filters.get("amount_filter")
    search = filters.get("search")

    # Employee ID filter (single, list, or CSV string)
    query = csv_filter(query, Claims.employee_id, employee_id, func_lower=False)

    if claim_purpose:
        query = query.filter(Claims.claim_purpose.ilike(f"%{claim_purpose}%"))

    # Claim category filter — supports CSV (e.g. "travel,food") with case-insensitive exact match
    if claim_category:
        if isinstance(claim_category, str) and "," in claim_category:
            categories = [c.strip() for c in claim_category.split(",") if c.strip()]
            if categories:
                from sqlalchemy import func as _func
                query = query.filter(
                    _func.lower(Claims.claim_category).in_([c.lower() for c in categories])
                )
        else:
            query = query.filter(Claims.claim_category.ilike(f"%{str(claim_category).strip()}%"))

    # ── Search: employee (short_name / code / first_name / last_name) + claim_purpose ──
    if search:
        # Resolve matching employee_ids from employees_db using shared search_filter helper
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

        # Apply search to Claims.claim_purpose OR matching employee_ids
        from sqlalchemy import or_ as _or
        search_term = f"%{search}%"
        if matching_employee_ids:
            query = query.filter(
                _or(
                    Claims.claim_purpose.ilike(search_term),
                    Claims.employee_id.in_(matching_employee_ids),
                )
            )
        else:
            query = query.filter(Claims.claim_purpose.ilike(search_term))

    # Join for site_id, expense_type, from_city_name, to_city_name filters
    if site_id or expense_type or from_city_name or to_city_name:
        query = query.join(ClaimSite, ClaimSite.claim_id == Claims.id)
        if site_id:
            if isinstance(site_id, list):
                query = query.filter(ClaimSite.site_id.in_(site_id))
            else:
                query = query.filter(ClaimSite.site_id == site_id)
        if expense_type or from_city_name or to_city_name:
            query = query.join(ClaimExpense, ClaimExpense.claim_id == Claims.id)
        if expense_type:
            query = query.filter(ClaimExpense.expense_type.ilike(f"%{expense_type}%"))
        if from_city_name:
            query = query.filter(
                ClaimExpense.travelling_from.ilike(f"%{from_city_name}%")
            )
        if to_city_name:
            query = query.filter(ClaimExpense.travelling_to.ilike(f"%{to_city_name}%"))

    # Approval status filter — matches the stored Claims.status string
    # ("Submitted", "Approved by PM/OPS/FINANCE/ADMIN"). Supports CSV and is
    # case-insensitive exact match.
    if approval_status:
        statuses = [s.strip() for s in str(approval_status).split(",") if s.strip()]
        if statuses:
            query = query.filter(
                func.lower(Claims.status).in_([s.lower() for s in statuses])
            )

    # Amount filter — JSON numeric filter on total claim amount (sum of expense
    # amounts per claim), same shape as work_done_filter in /wd/all. Example:
    # {"operator": "gte", "value": 1000} or
    # {"operator": "between", "value": 1000, "value_max": 5000}.
    # Resolved via an aggregated HAVING subquery, then filtered on Claims.id.
    if amount_filter:
        from app.crud.work_done.filter_utils import parse_filter_json
        from app.utils.utils import NumericFilterOperator

        amt_params = parse_filter_json(amount_filter)
        amt_operator = amt_params.get("operator") if amt_params else None
        amt_value = amt_params.get("value") if amt_params else None
        if amt_operator and amt_value is not None:
            try:
                amt_value = float(amt_value)
            except (TypeError, ValueError):
                amt_value = None
        if amt_operator and amt_value is not None:
            total_expr = func.coalesce(func.sum(ClaimExpense.amount_of_expense), 0)
            amount_q = reimbursement_db.query(ClaimExpense.claim_id).group_by(
                ClaimExpense.claim_id
            )
            if amt_operator == NumericFilterOperator.EQUALS.value:
                amount_q = amount_q.having(total_expr == amt_value)
            elif amt_operator == NumericFilterOperator.NOT_EQUALS.value:
                amount_q = amount_q.having(total_expr != amt_value)
            elif amt_operator == NumericFilterOperator.GREATER_THAN.value:
                amount_q = amount_q.having(total_expr > amt_value)
            elif amt_operator == NumericFilterOperator.GREATER_THAN_OR_EQUAL.value:
                amount_q = amount_q.having(total_expr >= amt_value)
            elif amt_operator == NumericFilterOperator.LESS_THAN.value:
                amount_q = amount_q.having(total_expr < amt_value)
            elif amt_operator == NumericFilterOperator.LESS_THAN_OR_EQUAL.value:
                amount_q = amount_q.having(total_expr <= amt_value)
            elif amt_operator == NumericFilterOperator.BETWEEN.value:
                amt_value_max = amt_params.get("value_max")
                if amt_value_max is not None:
                    try:
                        amt_value_max = float(amt_value_max)
                    except (TypeError, ValueError):
                        amt_value_max = None
                if amt_value_max is not None:
                    lo, hi = min(amt_value, amt_value_max), max(amt_value, amt_value_max)
                    amount_q = amount_q.having(total_expr >= lo).having(total_expr <= hi)
                else:
                    amount_q = None
            else:
                amount_q = None

            if amount_q is not None:
                matching_claim_ids = [row.claim_id for row in amount_q.all()]
                query = query.filter(Claims.id.in_(matching_claim_ids))

    # Role-based access
    user_id = current_user["employee_id"]
    user_role = str(current_user.get("role", "")).lower()
    if user_role in ("admin", "hr"):
        pass
    elif user_role == "pm":
        reporting_employees = (
            employees_db.query(EmployeeJobDetail.employee_id)
            .filter(EmployeeJobDetail.reporting_manager == user_id)
            .all()
        )
        reporting_ids = [row.employee_id for row in reporting_employees]
        query = query.filter(Claims.employee_id.in_(reporting_ids))
    elif user_role == "employee":
        query = query.filter(Claims.employee_id == user_id)

    # Sort by the user-visible date (claim_date) descending, then created_at
    # descending. ``id`` is appended only as a deterministic tiebreaker so
    # pagination is stable across pages — it is NOT guaranteed to be allocated
    # in creation order, so its direction is irrelevant to "newest first".
    query = query.order_by(
        Claims.claim_date.desc().nullslast(),
        Claims.created_at.desc(),
        Claims.id,
    )
    if is_export:
        claims = query.all()
        total_records = len(claims)
        total_count = total_records
        total_pages = 1
        page = 1
        page_size = total_records
    else:
        total_records = query.count()
        total_count = reimbursement_db.query(Claims).count()
        total_pages = (total_records + page_size - 1) // page_size if page_size else 1
        query = query.offset((page - 1) * page_size).limit(page_size)
        claims = query.all()

    # Batch fetch related objects for all claims in this page
    claim_ids = [c.id for c in claims]
    claim_sites = {
        cs.claim_id: []
        for cs in reimbursement_db.query(ClaimSite)
        .filter(ClaimSite.claim_id.in_(claim_ids))
        .all()
    }
    all_claim_sites = (
        reimbursement_db.query(ClaimSite)
        .filter(ClaimSite.claim_id.in_(claim_ids))
        .all()
    )
    for cs in all_claim_sites:
        claim_sites[cs.claim_id].append(cs)
    site_ids = [cs.site_id for cs in all_claim_sites]
    sites = {
        s.id: s for s in projects_db.query(Site).filter(Site.id.in_(site_ids)).all()
    }
    claim_expenses = {
        ce.claim_id: []
        for ce in reimbursement_db.query(ClaimExpense)
        .filter(ClaimExpense.claim_id.in_(claim_ids))
        .all()
    }
    all_claim_expenses = (
        reimbursement_db.query(ClaimExpense)
        .filter(ClaimExpense.claim_id.in_(claim_ids))
        .all()
    )
    for ce in all_claim_expenses:
        claim_expenses[ce.claim_id].append(ce)
    expense_ids = [ce.id for ce in all_claim_expenses]
    claim_files = {
        cf.expense_id: []
        for cf in reimbursement_db.query(ClaimFile)
        .filter(ClaimFile.expense_id.in_(expense_ids))
        .all()
    }
    all_claim_files = (
        reimbursement_db.query(ClaimFile)
        .filter(ClaimFile.expense_id.in_(expense_ids))
        .all()
    )
    for cf in all_claim_files:
        claim_files[cf.expense_id].append(cf.file_path)
    
    # Fetch travel companions for all expenses
    travel_companions_map = {}
    if expense_ids:
        all_travel_companions = (
            reimbursement_db.query(ExpenseTravelCompanion)
            .filter(ExpenseTravelCompanion.expense_id.in_(expense_ids))
            .all()
        )
        for tc in all_travel_companions:
            if tc.expense_id not in travel_companions_map:
                travel_companions_map[tc.expense_id] = []
            travel_companions_map[tc.expense_id].append(tc.employee_id)
    else:
        all_travel_companions = []
    
    # Fetch employee details for all claim owners and travel companions
    all_employee_ids = [c.employee_id for c in claims]
    companion_employee_ids = [tc.employee_id for tc in all_travel_companions]
    all_employee_ids.extend(companion_employee_ids)

    from app.models.model import ClaimApproval

    # Fetch latest approval for each claim to show status in get_all_claims
    claim_approval_map = {}
    all_approvals = (
        reimbursement_db.query(ClaimApproval)
        .filter(ClaimApproval.claim_id.in_(claim_ids))
        .order_by(ClaimApproval.approved_at.desc())
        .all()
    )
    for approval in all_approvals:
        if approval.claim_id not in claim_approval_map:
            claim_approval_map[approval.claim_id] = approval

    # Add approver IDs to employee query
    approver_ids = [appr.approver_id for appr in all_approvals]
    all_employee_ids.extend(approver_ids)
    
    # Fetch all employees (claim owners, travel companions, and approvers)
    employees = {}
    if all_employee_ids:
        employees = {
            e.employee_id: e
            for e in employees_db.query(Employee)
            .filter(Employee.employee_id.in_(all_employee_ids))
            .all()
        }

    approval_by_claim_step = {}
    for appr in all_approvals:
        approval_by_claim_step.setdefault(appr.claim_id, {}).setdefault(
            appr.step, []
        ).append(appr)
    result = []
    for claim in claims:
        emp = employees.get(claim.employee_id)
        sites_for_claim = claim_sites.get(claim.id, [])
        expenses_for_claim = claim_expenses.get(claim.id, [])
        num_sites = len(sites_for_claim) if sites_for_claim else 1
        expense_per_site = {
            exp.id: (
                exp.amount_of_expense / num_sites
                if num_sites
                else exp.amount_of_expense
            )
            for exp in expenses_for_claim
        }
        site_amounts = {cs.site_id: 0 for cs in sites_for_claim}
        for exp in expenses_for_claim:
            for cs in sites_for_claim:
                site_amounts[cs.site_id] += expense_per_site[exp.id]
        # Flat sites array for UI
        sites_arr = [
            {
                "site_id": cs.site_id,
                "site_uid": (
                    sites.get(cs.site_id).site_id if sites.get(cs.site_id) else None
                ),
                "site_name": (
                    sites.get(cs.site_id).name if sites.get(cs.site_id) else None
                ),
                "amount_site": site_amounts[cs.site_id],
            }
            for cs in sites_for_claim
        ]
        # Flat expenses array for UI
        expenses_arr = []
        for exp in expenses_for_claim:
            # Find finance approval for this expense
            finance_approvals = approval_by_claim_step.get(claim.id, {}).get(
                ClaimApprovalStep.FINANCE.value, []
            )
            finance_approved_amount = None
            for appr in finance_approvals:
                if appr.expense_id == exp.id and appr.status == 1:
                    try:
                        finance_approved_amount = float(appr.amount)
                    except Exception:
                        finance_approved_amount = appr.amount
            
            # Build travel companions list with employee details
            travel_companions_list = []
            companion_ids = travel_companions_map.get(exp.id, [])
            for companion_id in companion_ids:
                companion_emp = employees.get(companion_id)
                if companion_emp:
                    travel_companions_list.append({
                        "employee_id": companion_emp.employee_id,
                        "employee_name": companion_emp.short_name,
                        "employee_code": companion_emp.employee_code,
                    })
            
            expenses_arr.append(
                {
                    "expense_id": exp.id,
                    "expense_type": exp.expense_type,
                    "claimed_amount": exp.amount_of_expense,
                    "amount_per_site": expense_per_site[exp.id],
                    "receipt_photo": claim_files.get(exp.id, []),
                    "final_approved_amount": finance_approved_amount,
                    "mode": None,  # Mode field not available in database yet
                    "travelling_from": exp.travelling_from,
                    "travelling_to": exp.travelling_to,
                    "travelling_with": travel_companions_list if travel_companions_list else [],
                    "other_expense_detail": None,
                }
            )
        total_amount = sum(exp.amount_of_expense for exp in expenses_for_claim)
        
        # Get approval logs: Only show actual approvals from ClaimApproval table
        approval_logs = []
        
        # Add approval entries for each step (only if they exist)
        for step in [
            ClaimApprovalStep.PM.value,
            ClaimApprovalStep.OPS.value,
            ClaimApprovalStep.FINANCE.value,
            ClaimApprovalStep.ADMIN.value,
        ]:
            step_approvals = approval_by_claim_step.get(claim.id, {}).get(step, [])
            if step_approvals:
                latest = max(step_approvals, key=lambda a: a.approved_at)
                approver = employees.get(latest.approver_id)
                approval_logs.append(
                    {
                        "approver": {
                            "role": step,  # Use the step from iteration (PM, OPS, FINANCE, ADMIN)
                            "id": approver.employee_id if approver else None,
                            "name": approver.short_name if approver else None,
                            "code": approver.employee_code if approver else None,
                        },
                        "approved_at": latest.approved_at if latest.approved_at else None,
                        "status": f"Approved by {step}",
                        "remarks": latest.remarks,
                    }
                )
        
        # Reverse to get descending order (latest first)
        approval_logs.reverse()
        status_str = "Submitted"
        for step in [
            ClaimApprovalStep.PM.value,
            ClaimApprovalStep.OPS.value,
            ClaimApprovalStep.FINANCE.value,
            ClaimApprovalStep.ADMIN.value,
        ]:
            step_approvals = approval_by_claim_step.get(claim.id, {}).get(step, [])
            approved_expense_ids = {
                a.expense_id for a in step_approvals if a.status == 1
            }
            all_expense_ids = {e.id for e in expenses_for_claim}
            if (
                num_sites > 0
                and all_expense_ids
                and all_expense_ids.issubset(approved_expense_ids)
            ):
                status_str = f"Approved by {step}"
        result.append(
            {
                "id": claim.id,
                "claim_unique_id": claim.claim_unique_id,
                "date": claim.claim_date if claim.claim_date else None,
                "employee": {
                    "employee_id": emp.employee_id if emp else None,
                    "employee_code": emp.employee_code if emp else None,
                    "employee_name": emp.short_name if emp else None,
                },
                "claim_purpose": claim.claim_purpose,
                "claim_category": claim.claim_category,
                "claim_type": claim.claim_type,
                "travelling_from": (
                    expenses_for_claim[0].travelling_from
                    if expenses_for_claim
                    else None
                ),
                "travelling_to": (
                    expenses_for_claim[0].travelling_to if expenses_for_claim else None
                ),
                "remarks": claim.remarks,
                "status": status_str,
                "total_amount": total_amount,
                "expenses": expenses_arr,
                "sites": sites_arr,
                "approval_logs": approval_logs,
                "created_at": claim.created_at,
                "updated_at": claim.updated_at,
            }
        )
    return SuccessResponse(
        code=200,
        message="Claims fetched successfully.",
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


def get_all_claims_mobile(
    *,
    filters,
    reimbursement_db: Session,
    employees_db: Session,
    projects_db: Session,
    current_user,
    page: int = 1,
    page_size: int = 10,
):
    # Get employee_id from current_user (logged-in user from token)
    employee_id = current_user["employee_id"]
    
    date_filter = filters.get("date_filter")
    from_date = filters.get("from_date")
    to_date = filters.get("to_date")
    date_val = filters.get("date")
    if date_filter:
        from_date, to_date = get_date_range_from_filter(date_filter)
    if (from_date and not to_date) or (to_date and not from_date):
        return ErrorResponse(
            code=400,
            message="Both from_date and to_date are required for date range filter.",
            data={},
        )
    
    # Query claims for the logged-in employee only
    query = reimbursement_db.query(Claims).filter(Claims.employee_id == employee_id)
    if date_val:
        query = query.filter(cast(Claims.claim_date, Date) == date_val)
    elif from_date and to_date:
        query = query.filter(
            cast(Claims.claim_date, Date) >= from_date,
            cast(Claims.claim_date, Date) <= to_date,
        )
    query = query.order_by(
        Claims.claim_date.desc().nullslast(),
        Claims.created_at.desc(),
        Claims.id,
    )
    total_records = query.count()
    total_count = reimbursement_db.query(Claims).count()
    total_pages = (total_records + page_size - 1) // page_size if page_size else 1
    query = query.offset((page - 1) * page_size).limit(page_size)
    claims = query.all()
    claim_ids = [c.id for c in claims]
    claim_sites = {
        cs.claim_id: []
        for cs in reimbursement_db.query(ClaimSite)
        .filter(ClaimSite.claim_id.in_(claim_ids))
        .all()
    }
    all_claim_sites = (
        reimbursement_db.query(ClaimSite)
        .filter(ClaimSite.claim_id.in_(claim_ids))
        .all()
    )
    for cs in all_claim_sites:
        claim_sites[cs.claim_id].append(cs)
    claim_expenses = {
        ce.claim_id: []
        for ce in reimbursement_db.query(ClaimExpense)
        .filter(ClaimExpense.claim_id.in_(claim_ids))
        .all()
    }
    all_claim_expenses = (
        reimbursement_db.query(ClaimExpense)
        .filter(ClaimExpense.claim_id.in_(claim_ids))
        .all()
    )
    for ce in all_claim_expenses:
        claim_expenses[ce.claim_id].append(ce)
    expense_ids = [ce.id for ce in all_claim_expenses]
    from app.models.model import ClaimApproval

    latest_approval_by_expense = {}
    if expense_ids:
        all_approvals = (
            reimbursement_db.query(ClaimApproval)
            .filter(ClaimApproval.expense_id.in_(expense_ids))
            .order_by(ClaimApproval.approved_at.desc())
            .all()
        )
        for appr in all_approvals:
            if appr.expense_id not in latest_approval_by_expense and appr.status == 1:
                latest_approval_by_expense[appr.expense_id] = appr
    result = []
    for claim in claims:
        sites_for_claim = claim_sites.get(claim.id, [])
        expenses_for_claim = claim_expenses.get(claim.id, [])
        total_amount = sum(exp.amount_of_expense for exp in expenses_for_claim)
        latest_approved_amount = 0.0
        for exp in expenses_for_claim:
            appr = latest_approval_by_expense.get(exp.id)
            if appr and appr.amount is not None:
                try:
                    latest_approved_amount += float(appr.amount)
                except Exception:
                    pass
        site_count = len(sites_for_claim)
        expense_count = len(expenses_for_claim)
        
        # Use stored claim type from database
        claim_type = claim.claim_type
        
        status_val = claim.status if claim.status else "Submitted"
        result.append(
            {
                "claim_id": claim.id,
                "claim_number": claim.claim_unique_id,
                "date": claim.claim_date if claim.claim_date else None,
                "expense_category": claim.claim_category,
                "type": claim_type,
                "total_amount": total_amount,
                "latest_approved_amount": latest_approved_amount,
                "site_count": site_count,
                "expense_count": expense_count,
                "status": {
                    "code": status_val,
                },
                "created_at": claim.created_at,
                "updated_at": claim.updated_at,
            }
        )
    return SuccessResponse(
        code=200,
        message="Claims fetched successfully.",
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


def get_claim_by_id(
    *,
    claim_id: int,
    reimbursement_db: Session,
    projects_db: Session,
    employees_db: Session,
    current_user: dict,
):
    claim = reimbursement_db.query(Claims).filter(Claims.id == claim_id).first()
    if not claim:
        return ErrorResponse(code=404, message="Claim not found", success=False)

    emp = (
        employees_db.query(Employee)
        .filter(Employee.employee_id == claim.employee_id)
        .first()
    )
    claim_sites = (
        reimbursement_db.query(ClaimSite).filter(ClaimSite.claim_id == claim_id).all()
    )
    site_ids = [cs.site_id for cs in claim_sites]
    sites = {
        s.id: s for s in projects_db.query(Site).filter(Site.id.in_(site_ids)).all()
    }
    claim_expenses = (
        reimbursement_db.query(ClaimExpense)
        .filter(ClaimExpense.claim_id == claim_id)
        .all()
    )

    from app.models.model import ClaimApproval

    expense_ids = [exp.id for exp in claim_expenses]
    latest_approval_by_expense = {}
    if expense_ids:
        all_approvals = (
            reimbursement_db.query(ClaimApproval)
            .filter(ClaimApproval.expense_id.in_(expense_ids))
            .order_by(ClaimApproval.approved_at.desc())
            .all()
        )
        for appr in all_approvals:
            if appr.expense_id not in latest_approval_by_expense and appr.status == 1:
                latest_approval_by_expense[appr.expense_id] = appr

    num_sites = len(claim_sites) if claim_sites else 1
    # Calculate amount_per_site for each expense
    expense_per_site = {
        exp.id: (
            exp.amount_of_expense / num_sites if num_sites else exp.amount_of_expense
        )
        for exp in claim_expenses
    }

    # Group expenses by site_id and calculate amount_site
    site_expenses = {}
    site_amounts = {}
    for cs in claim_sites:
        site_expenses[cs.site_id] = []
        site_amounts[cs.site_id] = 0
    for exp in claim_expenses:
        for cs in claim_sites:
            site_expenses[cs.site_id].append(exp)
            site_amounts[cs.site_id] += expense_per_site[exp.id]

    total_amount = sum(exp.amount_of_expense for exp in claim_expenses)
    latest_approved_amount = 0.0
    for exp in claim_expenses:
        appr = latest_approval_by_expense.get(exp.id)
        if appr and appr.amount is not None:
            try:
                latest_approved_amount += float(appr.amount)
            except Exception:
                pass

    response = {
        "id": claim.id,
        "date": claim.created_at.date() if claim.created_at else None,
        "employee": {
            "employee_id": emp.employee_id if emp else None,
            "employee_name": emp.short_name if emp else None,
        },
        "claim_purpose": claim.claim_purpose,
        "claim_category": claim.claim_category,
        "claim_type": claim.claim_type,
        "travelling_from": (
            claim_expenses[0].travelling_from if claim_expenses else None
        ),
        "travelling_to": claim_expenses[0].travelling_to if claim_expenses else None,
        "remarks": claim.remarks,
        "status": claim.status if claim.status else "Submitted",
        "total_amount": total_amount,
        "latest_approved_amount": latest_approved_amount,
        "sites": [],
    }
    for cs in claim_sites:
        site_obj = sites.get(cs.site_id)
        expenses_list = []
        for exp in site_expenses.get(cs.site_id, []):
            expenses_list.append(
                {
                    "expense_id": exp.id,
                    "expense_type": exp.expense_type,
                    "claimed_amount": exp.amount_of_expense,
                    "amount_per_site": expense_per_site[exp.id],
                    "other_expense_detail": None,
                }
            )
        response["sites"].append(
            {
                "site_id": cs.site_id,
                "site_name": site_obj.name if site_obj else None,
                "amount_site": site_amounts[cs.site_id],
                "expenses": expenses_list,
            }
        )
    return SuccessResponse(
        code=200, message="Claim fetched successfully.", data=response, success=True
    )

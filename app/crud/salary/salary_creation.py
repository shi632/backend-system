"""
Salary creation helpers used by the employee onboarding flow.

`build_salary_records_for_employee` constructs the normalized salary records
(EmployeeSalary master + SalaryAllowance + SalaryDeduction) with all sensitive
fields encrypted using envelope encryption (DEK wrapped by KEK from KMS).

It DOES NOT commit — the caller controls the transaction so employee creation
and salary creation succeed or fail atomically.
"""
from datetime import date as date_type
from typing import List, Tuple

from sqlalchemy.orm import Session

from app.models.model import EmployeeSalary, SalaryAllowance, SalaryDeduction
from app.schemas.salary import SalaryCreate
from app.utils.encryption import get_encryption_service
from app.utils.utils import generate_random_digit_id


# ---- Component catalogues ----------------------------------------------------

# (component_type, component_name, attribute_on_SalaryCreate)
_ALLOWANCE_COMPONENTS: List[Tuple[str, str, str]] = [
    ("BASIC", "Basic Salary", "basic"),
    ("HRA", "House Rent Allowance", "hra"),
    ("CONVEYANCE", "Conveyance Allowance", "conv_allowance"),
    ("MEDICAL", "Medical Allowance", "medical_allowance"),
    ("OTHER", "Other Allowances", "other_allowances"),
    ("STATUTORY_BONUS", "Statutory Bonus", "statutory_bonus"),
]

# (component_type, component_name, attribute_on_employer_deduction)
_EMPLOYER_DEDUCTION_COMPONENTS: List[Tuple[str, str, str]] = [
    ("PF", "Provident Fund (Employer)", "pf"),
    ("PF_ADMIN", "PF Admin Charges", "pf_admin_charges"),
    ("ESIC", "ESIC (Employer)", "esic"),
    ("INSURANCE", "Insurance", "insurance"),
    ("LWF", "Labour Welfare Fund (Employer)", "lwf"),
]

# (component_type, component_name, attribute_on_employee_deduction)
_EMPLOYEE_DEDUCTION_COMPONENTS: List[Tuple[str, str, str]] = [
    ("PF", "Provident Fund (Employee)", "pf"),
    ("ESIC", "ESIC (Employee)", "esic"),
    ("TDS", "Tax Deducted at Source", "tds"),
    ("LWF", "Labour Welfare Fund (Employee)", "lwf"),
    ("PTAX", "Professional Tax", "professional_tax"),
]

# Statutory deductions in India
_STATUTORY_TYPES = {"PF", "PF_ADMIN", "ESIC", "PTAX", "LWF"}


def build_salary_records_for_employee(
    *,
    db: Session,
    salary_db: Session,
    employee_id: int,
    payload: SalaryCreate,
    effective_from: date_type,
) -> EmployeeSalary:
    """
    Build and stage encrypted salary records for a newly created employee.

    Parameters
    ----------
    db:
        Employees DB session — used only for `generate_random_digit_id`
        (global IDs live in the employees DB).
    salary_db:
        Salary DB session — receives the new EmployeeSalary, SalaryAllowance,
        and SalaryDeduction rows via `salary_db.add(...)`. The caller commits.
    employee_id:
        Employee ID (cross-DB reference).
    payload:
        Validated SalaryCreate input.
    effective_from:
        Effective start date for this salary (typically date_of_joining).

    Returns
    -------
    EmployeeSalary
        The staged master salary record (not yet committed). Allowance and
        deduction rows are added to `salary_db` in the same call.
    """
    encryption_service = get_encryption_service()

    # 1. One DEK per salary record; KEK is referenced by id, never stored
    dek = encryption_service.generate_dek()
    dek_wrapped = encryption_service.wrap_dek(dek)
    kek_key_id = encryption_service.get_kek_key_id()

    def _enc(value) -> bytes:
        return encryption_service.encrypt_field(str(value), dek)

    # 2. Master salary record with encrypted totals
    salary_id = generate_random_digit_id(db)
    master = EmployeeSalary(
        id=salary_id,
        employee_id=employee_id,
        effective_from=effective_from,
        effective_to=payload.effective_to,
        is_active=1,
        currency=payload.currency,
        gross_salary_enc=_enc(payload.gross_salary),
        employer_deductions_total_enc=_enc(payload.employer_total_deduction),
        employee_deductions_total_enc=_enc(payload.employee_total_deduction),
        take_home_enc=_enc(payload.net_take_home),
        ctc_monthly_enc=_enc(payload.monthly_ctc),
        ctc_annual_enc=_enc(payload.annual_ctc),
        kek_key_id=kek_key_id,
        dek_wrapped=dek_wrapped,
        enc_version=1,
        enc_alg="AES-256-GCM",
        remarks_enc=_enc(payload.remarks) if payload.remarks else None,
    )
    salary_db.add(master)

    # 3. Allowance rows (one per component)
    for component_type, component_name, attr in _ALLOWANCE_COMPONENTS:
        amount = getattr(payload, attr)
        salary_db.add(
            SalaryAllowance(
                id=generate_random_digit_id(db),
                salary_id=salary_id,
                component_type=component_type,
                component_name_enc=_enc(component_name),
                description_enc=None,
                amount_enc=_enc(amount),
                is_percentage_based=0,
                percentage_enc=None,
                is_taxable=1,
            )
        )

    # 4. Deduction rows — employer
    for component_type, component_name, attr in _EMPLOYER_DEDUCTION_COMPONENTS:
        amount = getattr(payload.employer_deduction, attr)
        salary_db.add(
            SalaryDeduction(
                id=generate_random_digit_id(db),
                salary_id=salary_id,
                deduction_category="EMPLOYER",
                component_type=component_type,
                component_name_enc=_enc(component_name),
                description_enc=None,
                amount_enc=_enc(amount),
                is_percentage_based=0,
                percentage_enc=None,
                calculation_base=None,
                is_statutory=1 if component_type in _STATUTORY_TYPES else 0,
            )
        )

    # 5. Deduction rows — employee
    for component_type, component_name, attr in _EMPLOYEE_DEDUCTION_COMPONENTS:
        amount = getattr(payload.employee_deduction, attr)
        salary_db.add(
            SalaryDeduction(
                id=generate_random_digit_id(db),
                salary_id=salary_id,
                deduction_category="EMPLOYEE",
                component_type=component_type,
                component_name_enc=_enc(component_name),
                description_enc=None,
                amount_enc=_enc(amount),
                is_percentage_based=0,
                percentage_enc=None,
                calculation_base=None,
                is_statutory=1 if component_type in _STATUTORY_TYPES else 0,
            )
        )

    return master

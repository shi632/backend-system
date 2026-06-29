"""
Builder utilities for Salary API responses
"""
from typing import Optional

from app.models.model import Employee, EmployeeJobDetail, EmployeeSalary
from app.schemas.salary import (
    EmployeeInfo,
    JobInfo,
    SalaryBreakdown,
    SalaryRecord,
)
from app.utils.encryption import get_encryption_service


def build_employee_info(employee: Employee) -> EmployeeInfo:
    """Build employee information"""
    return EmployeeInfo(
        employee_id=employee.employee_id,
        employee_code=employee.employee_code,
        name=f"{employee.first_name} {employee.last_name or ''}".strip(),
    )


def build_job_info(job_details: Optional[EmployeeJobDetail]) -> JobInfo:
    """Build job details information"""
    if not job_details:
        return JobInfo(
            designation="N/A",
            department="N/A",
            division=None,
            branch=None,
        )
    
    return JobInfo(
        designation=job_details.designation,
        department=job_details.department,
        division=job_details.division,
        branch=job_details.branch,
    )


def build_salary_breakdown(
    base_salary: float,
    hra: float,
    da: float,
    special_allowance: float,
    pf_deduction: float,
    tds: float,
) -> SalaryBreakdown:
    """Build salary breakdown with calculations"""
    gross_salary = base_salary + hra + da + special_allowance
    total_deductions = pf_deduction + tds
    net_salary = gross_salary - total_deductions
    
    return SalaryBreakdown(
        base_salary=base_salary,
        hra=hra,
        da=da,
        special_allowance=special_allowance,
        gross_salary=gross_salary,
        pf_deduction=pf_deduction,
        tds=tds,
        total_deductions=total_deductions,
        net_salary=net_salary,
    )


def build_salary_record(
    salary: EmployeeSalary,
    employee: Employee,
    job_details: Optional[EmployeeJobDetail],
) -> SalaryRecord:
    """
    Build complete salary record with decrypted data.
    
    Args:
        salary: EmployeeSalary model instance (encrypted)
        employee: Employee model instance
        job_details: EmployeeJobDetail model instance (optional)
        
    Returns:
        SalaryRecord schema with decrypted salary data
    """
    # Decrypt salary fields
    encryption_service = get_encryption_service()
    decrypted_data = encryption_service.decrypt_salary_record(
        dek_wrapped=salary.dek_wrapped,
        base_salary_enc=salary.base_salary_enc,
        hra_enc=salary.hra_enc,
        da_enc=salary.da_enc,
        special_allowance_enc=salary.special_allowance_enc,
        pf_deduction_enc=salary.pf_deduction_enc,
        tds_enc=salary.tds_enc,
    )
    
    return SalaryRecord(
        id=salary.id,
        employee=build_employee_info(employee),
        job_details=build_job_info(job_details),
        salary=build_salary_breakdown(
            base_salary=decrypted_data["base_salary"],
            hra=decrypted_data["hra"],
            da=decrypted_data["da"],
            special_allowance=decrypted_data["special_allowance"],
            pf_deduction=decrypted_data["pf_deduction"],
            tds=decrypted_data["tds"],
        ),
        effective_from=salary.effective_from,
        effective_to=salary.effective_to,
        currency=salary.currency,
        is_current=salary.is_active == 1,
    )

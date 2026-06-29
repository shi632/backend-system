"""
Data fetching utilities for Salary API
"""
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from app.models.model import Employee, EmployeeJobDetail, EmployeeSalary


def fetch_employee_by_code(
    *,
    db: Session,
    employee_code: str
) -> Optional[Employee]:
    """
    Fetch employee by employee code.
    
    Args:
        db: Employees database session
        employee_code: Employee code to search for
        
    Returns:
        Employee object or None if not found
    """
    return db.query(Employee).filter(
        Employee.employee_code == employee_code
    ).first()


def fetch_current_job_details(
    *,
    db: Session,
    employee_id: int
) -> Optional[EmployeeJobDetail]:
    """
    Fetch current (active) job details for an employee.
    
    Args:
        db: Employees database session
        employee_id: Employee ID
        
    Returns:
        EmployeeJobDetail object or None if not found
    """
    return db.query(EmployeeJobDetail).filter(
        EmployeeJobDetail.employee_id == employee_id,
        EmployeeJobDetail.is_active == 1  # Active job details
    ).first()


def fetch_current_salary(
    *,
    db: Session,
    employee_id: int
) -> Optional[EmployeeSalary]:
    """
    Fetch current (active) salary record for an employee.
    
    Args:
        db: Employees database session
        employee_id: Employee ID
        
    Returns:
        EmployeeSalary object or None if not found
    """
    return db.query(EmployeeSalary).filter(
        EmployeeSalary.employee_id == employee_id,
        EmployeeSalary.is_active == 1  # Active salary
    ).first()


def fetch_employee_with_details(
    *,
    db: Session,
    employee_code: str
) -> Tuple[Optional[Employee], Optional[EmployeeJobDetail], Optional[EmployeeSalary]]:
    """
    Fetch employee with job details and current salary in one call.
    
    Args:
        db: Employees database session
        employee_code: Employee code
        
    Returns:
        Tuple of (Employee, EmployeeJobDetail, EmployeeSalary) - any can be None
    """
    employee = fetch_employee_by_code(db=db, employee_code=employee_code)
    
    if not employee:
        return None, None, None
    
    job_details = fetch_current_job_details(db=db, employee_id=employee.employee_id)
    salary = fetch_current_salary(db=db, employee_id=employee.employee_id)
    
    return employee, job_details, salary

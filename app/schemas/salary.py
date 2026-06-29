"""
Pydantic schemas for Salary API
"""
from datetime import date as date_type
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator


# Tolerance (in INR) for cross-field consistency checks (handles float rounding)
_AMOUNT_TOLERANCE = 1.0


def _validate_non_negative(value, field):
    """Re-usable: amount must be a non-negative number."""
    if value is None:
        raise ValueError(f"{field.field_name} is required")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field.field_name} must be a number")
    if value < 0:
        raise ValueError(f"{field.field_name} cannot be negative")
    return float(value)


class EmployerDeductionInput(BaseModel):
    """Employer-borne deduction components."""

    pf: float = Field(..., description="Employer PF contribution")
    pf_admin_charges: float = Field(..., description="PF admin charges")
    esic: float = Field(..., description="Employer ESIC contribution")
    insurance: float = Field(..., description="Insurance premium")
    lwf: float = Field(..., description="Labour Welfare Fund (employer)")

    @field_validator(
        "pf", "pf_admin_charges", "esic", "insurance", "lwf", mode="before"
    )
    @classmethod
    def _non_negative(cls, v, field):
        return _validate_non_negative(v, field)


class EmployeeDeductionInput(BaseModel):
    """Employee-borne deduction components."""

    pf: float = Field(..., description="Employee PF contribution")
    esic: float = Field(..., description="Employee ESIC contribution")
    tds: float = Field(..., description="Tax Deducted at Source")
    lwf: float = Field(..., description="Labour Welfare Fund (employee)")
    professional_tax: float = Field(..., description="Professional tax")

    @field_validator(
        "pf", "esic", "tds", "lwf", "professional_tax", mode="before"
    )
    @classmethod
    def _non_negative(cls, v, field):
        return _validate_non_negative(v, field)


class SalaryCreate(BaseModel):
    """
    Salary payload supplied when creating an employee.

    All amounts are in the employee's currency (default INR) and must be >= 0.
    Cross-field consistency between gross / totals / take-home / CTC is
    enforced with a small tolerance to absorb floating point rounding.
    """

    # Earnings / allowances
    basic: float = Field(..., description="Basic salary")
    hra: float = Field(..., description="House Rent Allowance")
    conv_allowance: float = Field(..., description="Conveyance allowance")
    medical_allowance: float = Field(..., description="Medical allowance")
    other_allowances: float = Field(..., description="Other allowances")
    statutory_bonus: float = Field(
        default=0.0, description="Statutory bonus (Payment of Bonus Act)"
    )
    gross_salary: float = Field(..., description="Sum of all allowances")

    # Deductions
    employer_deduction: EmployerDeductionInput
    employer_total_deduction: float = Field(
        ..., description="Sum of all employer deductions"
    )
    employee_deduction: EmployeeDeductionInput
    employee_total_deduction: float = Field(
        ..., description="Sum of all employee deductions"
    )

    # Net & CTC
    net_take_home: float = Field(
        ..., description="Gross salary minus total employee deductions"
    )
    monthly_ctc: float = Field(
        ..., description="Gross salary plus total employer deductions"
    )
    annual_ctc: float = Field(..., description="Monthly CTC * 12")

    # Optional metadata
    currency: str = Field(default="INR", min_length=3, max_length=3)
    remarks: Optional[str] = Field(default=None, max_length=500)
    effective_from: Optional[date_type] = Field(
        default=None,
        description="Effective start date; defaults to job date_of_joining",
    )
    effective_to: Optional[date_type] = Field(
        default=None,
        description="Effective end date; null means current/active salary",
    )

    @field_validator(
        "basic",
        "hra",
        "conv_allowance",
        "medical_allowance",
        "other_allowances",
        "statutory_bonus",
        "gross_salary",
        "employer_total_deduction",
        "employee_total_deduction",
        "net_take_home",
        "monthly_ctc",
        "annual_ctc",
        mode="before",
    )
    @classmethod
    def _non_negative(cls, v, field):
        return _validate_non_negative(v, field)

    @field_validator("currency", mode="before")
    @classmethod
    def _currency_upper(cls, v):
        if v is None or not str(v).strip():
            return "INR"
        return str(v).strip().upper()

    @field_validator("remarks", mode="before")
    @classmethod
    def _remarks_strip(cls, v):
        if v is None:
            return None
        v = str(v).strip()
        return v or None

    @model_validator(mode="after")
    def _validate_consistency(self):
        # 0. effective_to (if provided) must be after effective_from
        if (
            self.effective_from is not None
            and self.effective_to is not None
            and self.effective_to <= self.effective_from
        ):
            raise ValueError(
                f"effective_to ({self.effective_to}) must be after "
                f"effective_from ({self.effective_from})"
            )

        # 1. Gross = sum of allowances
        gross_calc = (
            self.basic
            + self.hra
            + self.conv_allowance
            + self.medical_allowance
            + self.other_allowances
            + self.statutory_bonus
        )
        if abs(gross_calc - self.gross_salary) > _AMOUNT_TOLERANCE:
            raise ValueError(
                f"gross_salary ({self.gross_salary}) does not match sum of "
                f"allowances ({gross_calc:.2f})"
            )

        # 2. Employer total = sum of employer deductions
        emp_employer_calc = (
            self.employer_deduction.pf
            + self.employer_deduction.pf_admin_charges
            + self.employer_deduction.esic
            + self.employer_deduction.insurance
            + self.employer_deduction.lwf
        )
        if abs(emp_employer_calc - self.employer_total_deduction) > _AMOUNT_TOLERANCE:
            raise ValueError(
                f"employer_total_deduction ({self.employer_total_deduction}) "
                f"does not match sum of employer deductions ({emp_employer_calc:.2f})"
            )

        # 3. Employee total = sum of employee deductions
        emp_employee_calc = (
            self.employee_deduction.pf
            + self.employee_deduction.esic
            + self.employee_deduction.tds
            + self.employee_deduction.lwf
            + self.employee_deduction.professional_tax
        )
        if abs(emp_employee_calc - self.employee_total_deduction) > _AMOUNT_TOLERANCE:
            raise ValueError(
                f"employee_total_deduction ({self.employee_total_deduction}) "
                f"does not match sum of employee deductions ({emp_employee_calc:.2f})"
            )

        # 4. Net take home = gross - employee total deduction
        take_home_calc = self.gross_salary - self.employee_total_deduction
        if abs(take_home_calc - self.net_take_home) > _AMOUNT_TOLERANCE:
            raise ValueError(
                f"net_take_home ({self.net_take_home}) must equal "
                f"gross_salary - employee_total_deduction ({take_home_calc:.2f})"
            )

        # 5. Monthly CTC = gross + employer total deduction
        monthly_ctc_calc = self.gross_salary + self.employer_total_deduction
        if abs(monthly_ctc_calc - self.monthly_ctc) > _AMOUNT_TOLERANCE:
            raise ValueError(
                f"monthly_ctc ({self.monthly_ctc}) must equal "
                f"gross_salary + employer_total_deduction ({monthly_ctc_calc:.2f})"
            )

        # 6. Annual CTC = monthly CTC * 12
        annual_ctc_calc = self.monthly_ctc * 12
        if abs(annual_ctc_calc - self.annual_ctc) > _AMOUNT_TOLERANCE * 12:
            raise ValueError(
                f"annual_ctc ({self.annual_ctc}) must equal "
                f"monthly_ctc * 12 ({annual_ctc_calc:.2f})"
            )

        return self


class SalaryOTPRequest(BaseModel):
    """Optional body for `POST /salary/view/request-otp`. Currently scope is
    fixed to 'all' — kept as a model so we can extend per-employee scope later."""

    scope: str = Field(default="all")

    @field_validator("scope")
    @classmethod
    def _scope_allowed(cls, v: str) -> str:
        if v not in {"all"}:
            raise ValueError("scope must be 'all'")
        return v


class SalaryOTPVerify(BaseModel):
    otp: str = Field(min_length=6, max_length=6)

    @field_validator("otp")
    @classmethod
    def _digits_only(cls, v: str) -> str:
        if not v.isdigit():
            raise ValueError("otp must be 6 digits")
        return v


class EmployeeInfo(BaseModel):
    """Employee basic information"""
    employee_id: int = Field(..., description="Employee ID")
    employee_code: str = Field(..., description="Employee code")
    name: str = Field(..., description="Employee full name")


class JobInfo(BaseModel):
    """Job details information"""
    designation: str = Field(..., description="Designation")
    department: str = Field(..., description="Department")
    division: Optional[str] = Field(None, description="Division")
    branch: Optional[str] = Field(None, description="Branch")


class SalaryBreakdown(BaseModel):
    """Salary component breakdown"""
    base_salary: float = Field(..., description="Base salary")
    hra: float = Field(..., description="HRA")
    da: float = Field(..., description="DA")
    special_allowance: float = Field(..., description="Special allowance")
    gross_salary: float = Field(..., description="Total gross (earnings)")
    pf_deduction: float = Field(..., description="PF deduction")
    tds: float = Field(..., description="TDS")
    total_deductions: float = Field(..., description="Total deductions")
    net_salary: float = Field(..., description="Net salary (gross - deductions)")


class SalaryRecord(BaseModel):
    """Complete salary record response"""
    id: int = Field(..., description="Salary record ID")
    employee: EmployeeInfo = Field(..., description="Employee information")
    job_details: JobInfo = Field(..., description="Job details")
    salary: SalaryBreakdown = Field(..., description="Salary breakdown")
    effective_from: Optional[date_type] = Field(None, description="Effective from date (ISO format)")
    effective_to: Optional[date_type] = Field(None, description="Effective to date (ISO format), null if current")
    currency: str = Field(..., description="Currency code (e.g., INR)")
    is_current: bool = Field(..., description="Whether this is the current/active salary")

from sqlalchemy import (
    TIMESTAMP,
    UUID,
    BigInteger,
    Column,
    Date,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    Numeric,
    SmallInteger,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.schema import Index

from app.database.sqlalchemy_models import (
    AttendanceBase,
    EmployeesBase,
    GeoTrackingBase,
    ProjectsBase,
    ReimbursementBase,
    RolesBase,
    SalaryBase,
)


# Global ID model
# This model is used to store and allocate IDs for all wfms databases
class GlobalID(EmployeesBase):
    __tablename__ = "global_ids"
    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)


# Employee-related models
class Employee(EmployeesBase):
    __tablename__ = "employees"
    __table_args__ = (
        # Indexes for frequently queried fields
        Index("ix_employees_employee_id", "employee_id"),
        Index("ix_employees_email", "email"),
        Index("ix_employees_employee_code", "employee_code"),
    )

    id = Column(
        UUID(as_uuid=True),
        primary_key=True,
        unique=True,
        server_default=text("gen_random_uuid()"),
    )
    employee_id = Column(BigInteger, unique=True, nullable=False)
    employee_code = Column(String, nullable=False)
    email = Column(String, nullable=False)
    first_name = Column(String, nullable=False)
    middle_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    short_name = Column(String, nullable=False)
    phone = Column(String, nullable=False)
    date_of_birth = Column(Date, nullable=True)
    gender = Column(String, nullable=True)
    is_active = Column(SmallInteger, nullable=False, default=1)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    # updated_at = Column(
    #     TIMESTAMP(timezone=True),
    #     nullable=False,
    #     server_default=func.now(),
    #     onupdate=func.now()  # <-- This will auto-update on row update
    # )


class EmployeeDetails(EmployeesBase):
    __tablename__ = "employee_details"
    __table_args__ = (Index("ix_employee_details_employee_id", "employee_id"),)

    id = Column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    employee_id = Column(
        BigInteger, ForeignKey("employees.employee_id"), nullable=False
    )
    fathers_name = Column(String, nullable=True)
    mothers_name = Column(String, nullable=True)
    marital_status = Column(String, nullable=True)
    spouse_name = Column(String, nullable=True)
    alternate_phone = Column(String, nullable=True)
    pan_no = Column(String, nullable=True)
    adhar_no = Column(String, nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=True, server_default=func.now()
    )


class EmployeeAddress(EmployeesBase):
    # this is the table for employee_address
    __tablename__ = "addresses"
    __table_args__ = (Index("ix_addresses_employee_id", "employee_id"),)

    id = Column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    employee_id = Column(
        BigInteger, ForeignKey("employees.employee_id"), nullable=False
    )
    res_no = Column(String, nullable=True)
    res_name = Column(String, nullable=True)
    road_street = Column(String, nullable=True)
    locality_area = Column(String, nullable=True)
    city = Column(String, nullable=True)
    state = Column(String, nullable=True)
    pincode = Column(BigInteger, nullable=True)
    type = Column(String, nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=True, server_default=func.now()
    )


class EmployeeOfficialLocation(EmployeesBase):
    __tablename__ = "employee_official_location"
    __table_args__ = (Index("ix_employee_home_locations_employee_id", "employee_id"),)

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    employee_id = Column(
        BigInteger, ForeignKey("employees.employee_id"), nullable=False
    )
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    is_active = Column(SmallInteger, nullable=False, default=1)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class EmployeeJobDetail(EmployeesBase):
    # this is the table for employees employement details
    __tablename__ = "job_details"
    __table_args__ = (
        Index("ix_job_details_employee_id", "employee_id"),
        Index("ix_job_details_circle_id", "circle_id"),
        Index("ix_job_details_reporting_manager", "reporting_manager"),
        Index("ix_job_details_is_active", "is_active"),
        Index(
            "ix_job_details_active",
            "employee_id",
            "is_active",
            postgresql_where=text("is_active = 1"),
        ),
    )

    id = Column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    employee_id = Column(
        BigInteger, ForeignKey("employees.employee_id"), nullable=False
    )
    designation = Column(String, nullable=False)
    circle_id = Column(
        BigInteger, nullable=False, comment="References circles.id in projects DB"
    )
    branch = Column(String, nullable=False)
    department = Column(String, nullable=False)
    division = Column(String, nullable=False)
    reporting_manager = Column(
        BigInteger,
        ForeignKey("employees.employee_id"),
        nullable=True,
        comment="References employee_id of reporting manager in employees table",
    )
    date_of_joining = Column(Date, nullable=False)
    date_of_leaving = Column(Date, nullable=True)
    is_active = Column(
        SmallInteger,
        nullable=False,
        server_default="1",
        comment="1=Active/Current, 0=Inactive/Historical",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=True, server_default=func.now()
    )


class NotificationToken(EmployeesBase):
    __tablename__ = "notification_tokens"
    __table_args__ = (
        Index("ix_notification_tokens_employee_id", "employee_id"),
        Index("ix_notification_tokens_device_type", "device_type"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    employee_id = Column(
        BigInteger, ForeignKey("employees.employee_id"), nullable=False
    )
    token = Column(Text, nullable=False)
    device_type = Column(String, nullable=True)  # e.g., 'android', 'ios', 'web'
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=True, server_default=func.now()
    )


# ==================== SALARY MANAGEMENT MODELS ====================
# Database Design:
# 1. employee_salaries - Master salary record with totals and encryption metadata
# 2. salary_allowances - Earnings/Allowance components (Basic, HRA, etc.)
# 3. salary_deductions - Deduction components (PF, ESIC, TDS, etc.)
# This normalized design allows flexibility and maintains audit trail


class EmployeeSalary(SalaryBase):
    """Master employee salary record with effective dating and encryption.

    Stores salary header information, calculated totals, and encryption metadata.
    Actual component values are stored in salary_allowances and salary_deductions tables.

    Encryption Strategy:
    - Each salary record has its own DEK (Data Encryption Key)
    - DEK is wrapped/encrypted using KEK (Key Encryption Key) stored in KMS
    - Component amounts in child tables reference this encryption metadata
    """

    __tablename__ = "employee_salaries"
    __table_args__ = (
        Index("ix_employee_salaries_employee_id", "employee_id"),
        Index("ix_employee_salaries_is_active", "is_active"),
        Index(
            "ix_employee_salaries_active",
            "employee_id",
            "is_active",
            postgresql_where=text("is_active = 1"),
        ),
        Index("ix_employee_salaries_effective_from", "effective_from"),
        Index("ix_employee_salaries_kek_key_id", "kek_key_id"),  # For key rotation
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    employee_id = Column(
        BigInteger,
        nullable=False,
        comment="Reference to employees.employee_id (cross-database FK)",
    )

    # Effective dating for salary revisions
    effective_from = Column(
        Date, nullable=False, comment="Salary effective start date"
    )
    effective_to = Column(
        Date, nullable=True, comment="NULL indicates current/active salary"
    )
    is_active = Column(
        SmallInteger,
        nullable=False,
        server_default="1",
        comment="1=Active/Current, 0=Inactive/Historical",
    )

    # Currency
    currency = Column(String(3), nullable=False, server_default="INR")

    # Calculated totals (stored encrypted)
    gross_salary_enc = Column(
        LargeBinary, nullable=False, comment="Encrypted gross salary (sum of allowances)"
    )
    employer_deductions_total_enc = Column(
        LargeBinary,
        nullable=False,
        comment="Encrypted total employer deductions (PF, ESIC, etc.)",
    )
    employee_deductions_total_enc = Column(
        LargeBinary,
        nullable=False,
        comment="Encrypted total employee deductions (PF, TDS, etc.)",
    )
    take_home_enc = Column(
        LargeBinary,
        nullable=False,
        comment="Encrypted take home = Gross - Employee Deductions",
    )
    ctc_monthly_enc = Column(
        LargeBinary,
        nullable=False,
        comment="Encrypted monthly CTC = Gross + Employer Deductions",
    )
    ctc_annual_enc = Column(
        LargeBinary,
        nullable=False,
        comment="Encrypted annual CTC = Monthly CTC * 12",
    )

    # Envelope encryption metadata
    kek_key_id = Column(
        String(500),
        nullable=False,
        comment="Reference to KEK in KMS (AWS KMS ARN, Azure Key Vault ID, etc.)",
    )
    dek_wrapped = Column(
        LargeBinary,
        nullable=False,
        comment="DEK encrypted by KEK; unwrap via KMS to get plaintext DEK",
    )
    enc_version = Column(
        Integer,
        nullable=False,
        server_default="1",
        comment="Encryption format version for migration/rotation support",
    )
    enc_alg = Column(
        String(50),
        nullable=False,
        server_default="AES-256-GCM",
        comment="Encryption algorithm (AES-256-GCM)",
    )

    # Metadata
    remarks_enc = Column(
        LargeBinary, nullable=True, comment="Encrypted salary revision remarks/reason"
    )
    created_by = Column(BigInteger, nullable=True, comment="User who created record")
    updated_by = Column(BigInteger, nullable=True, comment="User who last updated")

    # Audit timestamps
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class SalaryAllowance(SalaryBase):
    """Salary allowance/earnings components for each employee salary.

    Stores individual allowance components like Basic, HRA, Conveyance, Medical, etc.
    ALL sensitive fields are encrypted for maximum security.
    Uses parent salary record's DEK/KEK for encryption.
    """

    __tablename__ = "salary_allowances"
    __table_args__ = (
        Index("ix_salary_allowances_salary_id", "salary_id"),
        Index("ix_salary_allowances_component_type", "component_type"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    salary_id = Column(
        BigInteger,
        ForeignKey("employee_salaries.id", ondelete="CASCADE"),
        nullable=False,
        comment="Reference to employee_salaries.id",
    )

    # Component identification (type is unencrypted for querying/aggregation)
    component_type = Column(
        String(50),
        nullable=False,
        comment="Type: BASIC, HRA, CONVEYANCE, MEDICAL, OTHER (unencrypted for queries)",
    )
    
    # Encrypted component details
    component_name_enc = Column(
        LargeBinary, nullable=False, comment="Encrypted display name (e.g., 'House Rent Allowance')"
    )
    description_enc = Column(
        LargeBinary, nullable=True, comment="Encrypted additional description"
    )

    # Encrypted amount
    amount_enc = Column(
        LargeBinary, nullable=False, comment="Encrypted allowance amount"
    )

    # Percentage fields
    is_percentage_based = Column(
        SmallInteger,
        nullable=False,
        server_default="0",
        comment="1=Calculated as % of basic, 0=Fixed amount",
    )
    percentage_enc = Column(
        LargeBinary,
        nullable=True,
        comment="Encrypted percentage of basic salary (if is_percentage_based=1)",
    )

    # Taxability (operational flag, not encrypted)
    is_taxable = Column(
        SmallInteger,
        nullable=False,
        server_default="1",
        comment="1=Taxable, 0=Non-taxable",
    )

    # Audit
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class SalaryDeduction(SalaryBase):
    """Salary deduction components for employer and employee.

    Stores both employer and employee deductions like PF, ESIC, TDS, etc.
    Distinguishes between employer-borne and employee-borne deductions.
    ALL sensitive fields are encrypted for maximum security.
    Uses parent salary record's DEK/KEK for encryption.
    """

    __tablename__ = "salary_deductions"
    __table_args__ = (
        Index("ix_salary_deductions_salary_id", "salary_id"),
        Index("ix_salary_deductions_component_type", "component_type"),
        Index("ix_salary_deductions_deduction_category", "deduction_category"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    salary_id = Column(
        BigInteger,
        ForeignKey("employee_salaries.id", ondelete="CASCADE"),
        nullable=False,
        comment="Reference to employee_salaries.id",
    )

    # Deduction category (unencrypted for querying)
    deduction_category = Column(
        String(20),
        nullable=False,
        comment="EMPLOYER or EMPLOYEE - who bears this deduction",
    )

    # Component identification (type is unencrypted for querying/aggregation)
    component_type = Column(
        String(50),
        nullable=False,
        comment="Type: PF, ESIC, TDS, LWF, PTAX, INSURANCE, PF_ADMIN (unencrypted for queries)",
    )
    
    # Encrypted component details
    component_name_enc = Column(
        LargeBinary,
        nullable=False,
        comment="Encrypted display name (e.g., 'Provident Fund', 'Professional Tax')",
    )
    description_enc = Column(
        LargeBinary, nullable=True, comment="Encrypted additional description"
    )

    # Encrypted amount
    amount_enc = Column(
        LargeBinary, nullable=False, comment="Encrypted deduction amount"
    )

    # Calculation fields
    is_percentage_based = Column(
        SmallInteger,
        nullable=False,
        server_default="0",
        comment="1=Calculated as % of gross/basic, 0=Fixed amount",
    )
    percentage_enc = Column(
        LargeBinary, nullable=True, comment="Encrypted percentage for calculation (if applicable)"
    )
    calculation_base = Column(
        String(20),
        nullable=True,
        comment="Calculation base: BASIC, GROSS, CTC (if percentage-based)",
    )

    # Statutory/Compliance
    is_statutory = Column(
        SmallInteger,
        nullable=False,
        server_default="0",
        comment="1=Statutory (PF, ESIC), 0=Voluntary",
    )

    # Audit
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


# Role-related models
class Role(RolesBase):
    __tablename__ = "roles"
    __table_args__ = (
        Index("ix_roles_role_name", "role_name"),
        Index("ix_roles_created_by", "created_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    role_name = Column(String, nullable=False)
    description = Column(String, nullable=True)
    is_active = Column(SmallInteger, nullable=False, default=1)
    # References employees.employee_id in employees DB
    created_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class Feature(RolesBase):
    __tablename__ = "features"
    __table_args__ = (
        Index("ix_features_feature_name", "feature_name"),
        Index("ix_features_feature_code", "feature_code"),  # <-- Add index for code
        Index("ix_features_created_by", "created_by"),
        Index("ix_features_parent_feature_id", "parent_feature_id"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    feature_code = Column(
        String,
        unique=True,
        nullable=False,
        comment="Immutable code for feature, use for permissions",
    )
    feature_name = Column(String, nullable=False)
    parent_feature_id = Column(
        BigInteger,
        ForeignKey("features.id"),
        nullable=True,
        comment="Self-FK. NULL = top-level feature; otherwise points to the parent Feature row (e.g. a dashboard KPI references the Dashboard feature).",
    )
    is_active = Column(SmallInteger, nullable=False, default=1)
    # References employees.employee_id in employees DB
    created_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class AccessLevel(RolesBase):
    __tablename__ = "access_levels"
    __table_args__ = (
        Index("ix_access_levels_access_level", "access_level"),
        Index("ix_access_levels_created_by", "created_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    access_level = Column(String, nullable=False)
    is_active = Column(SmallInteger, nullable=False, default=1)
    # References employees.employee_id in employees DB
    created_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class RolePermission(RolesBase):
    __tablename__ = "role_permissions"
    __table_args__ = (
        Index("ix_role_permissions_role_id", "role_id"),
        Index("ix_role_permissions_feature_id", "feature_id"),
        Index("ix_role_permissions_access_id", "access_id"),
        Index("ix_role_permissions_assigned_by", "assigned_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    role_id = Column(BigInteger, ForeignKey("roles.id"), nullable=False)
    feature_id = Column(BigInteger, ForeignKey("features.id"), nullable=False)
    access_id = Column(BigInteger, ForeignKey("access_levels.id"), nullable=False)
    is_active = Column(SmallInteger, nullable=False, default=1)
    # References employees.employee_id in employees DB
    assigned_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class EmployeeRole(RolesBase):
    __tablename__ = "employee_roles"
    __table_args__ = (
        Index("ix_employee_roles_employee_id", "employee_id"),
        Index("ix_employee_roles_role_id", "role_id"),
        Index("ix_employee_roles_assigned_by", "assigned_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    # References employees.employee_id in employees DB
    employee_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    role_id = Column(BigInteger, ForeignKey("roles.id"), nullable=False)
    is_active = Column(SmallInteger, nullable=False, default=1)
    # References employees.employee_id in employees DB
    assigned_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class Client(ProjectsBase):
    __tablename__ = "clients"
    __table_args__ = (
        Index("ix_clients_company_name", "company_name"),
        Index("ix_clients_gst_number", "gst_number"),
        Index("ix_clients_added_by", "added_by"),
        Index("ix_clients_zoho_contact_id", "zoho_contact_id"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    company_name = Column(String, nullable=False)
    display_name = Column(String, nullable=False)  # short form, e.g., RL for Reliance
    gst_number = Column(String, nullable=False)
    state = Column(String, nullable=False)  # state
    address = Column(String, nullable=False)
    alternate_address = Column(String, nullable=True)
    is_active = Column(SmallInteger, nullable=False, default=1)
    # References employees.employee_id in employees DB
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    zoho_contact_id = Column(
        String,
        nullable=True,
        comment="Zoho Books contact_id once linked via sync. NULL = WFMS-only row.",
    )
    zoho_synced_at = Column(
        TIMESTAMP(timezone=True),
        nullable=True,
        comment="Timestamp of last successful sync from Zoho",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class ClientZohoSyncLog(ProjectsBase):
    """
    Audit trail for Zoho Books client (customer) sync runs.
    Powers the 'Last sync 2h ago' tile on the Clients page and gives ops a
    debugging trail. Co-located with the clients table in projects DB.
    """

    __tablename__ = "client_zoho_sync_logs"
    __table_args__ = (
        Index("ix_client_zoho_sync_logs_started_at", "started_at"),
        Index("ix_client_zoho_sync_logs_status", "status"),
        Index("ix_client_zoho_sync_logs_triggered_by", "triggered_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    sync_type = Column(
        SmallInteger,
        nullable=False,
        comment="1=Full, 2=Incremental, 3=Single, 4=Webhook",
    )
    triggered_by = Column(
        BigInteger,
        nullable=True,
        comment="References employees.employee_id; NULL for scheduled/system runs",
    )
    started_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    status = Column(
        SmallInteger,
        nullable=False,
        default=1,
        comment="1=Running, 2=Success, 3=Failed, 4=Partial",
    )
    clients_fetched = Column(Integer, nullable=False, default=0)
    clients_created = Column(Integer, nullable=False, default=0)
    clients_updated = Column(Integer, nullable=False, default=0)
    clients_skipped = Column(
        Integer,
        nullable=False,
        default=0,
        comment="Zoho contacts skipped (no GST, or didn't pass filter)",
    )
    clients_failed = Column(Integer, nullable=False, default=0)
    error_message = Column(Text, nullable=True)
    error_payload = Column(
        Text, nullable=True, comment="Full error JSON as text for debugging"
    )


# Project-related models
class Circle(ProjectsBase):
    __tablename__ = "circles"
    __table_args__ = (
        Index("ix_circles_code", "code"),
        Index("ix_circles_added_by", "added_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    code = Column(String, nullable=False)
    name = Column(String, nullable=False)
    is_active = Column(SmallInteger, default=1, nullable=False)
    # References employees.employee_id in employees DB
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class Project(ProjectsBase):
    __tablename__ = "projects"
    __table_args__ = (
        Index("ix_projects_client_id", "client_id"),
        Index("ix_projects_added_by", "added_by"),
        Index("ix_projects_zoho_tag_option_id", "zoho_tag_option_id"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    name = Column(String, nullable=False)
    # Nullable: projects imported from Zoho via reporting tags arrive with
    # NULL client_id until an admin assigns the real client via
    # POST /project/{id}/assign-client. Native (WFMS-created) projects
    # continue to require client_id at creation time.
    client_id = Column(BigInteger, ForeignKey("clients.id"), nullable=True)
    is_active = Column(SmallInteger, nullable=False, default=1)
    # References employees.employee_id in employees DB
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    zoho_tag_option_id = Column(
        String,
        nullable=True,
        comment="Zoho Books reporting-tag option_id once linked via sync. NULL = WFMS-only row.",
    )
    zoho_tag_id = Column(
        String,
        nullable=True,
        comment="Zoho Books parent reporting-tag id (e.g. the 'End Customer' tag's id)",
    )
    zoho_synced_at = Column(
        TIMESTAMP(timezone=True),
        nullable=True,
        comment="Timestamp of last successful sync from Zoho",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class ProjectZohoSyncLog(ProjectsBase):
    """
    Audit trail for Zoho Books project (End Customer reporting tag) sync runs.
    Powers the 'Last sync 2h ago' tile on the Projects page and gives ops
    a debugging trail. Co-located with the projects table in projects DB.
    """

    __tablename__ = "project_zoho_sync_logs"
    __table_args__ = (
        Index("ix_project_zoho_sync_logs_started_at", "started_at"),
        Index("ix_project_zoho_sync_logs_status", "status"),
        Index("ix_project_zoho_sync_logs_triggered_by", "triggered_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    sync_type = Column(
        SmallInteger,
        nullable=False,
        comment="1=Full, 2=Incremental, 3=Single, 4=Webhook",
    )
    triggered_by = Column(
        BigInteger,
        nullable=True,
        comment="References employees.employee_id; NULL for scheduled/system runs",
    )
    started_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    status = Column(
        SmallInteger,
        nullable=False,
        default=1,
        comment="1=Running, 2=Success, 3=Failed, 4=Partial",
    )
    projects_fetched = Column(Integer, nullable=False, default=0)
    projects_created = Column(Integer, nullable=False, default=0)
    projects_updated = Column(Integer, nullable=False, default=0)
    projects_failed = Column(Integer, nullable=False, default=0)
    error_message = Column(Text, nullable=True)
    error_payload = Column(
        Text, nullable=True, comment="Full error JSON as text for debugging"
    )


# Create a table for project circles


class ProjectCircle(ProjectsBase):
    __tablename__ = "project_circles"
    __table_args__ = (
        Index("ix_project_circles_project_id", "project_id"),
        Index("ix_project_circles_circle_id", "circle_id"),
        Index("ix_project_circles_added_by", "added_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    project_id = Column(BigInteger, ForeignKey("projects.id"), nullable=False)
    circle_id = Column(BigInteger, ForeignKey("circles.id"), nullable=False)
    is_active = Column(SmallInteger, nullable=False, default=1)
    # References employees.employee_id in employees DB
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class Site(ProjectsBase):
    __tablename__ = "sites"
    __table_args__ = (
        Index("ix_sites_circle_id", "circle_id"),
        Index("ix_sites_site_id", "site_id"),
        Index("ix_sites_added_by", "added_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    circle_id = Column(BigInteger, ForeignKey("circles.id"), nullable=False)
    site_id = Column(String, nullable=False)
    name = Column(String, nullable=False)
    address = Column(String, nullable=False)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    is_active = Column(SmallInteger, nullable=False, default=1)
    # References employees.employee_id in employees DB
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class ProjectSite(ProjectsBase):
    __tablename__ = "project_sites"
    __table_args__ = (
        Index("ix_project_sites_project_id", "project_id"),
        Index("ix_project_sites_site_id", "site_id"),
        Index("ix_project_sites_added_by", "added_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    project_id = Column(BigInteger, ForeignKey("projects.id"), nullable=False)
    site_id = Column(BigInteger, ForeignKey("sites.id"), nullable=False)
    is_active = Column(SmallInteger, nullable=False, default=1)
    # References employees.employee_id in employees DB
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class Type(ProjectsBase):
    __tablename__ = "types"
    __table_args__ = (
        Index("ix_types_name", "name"),
        Index("ix_types_added_by", "added_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    name = Column(String, nullable=False)
    is_active = Column(SmallInteger, nullable=False, default=1)
    # References employees.employee_id in employees DB
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class Activity(ProjectsBase):
    __tablename__ = "activities"
    __table_args__ = (
        Index("ix_activities_name", "name"),
        Index("ix_activities_added_by", "added_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    name = Column(String, nullable=False)
    is_active = Column(SmallInteger, nullable=False, default=1)
    # References employees.employee_id in employees DB
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )



# OutStationAttendanceLogs table for normalized On Duty workflow
class OutStationAttendanceLogs(AttendanceBase):
    __tablename__ = "outstation_attendance_logs"
    __table_args__ = (
        Index("ix_outstation_attendance_logs_employee_id", "employee_id"),
        Index("ix_outstation_attendance_logs_from_date", "from_date"),
        Index("ix_outstation_attendance_logs_to_date", "to_date"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    employee_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    from_date = Column(Date, nullable=False)
    to_date = Column(Date, nullable=False)
    location = Column(String, nullable=True)
    remarks = Column(String, nullable=True)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())


# Attendance table with out_att_id FK to OutStationAttendanceLogs
class Attendance(AttendanceBase):
    __tablename__ = "attendance"
    __table_args__ = (
        Index("ix_attendance_employee_id", "employee_id"),
        Index("ix_attendance_status", "status"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    employee_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    leave_id = Column(
        BigInteger,
        nullable=True,
        comment="References leave_applications.id in attendance DB",
    )
    out_att_id = Column(
        BigInteger,
        nullable=True,
        comment="References outstation_attendance_logs.id in attendance DB",
    )
    checkin_time = Column(TIMESTAMP(timezone=True), nullable=True)
    checkin_latitude = Column(Float, nullable=True)
    checkin_longitude = Column(Float, nullable=True)
    checkout_time = Column(TIMESTAMP(timezone=True), nullable=True)
    checkout_latitude = Column(Float, nullable=True)
    checkout_longitude = Column(Float, nullable=True)
    
    status = Column(
        SmallInteger, nullable=True, default=0
    )  # 0=pending, 1=present, 2=absent
    employee_remarks = Column(String, nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class LeaveApplication(AttendanceBase):
    __tablename__ = "leave_applications"
    __table_args__ = (
        Index("ix_leave_applications_employee_id", "employee_id"),
        Index("ix_leave_applications_type", "type"),
        Index("ix_leave_applications_from_date", "from_date"),
        Index("ix_leave_applications_to_date", "to_date"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    employee_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    type = Column(String, nullable=False, comment="Type of leave (Sick, Casual)")
    from_date = Column(Date, nullable=False)
    to_date = Column(Date, nullable=False)
    reason = Column(String, nullable=True)
    attachment = Column(String, nullable=True, comment="File path for attachment")
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class AttendanceApproval(AttendanceBase):
    __tablename__ = "attendance_approvals"
    __table_args__ = (
        Index("ix_attendance_approvals_attendance_id", "attendance_id"),
        Index("ix_attendance_approvals_employee_id", "employee_id"),
        Index("ix_attendance_approvals_approver_id", "approver_id"),
        Index("ix_attendance_approvals_status", "status"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    attendance_id = Column(BigInteger, ForeignKey("attendance.id"), nullable=False)
    employee_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    approver_id = Column(BigInteger, nullable=False)  # employee_id of HR
    status = Column(
        SmallInteger, nullable=False
    )  # 1=present, 2=absent, 3=sick leave, 4=idle
    approved_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    step = Column(String, nullable=True)
    remarks = Column(String, nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class PurchaseOrder(ProjectsBase):
    """
    Holds BOTH client POs (synced from Zoho Sales Orders) and vendor POs
    (synced from Zoho Purchase Orders). Discriminator: exactly one of
    `client_id` / `vendor_id` is set per row (DB CHECK constraint
    ck_purchase_orders_kind_exclusive enforces this).

    - Client PO row : client_id set, vendor_id NULL, zoho_salesorder_id set
    - Vendor PO row : vendor_id set, client_id NULL, zoho_purchaseorder_id set
    """

    __tablename__ = "purchase_orders"
    __table_args__ = (
        Index("ix_purchase_orders_po_number", "po_number"),
        Index("ix_purchase_orders_client_id", "client_id"),
        Index("ix_purchase_orders_project_id", "project_id"),
        Index("ix_purchase_orders_is_active", "is_active"),
        Index("ix_purchase_orders_zoho_salesorder_id", "zoho_salesorder_id"),
        Index("ix_purchase_orders_vendor_id", "vendor_id"),
        Index(
            "ix_purchase_orders_zoho_purchaseorder_id", "zoho_purchaseorder_id"
        ),
        Index(
            "ix_purchase_orders_parent_client_po_id", "parent_client_po_id"
        ),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    po_number = Column(String, nullable=False, unique=True)
    work_order_number = Column(String, nullable=True)
    field_order = Column(String, nullable=True)
    po_date = Column(Date, nullable=True)
    # Nullable: vendor POs (synced from Zoho /purchaseorders) leave this NULL.
    client_id = Column(BigInteger, ForeignKey("clients.id"), nullable=True)
    vendor_id = Column(
        BigInteger,
        nullable=True,
        comment=(
            "References vendors.id in employees DB (cross-DB, no FK). "
            "Set when this row is a vendor PO synced from Zoho /purchaseorders."
        ),
    )
    project_id = Column(BigInteger, ForeignKey("projects.id"), nullable=False)
    quantity = Column(Integer, nullable=True)
    valid_from = Column(Date, nullable=True)
    valid_to = Column(Date, nullable=True)
    location = Column(String, nullable=True)
    is_milestone_po = Column(SmallInteger, nullable=True, default=0)  # 0=no, 1=yes
    created_by = Column(
        BigInteger,
        nullable=True,
        comment="References employees.employee_id in employees DB (cross-DB, no FK)",
    )
    zoho_salesorder_id = Column(
        String,
        nullable=True,
        comment="Zoho Books salesorder_id once linked via sync. NULL = WFMS-only row.",
    )
    zoho_purchaseorder_id = Column(
        String,
        nullable=True,
        comment="Zoho Books purchaseorder_id once linked via vendor PO sync. NULL = not synced from Zoho PO.",
    )
    zoho_total_amount = Column(
        Numeric(14, 2),
        nullable=True,
        comment=(
            "Captured at sync time from Zoho salesorder.sub_total / "
            "purchaseorder.sub_total. assign_types_activities_to_po validates "
            "sum(POTypeActivity.amount) * purchase_orders.quantity == "
            "zoho_total_amount (activity amounts are per-unit; Zoho stores the "
            "line total). NULL on WFMS-native POs (no Zoho document to "
            "validate against)."
        ),
    )
    parent_client_po_id = Column(
        BigInteger,
        ForeignKey("purchase_orders.id"),
        nullable=True,
        comment=(
            "Self-FK. Set on vendor PO rows converted from a client SO in "
            "Zoho — resolved from purchaseorder.reference_number == "
            "client_po.po_number. NULL for client POs and orphan vendor POs."
        ),
    )
    zoho_synced_at = Column(
        TIMESTAMP(timezone=True),
        nullable=True,
        comment="Timestamp of last successful sync from Zoho",
    )

    is_active = Column(
        SmallInteger,
        nullable=False,
        default=1,
        comment="Soft-delete flag. 1=active, 0=deleted",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class POLineItem(ProjectsBase):
    """
    One row per Zoho document line item (Sales Order OR Purchase Order),
    mirrored at sync time onto the WFMS purchase_orders row.

    Both client POs (synced from Zoho SOs) and vendor POs (synced from Zoho
    POs) live in the same purchase_orders table, so they share this child
    table. Rows are keyed by (purchase_order_id, zoho_line_item_id) so a
    re-sync updates the same row in place — ids stay stable for future
    linkage (e.g. line item → WFMS type/activity/item). Lines that vanish
    from the Zoho document are soft-deactivated (is_active=0), never
    hard-deleted.

    This is a read-only mirror of Zoho line data — WFMS does not edit it.
    The amounts directors enter against types/activities still live on
    POTypeActivity; this table just records what Zoho actually billed.
    """

    __tablename__ = "po_line_items"
    __table_args__ = (
        Index("ix_po_line_items_purchase_order_id", "purchase_order_id"),
        Index("ix_po_line_items_zoho_line_item_id", "zoho_line_item_id"),
        Index("ix_po_line_items_zoho_item_id", "zoho_item_id"),
        Index("ix_po_line_items_is_active", "is_active"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    purchase_order_id = Column(
        BigInteger, ForeignKey("purchase_orders.id"), nullable=False
    )
    zoho_line_item_id = Column(
        String,
        nullable=True,
        comment="Zoho line_items[].line_item_id — stable key for re-sync matching.",
    )
    zoho_item_id = Column(
        String,
        nullable=True,
        comment="Zoho line_items[].item_id (catalog item). NULL for ad-hoc lines.",
    )
    item_name = Column(String, nullable=True, comment="Zoho line item name")
    description = Column(Text, nullable=True)
    quantity = Column(Numeric(14, 2), nullable=True)
    rate = Column(
        Numeric(14, 2), nullable=True, comment="Per-unit rate from Zoho"
    )
    amount = Column(
        Numeric(14, 2),
        nullable=True,
        comment="Line total from Zoho (item_total) = rate × quantity, pre-tax.",
    )
    is_active = Column(
        SmallInteger,
        nullable=False,
        default=1,
        comment="1=present in latest Zoho sync, 0=line removed from Zoho doc",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class POZohoSyncLog(ProjectsBase):
    """
    Audit trail for Zoho Books PO (Sales Order) sync runs.
    Powers the 'Last sync 2h ago' tile on the PO page and gives ops a
    debugging trail. Co-located with the purchase_orders table in projects DB.
    """

    __tablename__ = "po_zoho_sync_logs"
    __table_args__ = (
        Index("ix_po_zoho_sync_logs_started_at", "started_at"),
        Index("ix_po_zoho_sync_logs_status", "status"),
        Index("ix_po_zoho_sync_logs_triggered_by", "triggered_by"),
        Index("ix_po_zoho_sync_logs_po_kind", "po_kind"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    po_kind = Column(
        SmallInteger,
        nullable=False,
        default=1,
        comment="1=client/SO sync, 2=vendor/PO sync",
    )
    sync_type = Column(
        SmallInteger,
        nullable=False,
        comment="1=Full, 2=Incremental, 3=Single, 4=Webhook",
    )
    triggered_by = Column(
        BigInteger,
        nullable=True,
        comment="References employees.employee_id; NULL for scheduled/system runs",
    )
    started_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    status = Column(
        SmallInteger,
        nullable=False,
        default=1,
        comment="1=Running, 2=Success, 3=Failed, 4=Partial",
    )
    pos_fetched = Column(Integer, nullable=False, default=0)
    pos_created = Column(Integer, nullable=False, default=0)
    pos_updated = Column(Integer, nullable=False, default=0)
    pos_skipped = Column(
        Integer,
        nullable=False,
        default=0,
        comment="Zoho SOs skipped (no tag, missing client/project link, missing circle, etc.)",
    )
    pos_failed = Column(Integer, nullable=False, default=0)
    error_message = Column(Text, nullable=True)
    error_payload = Column(
        Text, nullable=True, comment="Full error JSON as text for debugging"
    )


class POCircle(ProjectsBase):
    __tablename__ = "po_circles"
    __table_args__ = (
        Index("ix_po_circles_purchase_order_id", "purchase_order_id"),
        Index("ix_po_circles_circle_id", "circle_id"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    purchase_order_id = Column(
        BigInteger, ForeignKey("purchase_orders.id"), nullable=False
    )
    circle_id = Column(BigInteger, ForeignKey("circles.id"), nullable=False)
    is_active = Column(SmallInteger, nullable=False, default=1)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class POType(ProjectsBase):
    __tablename__ = "po_types"
    __table_args__ = (
        Index("ix_po_types_purchase_order_id", "purchase_order_id"),
        Index("ix_po_types_type_id", "type_id"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    purchase_order_id = Column(
        BigInteger, ForeignKey("purchase_orders.id"), nullable=False
    )
    type_id = Column(BigInteger, ForeignKey("types.id"), nullable=False)
    is_active = Column(SmallInteger, nullable=False, default=1)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),  # This will auto-update on row update
    )


class POTypeActivity(ProjectsBase):
    __tablename__ = "po_type_activities"
    __table_args__ = (
        Index("ix_po_type_activities_po_type_id", "po_type_id"),
        Index("ix_po_type_activities_activity_id", "activity_id"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    # purchase_order_id = Column(
    #     BigInteger, ForeignKey("purchase_orders.id"), nullable=False
    # )
    # type_id = Column(BigInteger, ForeignKey("types.id"), nullable=False)
    po_type_id = Column(BigInteger, ForeignKey("po_types.id"), nullable=False)
    activity_id = Column(BigInteger, ForeignKey("activities.id"), nullable=False)
    is_active = Column(SmallInteger, nullable=False, default=1)
    amount = Column(Float, nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class POApproval(ProjectsBase):
    __tablename__ = "po_approvals"
    __table_args__ = (
        Index("ix_po_approvals_po_id", "po_id"),
        Index("ix_po_approvals_approver_id", "approver_id"),
        Index("ix_po_approvals_status", "status"),
        Index("ix_po_approvals_step", "step"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    po_id = Column(
        BigInteger,
        ForeignKey("purchase_orders.id"),
        nullable=False,
        comment="References purchase_orders.id in projects DB",
    )
    step = Column(String, nullable=False)  # "FINANCE"
    approver_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    status = Column(
        SmallInteger, nullable=False, default=0
    )  # 0=pending, 1=approved, 2=rejected
    remarks = Column(String, nullable=True)
    approved_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class WorkSite(AttendanceBase):
    __tablename__ = "work_sites"
    __table_args__ = (
        Index("ix_work_sites_purchase_order_id", "purchase_order_id"),
        Index("ix_work_sites_project_id", "project_id"),
        Index("ix_work_sites_circle_id", "circle_id"),
        Index("ix_work_sites_site_id", "site_id"),
        Index("ix_work_sites_status", "status"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    purchase_order_id = Column(
        BigInteger,
        nullable=False,
        comment="References purchase_orders.id in projects DB",
    )
    project_id = Column(
        BigInteger, nullable=False, comment="References projects.id in projects DB"
    )
    circle_id = Column(
        BigInteger, nullable=False, comment="References circles.id in projects DB"
    )
    site_id = Column(
        BigInteger, nullable=False, comment="References sites.id in projects DB"
    )
    status = Column(SmallInteger, nullable=False, default=1)
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class WorkSiteActivity(AttendanceBase):
    __tablename__ = "work_site_activities"
    __table_args__ = (
        Index("ix_work_site_activities_work_site_id", "work_site_id"),
        Index("ix_work_site_activities_type_id", "type_id"),
        Index("ix_work_site_activities_activity_id", "activity_id"),
        Index("ix_work_site_activities_status", "status"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    work_site_id = Column(BigInteger, ForeignKey("work_sites.id"), nullable=False)
    type_id = Column(
        BigInteger, nullable=False, comment="References types.id in projects DB"
    )
    activity_id = Column(
        BigInteger, nullable=False, comment="References activities.id in projects DB"
    )
    # po_type_activity_id = Column(
    #     BigInteger,
    #     nullable=False,
    #     comment="References po_type_activities.id in projects DB",
    # )
    status = Column(SmallInteger, nullable=False, default=1)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class AssignWork(AttendanceBase):
    __tablename__ = "work_assignments"
    __table_args__ = (
        Index("ix_work_assignments_employee_id", "employee_id"),
        Index("ix_work_assignments_work_id", "work_id"),
        Index("ix_work_assignments_work_site_id", "work_site_id"),
        Index("ix_work_assignments_status", "status"),
        Index("ix_work_assignments_wd_status", "wd_status"),
        Index("ix_work_assignments_wcc_status", "wcc_status"),
        Index("ix_work_assignments_invoice_status", "invoice_status"),
        Index("ix_work_assignments_assigned_by", "assigned_by"),
        Index("ix_work_assignments_team_id", "team_id"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    employee_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    work_id = Column(BigInteger, ForeignKey("work_site_activities.id"), nullable=False)
    team_id = Column(
        String(40),
        nullable=True,
        comment="Groups multiple work_assignments assigned together as a team; NULL for individual assignments. Format: TEAM-YYYYMMDDHHMMSS-XXXXXX",
    )
    work_site_id = Column(
        BigInteger,
        ForeignKey("work_sites.id"),
        nullable=False,
        comment="Denormalized for fast joins",
    )  
    status = Column(SmallInteger, nullable=False, default=1)

    # Work-done (WD) lifecycle snapshot for this assignment (billing-oriented)
    # 0=DRAFT/NOT_SUBMITTED, 1=SUBMITTED, 2=APPROVED, 3=REJECTED, 4=CANCELLED
    wd_status = Column(SmallInteger, nullable=True, default=0)
    wd_current_submission_id = Column(
        BigInteger,
        ForeignKey("work_done_submissions.id"),
        nullable=True,
        comment="References latest work_done_submissions.id for this assignment",
    )
    
    # WCC (Work Completion Certificate) lifecycle snapshot for this assignment
    # 0=NOT_READY, 1=READY_FOR_SUBMISSION, 2=SUBMITTED, 3=ACCEPTED, 4=REJECTED, 5=REJECTED_WITH_AMENDMENT
    wcc_status = Column(SmallInteger, nullable=True, default=0)
    wcc_current_id = Column(
        BigInteger,
        ForeignKey("wcc_submissions.id"),
        nullable=True,
        comment="References latest wcc_submissions.id for this assignment",
    )
    
    # Invoice lifecycle snapshot for this assignment
    # 1=SUBMITTED, 2=ACCEPTED, 3=REJECTED, 4=PAID
    invoice_status = Column(SmallInteger, nullable=True, default=0)
    invoice_current_id = Column(
        BigInteger,
        ForeignKey("invoice_submissions.id"),
        nullable=True,
        comment="References latest invoice_submissions.id for this assignment",
    )
    
    assigned_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    cancelled_by = Column(
        BigInteger,
        nullable=True,
        comment="References employees.employee_id in employees DB",
    )
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    accepted_at = Column(TIMESTAMP(timezone=True), nullable=True)
    rejected_at = Column(TIMESTAMP(timezone=True), nullable=True)
    cancelled_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class WorkDoneSubmission(AttendanceBase):
    __tablename__ = "work_done_submissions"
    __table_args__ = (
        Index("ix_work_done_submissions_work_assignment_id", "work_assignment_id"),
        Index("ix_work_done_submissions_work_site_id", "work_site_id"),
        Index("ix_work_done_submissions_status", "status"),
        Index("ix_work_done_submissions_submitted_by", "submitted_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)

    # Anchor to the exact assigned activity
    work_assignment_id = Column(
        BigInteger, ForeignKey("work_assignments.id"), nullable=False
    )
    work_site_id = Column(BigInteger, ForeignKey("work_sites.id"), nullable=False)

    # Actor info (cross-db reference to employees.employee_id)
    submitted_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    submitted_role = Column(String, nullable=False, comment="PM/OPS")

    # 0=DRAFT, 1=SUBMITTED, 2=APPROVED, 3=REJECTED, 4=CANCELLED
    status = Column(SmallInteger, nullable=False, default=0)

    # Pay-per-activity payload (snapshot for billing)
    amount = Column(Float, nullable=True, comment="Snapshot amount at submission")
    po_type_activity_id = Column(
        BigInteger,
        nullable=True,
        comment="References po_type_activities.id in projects DB (no FK across DB)",
    )

    remarks = Column(Text, nullable=True)
    submitted_at = Column(TIMESTAMP(timezone=True), nullable=True)
    decided_at = Column(TIMESTAMP(timezone=True), nullable=True)
    decided_by = Column(
        BigInteger,
        nullable=True,
        comment="References employees.employee_id in employees DB",
    )

    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class WorkDoneSubmissionEvent(AttendanceBase):
    __tablename__ = "work_done_submission_events"
    __table_args__ = (
        Index("ix_work_done_submission_events_submission_id", "submission_id"),
        Index("ix_work_done_submission_events_action", "action"),
        Index("ix_work_done_submission_events_created_at", "created_at"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    submission_id = Column(
        BigInteger, ForeignKey("work_done_submissions.id"), nullable=False
    )

    action = Column(
        String,
        nullable=False,
        comment="CREATED/SUBMITTED/APPROVED/REJECTED/CANCELLED/COMMENT",
    )
    from_status = Column(SmallInteger, nullable=True)
    to_status = Column(SmallInteger, nullable=False)
    actor_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    actor_role = Column(String, nullable=True)
    comment = Column(Text, nullable=True)

    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class WorkProgress(AttendanceBase):
    __tablename__ = "work_progress"
    __table_args__ = (
        Index("ix_work_progress_work_id", "work_id"),
        Index("ix_work_progress_work_site_id", "work_site_id"),
        Index("ix_work_progress_employee_id", "employee_id"),
        Index("ix_work_progress_status", "status"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    work_id = Column(BigInteger, ForeignKey("work_assignments.id"), nullable=False)
    work_site_id = Column(
        BigInteger,
        ForeignKey("work_sites.id"),
        nullable=False,
        comment="Denormalized for fast joins",
    )
    employee_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    start_latitude = Column(Float, nullable=True)
    start_longitude = Column(Float, nullable=True)
    ended_at = Column(TIMESTAMP(timezone=True), nullable=True)
    ended_latitude = Column(Float, nullable=True)
    ended_longitude = Column(Float, nullable=True)
    status = Column(SmallInteger, nullable=True)
    filepath = Column(
        String, nullable=True, comment="Path to the photo clicked by the employee"
    )
    remarks = Column(String, nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class WorkApproval(AttendanceBase):
    __tablename__ = "work_approvals"
    __table_args__ = (
        Index("ix_work_approvals_work_site_id", "work_site_id"),
        Index("ix_work_approvals_type_id", "type_id"),
        Index("ix_work_approvals_employee_id", "employee_id"),
        Index("ix_work_approvals_step", "step"),
        Index("ix_work_approvals_status", "status"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    work_site_id = Column(BigInteger, ForeignKey("work_sites.id"), nullable=False)
    # po_type_id = Column(
    #     BigInteger,
    #     nullable=False,
    #     comment="References po_types.id in projects DB",
    # )
    type_id = Column(
        BigInteger,
        nullable=False,
        comment="References types.id in projects DB",
    )
    employee_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    step = Column(String, nullable=False)  # "PM", "OPS"
    approver_id = Column(BigInteger, nullable=True)
    status = Column(
        SmallInteger, nullable=False, default=0
    )  # 0=pending, 1=approved, 2=rejected
    approved_at = Column(TIMESTAMP(timezone=True), nullable=True)
    remarks = Column(String, nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class Claims(ReimbursementBase):
    __tablename__ = "claims"
    __table_args__ = (Index("ix_claims_employee_id", "employee_id"),)

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    claim_unique_id = Column(String, unique=True, nullable=False)
    employee_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    claim_purpose = Column(String, nullable=True)
    claim_category = Column(String, nullable=False)
    claim_type = Column(String, nullable=True, comment="Type of claim: single_site, multiple_site, or general")
    claim_date = Column(Date, nullable=True)
    remarks = Column(String, nullable=True)
    status = Column(
        String, nullable=True
    )  # Now stores status as string like 'Approved by ADMIN'
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class ClaimFile(ReimbursementBase):
    __tablename__ = "claim_files"
    __table_args__ = (Index("ix_claim_files_expense_id", "expense_id"),)

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    expense_id = Column(
        BigInteger,
        ForeignKey("claim_expense.id"),
        nullable=False,
    )  # FK to claim_expense.id
    file_path = Column(
        String, nullable=False, comment="Path to the supporting document/photo"
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class ClaimSite(ReimbursementBase):
    __tablename__ = "claim_sites"
    __table_args__ = (
        Index("ix_claim_sites_claim_id", "claim_id"),
        Index("ix_claim_sites_site_id", "site_id"),
        Index("ix_claim_sites_work_site_id", "work_site_id"),
    )
    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    claim_id = Column(
        BigInteger,
        ForeignKey("claims.id"),
        nullable=False,
        comment="References claims.id in reimbursement DB",
    )
    site_id = Column(
        BigInteger, nullable=False, comment="References sites.id in projects DB"
    )
    purchase_order_id = Column(
        BigInteger, nullable=True, comment="References purchase_orders.id in projects DB"
    )
    project_id = Column(
        BigInteger, nullable=True, comment="References projects.id in projects DB"
    )
    
    work_site_id = Column(
        BigInteger, nullable=True, comment="References work_sites.id in attendance DB"
    )
    amount_site = Column(Float, nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class ClaimExpense(ReimbursementBase):
    __tablename__ = "claim_expense"
    __table_args__ = (
        Index("ix_claim_expense_claim_id", "claim_id"),
        Index("ix_claim_expense_expense_type", "expense_type"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    claim_id = Column(
        BigInteger,
        ForeignKey("claims.id"),
        nullable=False,
        comment="References claims.id in reimbursement DB",
    )
    expense_type = Column(String, nullable=False)
    amount_of_expense = Column(Float, nullable=False)
    travelling_from = Column(String, nullable=True)
    travelling_to = Column(String, nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class ExpenseTravelCompanion(ReimbursementBase):
    __tablename__ = "expense_travel_companions"
    __table_args__ = (
        Index("ix_expense_travel_companions_expense_id", "expense_id"),
        Index("ix_expense_travel_companions_employee_id", "employee_id"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    expense_id = Column(
        BigInteger,
        ForeignKey("claim_expense.id"),
        nullable=False,
        comment="References claim_expense.id in reimbursement DB",
    )
    employee_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class EmployeeLocation(GeoTrackingBase):
    __tablename__ = "employee_locations"
    __table_args__ = (Index("ix_employee_locations_employee_id", "employee_id"),)

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    employee_id = Column(BigInteger, nullable=False)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class ClaimApproval(ReimbursementBase):
    __tablename__ = "claim_approvals"
    __table_args__ = (
        Index("ix_claim_approvals_claim_id", "claim_id"),
        Index("ix_claim_approvals_step", "step"),
        Index("ix_claim_approvals_approver_id", "approver_id"),
        Index("ix_claim_approvals_status", "status"),
    )
    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    employee_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    claim_id = Column(
        BigInteger,
        ForeignKey("claims.id"),
        nullable=False,
        comment="References claims.id in reimbursement DB",
    )
    step = Column(String, nullable=False)  # e.g., PM, HR, OPS, ADMIN
    approver_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    status = Column(SmallInteger, nullable=False)  # 1=approved, 2=rejected
    approved_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    remarks = Column(String, nullable=True)
    amount = Column(
        String, nullable=True, comment="Approved amount or value for this step"
    )
    expense_id = Column(
        BigInteger,
        ForeignKey("claim_expense.id"),
        nullable=True,
        comment="References claim_expense.id for expense-level approval",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class Disbursement(ReimbursementBase):
    __tablename__ = "disbursements"
    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    claim_id = Column(BigInteger, ForeignKey("claims.id"), nullable=False)
    employee_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    amount_claimed = Column(Float, nullable=False)
    amount_disbursed = Column(Float, nullable=True)
    remarks = Column(Text, nullable=True)
    disbursed_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    disbursed_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class WCCSubmission(AttendanceBase):
    """
    Work Completion Certificate (WCC) submission tracking table.
    Tracks WCC submission, receipt, and payment for completed work assignments.
    """
    __tablename__ = "wcc_submissions"
    __table_args__ = (
        Index("ix_wcc_submissions_work_assignment_id", "work_assignment_id"),
        Index("ix_wcc_submissions_work_site_id", "work_site_id"),
        Index("ix_wcc_submissions_wcc_bundle_id", "wcc_bundle_id"),
        Index("ix_wcc_submissions_status", "wcc_status"),
        Index("ix_wcc_submissions_submit_date", "wcc_submit_date"),
        Index("ix_wcc_submissions_recieve_date", "wcc_recieve_date"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    
    # Bundle ID to group WCC submissions created together in the same API call
    wcc_bundle_id = Column(
        BigInteger,
        nullable=True,
        comment="Groups WCC submissions created together in the same batch/API call"
    )
    
    # Anchor to the exact assigned activity
    work_assignment_id = Column(
        BigInteger, ForeignKey("work_assignments.id"), nullable=False
    )
    work_site_id = Column(
        BigInteger, 
        ForeignKey("work_sites.id"), 
        nullable=False,
        comment="Denormalized for fast queries"
    )
    
    # WCC Details
    wcc_sign_completion_dt = Column(
        Date, 
        nullable=True, 
        comment="Sign-off completion date"
    )
    work_done = Column(
        Float, 
        nullable=True,
        comment="Work done amount snapshot at WCC creation"
    )
    
    # Snapshot from po_type_activities at WCC creation
    po_type_activity_id = Column(
        BigInteger,
        nullable=True,
        comment="References po_type_activities.id in projects DB (no FK across DB)",
    )
    wcc_submit_date = Column(Date, nullable=True, comment="WCC submission date")
    wcc_recieve_date = Column(Date, nullable=True, comment="WCC receipt date")
    
    # 0=NOT_READY, 1=READY_FOR_SUBMISSION, 2=SUBMITTED, 3=ACCEPTED, 4=REJECTED, 5=REJECTED_WITH_AMENDMENT
    wcc_status = Column(
        SmallInteger, 
        nullable=False, 
        default=0,
        comment="0=Not Ready, 1=Ready, 2=Submitted, 3=Accepted, 4=Rejected, 5=Rejected with Amendment"
    )
    
    wcc_no = Column(String(255), nullable=True, comment="WCC number/reference")
    wcc_recieving_amt = Column(
        Float, 
        nullable=True, 
        comment="WCC receiving amount"
    )
    remarks = Column(Text, nullable=True, comment="WCC remarks/notes")
    invoice_no = Column(String(255), nullable=True, comment="Invoice number")
    
    submitted_role = Column(String, nullable=True, comment="PM/OPS/ADMIN")
    # Actor info (cross-db reference to employees.employee_id)
    submitted_by = Column(
        BigInteger,
        nullable=True,
        comment="References employees.employee_id in employees DB",
    )
    
    submitted_at = Column(TIMESTAMP(timezone=True), nullable=True)
    
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class WCCEvent(AttendanceBase):
    """
    WCC Event tracking table.
    Maintains audit trail of all WCC status changes and actions.
    """
    __tablename__ = "wcc_events"
    __table_args__ = (
        Index("ix_wcc_events_wcc_submission_id", "wcc_submission_id"),
        Index("ix_wcc_events_action", "action"),
        Index("ix_wcc_events_created_at", "created_at"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    wcc_submission_id = Column(
        BigInteger, ForeignKey("wcc_submissions.id"), nullable=False
    )

    action = Column(
        String,
        nullable=False,
        comment="CREATED/SUBMITTED/ACCEPTED/REJECTED/REJECTED_WITH_AMENDMENT/COMMENT",
    )
    from_status = Column(SmallInteger, nullable=True)
    to_status = Column(SmallInteger, nullable=False)
    actor_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    actor_role = Column(String, nullable=True)
    comment = Column(Text, nullable=True)

    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class InvoiceSubmission(AttendanceBase):
    """
    Invoice submission tracking table - Site-wise invoicing.

    Flow:
    - Invoice is created per work_site within a wcc_bundle
    - One invoice covers all assignments at that site
    - Multiple invoices possible for same wcc_bundle (different sites)

    Linkage:
    - wcc_bundle_id: Links to WCC bundle
    - work_site_id: Identifies which site this invoice is for
    - work_assignment_id: Each assignment gets one invoice record
    """

    __tablename__ = "invoice_submissions"
    __table_args__ = (
        Index("ix_invoice_submissions_work_site_id", "work_site_id"),
        Index("ix_invoice_submissions_wcc_bundle_id", "wcc_bundle_id"),
        Index("ix_invoice_submissions_invoice_no", "invoice_no"),
        Index("ix_invoice_submissions_status", "invoice_status"),
        Index("ix_invoice_submissions_invoice_date", "invoice_date"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)

    # WCC bundle for traceability
    wcc_bundle_id = Column(
        BigInteger,
        nullable=False,
        comment="WCC bundle that this invoice corresponds to",
    )

    # Work site anchor (invoice is site-wise)
    work_site_id = Column(
        BigInteger,
        ForeignKey("work_sites.id"),
        nullable=False,
        comment="Work site - invoice is site-wise (REQUIRED)",
    )

    # Invoice details from client
    invoice_no = Column(String(255), nullable=False, comment="Invoice number from client")
    invoice_date = Column(Date, nullable=False, comment="Invoice date from client")
    invoice_amount = Column(Float, nullable=False, comment="Total invoice amount for the site")
    remarks = Column(Text, nullable=True, comment="Invoice remarks/notes")

    # Invoice status lifecycle
    # 1=SUBMITTED, 2=ACCEPTED, 3=REJECTED, 4=PAID
    invoice_status = Column(
        SmallInteger,
        nullable=False,
        default=1,
        comment="1=Submitted, 2=Accepted, 3=Rejected, 4=Paid",
    )

    # Actor info (cross-db reference to employees.employee_id)
    submitted_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    submitted_role = Column(String, nullable=False, comment="PM/OPS/ADMIN")
    submitted_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())

    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class InvoiceEvent(AttendanceBase):
    """
    Invoice Event tracking table.
    Maintains audit trail of all invoice status changes and actions.
    """

    __tablename__ = "invoice_events"
    __table_args__ = (
        Index("ix_invoice_events_invoice_submission_id", "invoice_submission_id"),
        Index("ix_invoice_events_action", "action"),
        Index("ix_invoice_events_created_at", "created_at"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    invoice_submission_id = Column(
        BigInteger, ForeignKey("invoice_submissions.id"), nullable=False
    )

    action = Column(
        String,
        nullable=False,
        comment="CREATED/SUBMITTED/UPDATED/ACCEPTED/REJECTED/PAID/COMMENT",
    )
    from_status = Column(SmallInteger, nullable=True)
    to_status = Column(SmallInteger, nullable=True)
    actor_id = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    actor_role = Column(String, nullable=True)
    comment = Column(Text, nullable=True)

    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class CreditNote(AttendanceBase):
    __tablename__ = "credit_notes"
    __table_args__ = (
        Index("ix_credit_notes_invoice_id", "invoice_id"),
        Index("ix_credit_notes_credit_number", "credit_number"),
        Index("ix_credit_notes_is_active", "is_active"),
        Index("ix_credit_notes_created_at", "created_at"),
    )
    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    invoice_id = Column(BigInteger, ForeignKey("invoice_submissions.id"), nullable=False)
    credit_note = Column(String, nullable=True)
    credit_number = Column(String, nullable=True)
    credit_date = Column(Date, nullable=True)
    credit_amount = Column(Float, nullable=True)
    is_active = Column(SmallInteger, default=1, nullable=False)
    created_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(TIMESTAMP(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class InvoiceFile(AttendanceBase):
    """
    Invoice File table.
    Stores file paths for invoice supporting documents.
    """
    __tablename__ = "invoice_files"
    __table_args__ = (
        Index("ix_invoice_files_invoice_id", "invoice_id"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    invoice_id = Column(
        BigInteger, 
        ForeignKey("invoice_submissions.id"), 
        nullable=False,
        comment="References invoice_submissions.id"
    )
    file_path = Column(
        String, 
        nullable=False, 
        comment="Path to the invoice supporting document/photo"
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class ScriptExecutionLog(AttendanceBase):
    __tablename__ = "script_execution_logs"
    id = Column(
        BigInteger, primary_key=True, unique=True, nullable=False, autoincrement=True
    )
    script_name = Column(String(128), nullable=False)
    start_time = Column(TIMESTAMP(timezone=True), nullable=False)
    end_time = Column(TIMESTAMP(timezone=True), nullable=True)
    status = Column(SmallInteger, nullable=False)  # 0=RUNNING, 1=SUCCESS, 2=FAILED
    message = Column(Text, nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


# ═════════════════════════════════════════════════════════════
# Vendor Hub — master tables (EmployeesBase / employees DB)
# ═════════════════════════════════════════════════════════════
# Vendors are CREATED in Zoho Books and synced into our DB.
# Sync flow: clicking "Sync Zoho" upserts by zoho_contact_id.
# Identity / tax / financial fields are owned by Zoho and overwritten
# on each sync. Overlay fields (vendor_type_id, status) are owned by our
# product and NEVER touched by sync.
# Tax/AP/balance fields are kept so the bill phase plugs in cleanly.
# ═════════════════════════════════════════════════════════════


class Vendor(EmployeesBase):
    """
    Vendor master record. Lives in employees DB alongside employees, since
    vendors are 'workers' of a different kind in the WFMS.
    Created in Zoho Books; synced into our DB on every "Sync Zoho" click.
    """

    __tablename__ = "vendors"
    __table_args__ = (
        Index("ix_vendors_zoho_contact_id", "zoho_contact_id"),
        Index("ix_vendors_vendor_code", "vendor_code"),
        Index("ix_vendors_vendor_type_id", "vendor_type_id"),
        Index("ix_vendors_gst_number", "gst_number"),
        Index("ix_vendors_status", "status"),
        Index("ix_vendors_added_by", "added_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)

    # ── Identity ──
    zoho_contact_id = Column(
        String,
        nullable=False,
        unique=True,
        comment="Zoho Books contact_id — vendors are created in Zoho only",
    )
    vendor_code = Column(
        String,
        nullable=False,
        unique=True,
        comment="Our display id e.g. VND-001 — generated on first insert during sync",
    )

    # ── Primary contact (top section of Zoho New Vendor form) ──
    salutation = Column(String, nullable=True)
    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    company_name = Column(String, nullable=True)
    display_name = Column(
        String,
        nullable=False,
        comment="Required in Zoho — primary identifier shown in UI",
    )

    # ── Contact info ──
    email = Column(String, nullable=True)
    work_phone_code = Column(String, nullable=True, default="+91")
    work_phone = Column(String, nullable=True)
    mobile_code = Column(String, nullable=True, default="+91")
    mobile = Column(String, nullable=True)
    vendor_language = Column(String, nullable=True, default="English")

    # ── Tax / compliance (used by bill GST + TDS calculations) ──
    pan_number = Column(String, nullable=True)
    gst_number = Column(String, nullable=True)
    gst_treatment = Column(
        String,
        nullable=True,
        comment="Zoho gst_treatment e.g. business_gst, business_none, consumer — drives bill GST logic",
    )
    place_of_contact = Column(
        String,
        nullable=True,
        comment="State code from Zoho (place of supply) — drives IGST vs CGST+SGST split",
    )
    is_msme_registered = Column(
        SmallInteger,
        nullable=False,
        default=0,
        comment="0=No, 1=Yes — affects MSME 45-day payment rule on bills",
    )
    msme_number = Column(String, nullable=True)
    tds_tax_id = Column(
        String, nullable=True, comment="Zoho tax_id for TDS — applied on bill payments"
    )
    tds_tax_name = Column(String, nullable=True)
    tds_percentage = Column(Float, nullable=True)

    # ── Financial (used by bill flow) ──
    currency = Column(String(3), nullable=False, default="INR")
    payment_terms = Column(
        String, nullable=True, comment="e.g. 'Due on Receipt', 'Net 30'"
    )
    payment_terms_days = Column(
        Integer,
        nullable=True,
        comment="Numeric days from Zoho payment_terms — drives bill due date",
    )
    accounts_payable_id = Column(
        String,
        nullable=True,
        comment="Zoho account_id for accounts payable — drives bill posting",
    )
    accounts_payable_name = Column(String, nullable=True)
    opening_balance = Column(Float, nullable=True, default=0)
    outstanding_payable_amount = Column(
        Float,
        nullable=True,
        default=0,
        comment="Live outstanding payable from Zoho — refreshed on each sync",
    )

    # ── Our product overlay (NEVER overwritten by Zoho sync) ──
    vendor_type_id = Column(
        BigInteger,
        nullable=True,
        comment=(
            "Fixed enum code from app.crud.vendors.constants.VendorType — "
            "1=SERVICE, 2=TRANSPORTER, 3=MONTHLY_CAB, 4=PROCUREMENT, 5=TIME_ACTIVITY. "
            "Assigned via /vendor/assign-type/{id}; never touched by Zoho sync."
        ),
    )
    status = Column(
        SmallInteger,
        nullable=False,
        default=1,
        comment="Vendor status — mapping in status dict (TBD)",
    )

    # ── Login access (product-side, NOT from Zoho) ──
    # When is_enabled flips 0→1 for the first time, backend creates a Supabase
    # Auth user with vendor.email, persists the returned UUID in auth_id, and
    # emails the vendor their credentials. Subsequent toggles only flip the
    # flag — no new Supabase user, no re-emailed password.
    is_enabled = Column(
        SmallInteger,
        nullable=False,
        default=0,
        comment=(
            "0=login disabled (default), 1=login enabled. Toggled by ops via "
            "/vendor/toggle-login/{id}. Login gate must reject vendors with is_enabled=0."
        ),
    )
    auth_id = Column(
        String,
        nullable=True,
        unique=True,
        comment=(
            "Supabase Auth user UUID. NULL until the first time is_enabled is "
            "set to 1. Used to link a vendor row to the external Supabase user."
        ),
    )
    enabled_at = Column(
        TIMESTAMP(timezone=True),
        nullable=True,
        comment="Timestamp of the FIRST time is_enabled was flipped to 1 (audit).",
    )

    # ── Zoho sync metadata ──
    zoho_synced_at = Column(
        TIMESTAMP(timezone=True),
        nullable=True,
        comment="Last successful sync time from Zoho",
    )

    # ── Misc ──
    remarks = Column(Text, nullable=True, comment="Notes/Remarks tab from Zoho")

    # ── Audit ──
    is_active = Column(SmallInteger, nullable=False, default=1)
    added_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB; sync-trigger user for Zoho-imported rows",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class VendorContactPerson(EmployeesBase):
    """
    Contact persons attached to a vendor.
    Zoho's 'Contact Persons' tab — a vendor can have N contact persons,
    one of which is marked primary.
    """

    __tablename__ = "vendor_contact_persons"
    __table_args__ = (
        Index("ix_vendor_contact_persons_vendor_id", "vendor_id"),
        Index(
            "ix_vendor_contact_persons_zoho_contact_person_id",
            "zoho_contact_person_id",
        ),
        Index("ix_vendor_contact_persons_is_primary", "is_primary"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    vendor_id = Column(BigInteger, ForeignKey("vendors.id"), nullable=False)
    zoho_contact_person_id = Column(
        String, nullable=True, unique=True, comment="Zoho's contact_person_id"
    )

    salutation = Column(String, nullable=True)
    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    email = Column(String, nullable=True)
    work_phone_code = Column(String, nullable=True, default="+91")
    work_phone = Column(String, nullable=True)
    mobile_code = Column(String, nullable=True, default="+91")
    mobile = Column(String, nullable=True)
    designation = Column(String, nullable=True)

    is_primary = Column(
        SmallInteger, nullable=False, default=0, comment="0=No, 1=Yes"
    )
    is_active = Column(SmallInteger, nullable=False, default=1)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class VendorAddress(EmployeesBase):
    """
    Billing and shipping addresses for a vendor.
    Zoho's 'Address' tab returns both — stored as separate rows distinguished by address_type.
    """

    __tablename__ = "vendor_addresses"
    __table_args__ = (
        Index("ix_vendor_addresses_vendor_id", "vendor_id"),
        Index("ix_vendor_addresses_address_type", "address_type"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    vendor_id = Column(BigInteger, ForeignKey("vendors.id"), nullable=False)
    address_type = Column(
        SmallInteger, nullable=False, comment="1=Billing, 2=Shipping"
    )

    attention = Column(String, nullable=True, comment="Person name for attention line")
    address_line_1 = Column(String, nullable=True)
    address_line_2 = Column(String, nullable=True)
    city = Column(String, nullable=True)
    state = Column(String, nullable=True)
    state_code = Column(String, nullable=True)
    country = Column(String, nullable=True)
    zip_code = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    fax = Column(String, nullable=True)

    is_active = Column(SmallInteger, nullable=False, default=1)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class VendorBankAccount(EmployeesBase):
    """
    Bank account details for a vendor.
    Zoho's 'Bank Details' tab — a vendor can have N bank accounts;
    one is marked primary for default payouts.
    """

    __tablename__ = "vendor_bank_accounts"
    __table_args__ = (
        Index("ix_vendor_bank_accounts_vendor_id", "vendor_id"),
        Index("ix_vendor_bank_accounts_is_primary", "is_primary"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    vendor_id = Column(BigInteger, ForeignKey("vendors.id"), nullable=False)

    beneficiary_name = Column(String, nullable=True)
    account_number = Column(String, nullable=True)
    ifsc_code = Column(String, nullable=True)
    bank_name = Column(String, nullable=True)
    branch = Column(String, nullable=True)
    account_type = Column(String, nullable=True, comment="e.g. Savings, Current")

    is_primary = Column(
        SmallInteger, nullable=False, default=0, comment="0=No, 1=Yes"
    )
    is_active = Column(SmallInteger, nullable=False, default=1)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class VendorZohoSyncLog(EmployeesBase):
    """
    Audit trail for Zoho Books vendor sync runs.
    Powers the 'Last sync 2h ago' tile and gives ops a debugging trail.
    completed_at of the last successful row is the cursor for incremental sync.
    """

    __tablename__ = "vendor_zoho_sync_logs"
    __table_args__ = (
        Index("ix_vendor_zoho_sync_logs_started_at", "started_at"),
        Index("ix_vendor_zoho_sync_logs_status", "status"),
        Index("ix_vendor_zoho_sync_logs_triggered_by", "triggered_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    sync_type = Column(
        SmallInteger,
        nullable=False,
        comment="1=Full, 2=Incremental, 3=Single, 4=Webhook",
    )
    triggered_by = Column(
        BigInteger,
        nullable=True,
        comment="References employees.employee_id; NULL for scheduled/system runs",
    )
    started_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    status = Column(
        SmallInteger,
        nullable=False,
        default=1,
        comment="1=Running, 2=Success, 3=Failed, 4=Partial",
    )
    vendors_fetched = Column(Integer, nullable=False, default=0)
    vendors_created = Column(Integer, nullable=False, default=0)
    vendors_updated = Column(Integer, nullable=False, default=0)
    vendors_failed = Column(Integer, nullable=False, default=0)
    error_message = Column(Text, nullable=True)
    error_payload = Column(
        Text, nullable=True, comment="Full error JSON as text for debugging"
    )


class ZohoCredential(EmployeesBase):
    """
    Stores the Zoho Books OAuth refresh_token after the one-time OAuth handshake.
    Latest active row (is_active=1, max id) is the live credential used by sync.
    refresh_token is long-lived (no expiry unless revoked); access_token is
    fetched fresh on every sync — never persisted here.
    """

    __tablename__ = "zoho_credentials"
    __table_args__ = (
        Index("ix_zoho_credentials_organization_id", "organization_id"),
        Index("ix_zoho_credentials_is_active", "is_active"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    organization_id = Column(
        String, nullable=False, comment="Zoho organization_id this token is bound to"
    )
    refresh_token = Column(
        Text, nullable=False, comment="Zoho OAuth refresh_token (long-lived)"
    )
    api_domain = Column(
        String,
        nullable=True,
        comment="Zoho API domain returned by token exchange e.g. https://www.zohoapis.in",
    )
    connected_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB — admin who connected Zoho",
    )
    is_active = Column(SmallInteger, nullable=False, default=1)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


# ═════════════════════════════════════════════════════════════
# Vendor work logs — parallel to employee work (AttendanceBase)
# ═════════════════════════════════════════════════════════════
# Mirrors the employee work pipeline (work_assignments, work_progress,
# work_approvals) with vendor_id replacing employee_id.
# work_sites and work_site_activities (work scope) are SHARED — both
# employees and vendors plug into the same global tables. Sites and
# activities for a vendor are derived via vendor_work_assignments JOIN
# work_site_activities (which already carries type_id + activity_id).
# vendor_id columns reference vendors.id in employees DB → BigInt + comment,
# no FK constraint (cross-DB).
# vendor_work_done_submissions / events come later with the bill phase;
# the wd_status / wcc_status / invoice_status snapshot fields are kept
# so we don't have to ALTER vendor_work_assignments at that point.
# ═════════════════════════════════════════════════════════════


class VendorWorkAssignment(AttendanceBase):
    """
    Parallel to AssignWork (work_assignments) — assigns a work_site_activity
    to a vendor instead of an employee. Carries the same lifecycle snapshots
    (wd_status / wcc_status / invoice_status) as plain SmallInts so reporting
    and the future bill-pipeline can treat employee and vendor work the same way.
    The wd_current_submission_id FK will be added later when
    vendor_work_done_submissions is created.
    """

    __tablename__ = "vendor_work_assignments"
    __table_args__ = (
        Index("ix_vendor_work_assignments_vendor_id", "vendor_id"),
        Index("ix_vendor_work_assignments_work_site_activity_id", "work_site_activity_id"),
        Index("ix_vendor_work_assignments_work_site_id", "work_site_id"),
        Index("ix_vendor_work_assignments_status", "status"),
        Index("ix_vendor_work_assignments_wd_status", "wd_status"),
        Index("ix_vendor_work_assignments_wcc_status", "wcc_status"),
        Index("ix_vendor_work_assignments_invoice_status", "invoice_status"),
        Index("ix_vendor_work_assignments_vendor_bill_id", "vendor_bill_id"),
        Index("ix_vendor_work_assignments_assigned_by", "assigned_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    vendor_id = Column(
        BigInteger,
        nullable=False,
        comment="References vendors.id in employees DB (cross-DB, no FK)",
    )
    work_site_activity_id = Column(
        BigInteger, ForeignKey("work_site_activities.id"), nullable=False
    )
    work_site_id = Column(
        BigInteger,
        ForeignKey("work_sites.id"),
        nullable=False,
        comment="Denormalized for fast joins",
    )
    status = Column(SmallInteger, nullable=False, default=1)

    # Work-done lifecycle snapshot (billing-oriented)
    # 0=DRAFT/NOT_SUBMITTED, 1=SUBMITTED, 2=APPROVED, 3=REJECTED, 4=CANCELLED
    wd_status = Column(SmallInteger, nullable=True, default=0)

    # WCC lifecycle snapshot — vendor_wcc_submissions table comes with bill phase
    # 0=NOT_READY, 1=READY_FOR_SUBMISSION, 2=SUBMITTED, 3=ACCEPTED, 4=REJECTED, 5=REJECTED_WITH_AMENDMENT
    wcc_status = Column(SmallInteger, nullable=True, default=0)

    # Invoice/bill lifecycle snapshot — vendor_invoice_submissions table comes with bill phase
    # 1=SUBMITTED, 2=ACCEPTED, 3=REJECTED, 4=PAID
    invoice_status = Column(SmallInteger, nullable=True, default=0)

    # Bill linkage — set when this assignment is included in a generated vendor bill.
    # Independent of invoice_status (bills and invoices are separate flows).
    vendor_bill_id = Column(
        BigInteger,
        nullable=True,
        comment="References vendor_bills.id in reimbursement DB (cross-DB, no FK)",
    )

    assigned_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    cancelled_by = Column(
        BigInteger,
        nullable=True,
        comment="References employees.employee_id in employees DB",
    )
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    accepted_at = Column(TIMESTAMP(timezone=True), nullable=True)
    rejected_at = Column(TIMESTAMP(timezone=True), nullable=True)
    cancelled_at = Column(TIMESTAMP(timezone=True), nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class VendorWorkProgress(AttendanceBase):
    """
    Parallel to WorkProgress — start/end location and photo for vendor work execution.
    For Transporter / Monthly Cab vendor types this also acts as the trip log
    (start_lat/lng → end_lat/lng, photo at site).
    """

    __tablename__ = "vendor_work_progress"
    __table_args__ = (
        Index("ix_vendor_work_progress_vendor_work_assignment_id", "vendor_work_assignment_id"),
        Index("ix_vendor_work_progress_work_site_id", "work_site_id"),
        Index("ix_vendor_work_progress_vendor_id", "vendor_id"),
        Index("ix_vendor_work_progress_status", "status"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    vendor_work_assignment_id = Column(
        BigInteger, ForeignKey("vendor_work_assignments.id"), nullable=False
    )
    work_site_id = Column(
        BigInteger,
        ForeignKey("work_sites.id"),
        nullable=False,
        comment="Denormalized for fast joins",
    )
    vendor_id = Column(
        BigInteger,
        nullable=False,
        comment="References vendors.id in employees DB (cross-DB, no FK)",
    )
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    start_latitude = Column(Float, nullable=True)
    start_longitude = Column(Float, nullable=True)
    ended_at = Column(TIMESTAMP(timezone=True), nullable=True)
    ended_latitude = Column(Float, nullable=True)
    ended_longitude = Column(Float, nullable=True)
    status = Column(SmallInteger, nullable=True)
    filepath = Column(
        String, nullable=True, comment="Path to the photo uploaded for the work"
    )
    remarks = Column(String, nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class VendorWorkApproval(AttendanceBase):
    """
    Approval audit row — used for both vendor_work_assignments AND vendor_transport_trips
    (polymorphic: exactly one of vendor_work_assignment_id or vendor_transport_trip_id is set).
    Powers the L1 Review / L1 Approved / L2 Accepted statuses on the Overview + Mileage screens.
    """

    __tablename__ = "vendor_work_approvals"
    __table_args__ = (
        Index("ix_vendor_work_approvals_work_site_id", "work_site_id"),
        Index("ix_vendor_work_approvals_type_id", "type_id"),
        Index("ix_vendor_work_approvals_vendor_id", "vendor_id"),
        Index("ix_vendor_work_approvals_step", "step"),
        Index("ix_vendor_work_approvals_status", "status"),
        Index(
            "ix_vendor_work_approvals_vendor_work_assignment_id",
            "vendor_work_assignment_id",
        ),
        Index(
            "ix_vendor_work_approvals_vendor_transport_trip_id",
            "vendor_transport_trip_id",
        ),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    vendor_work_assignment_id = Column(
        BigInteger,
        ForeignKey("vendor_work_assignments.id"),
        nullable=True,
    )
    vendor_transport_trip_id = Column(
        BigInteger,
        ForeignKey("vendor_transport_trips.id"),
        nullable=True,
        comment="Set when this approval row is for a trip (assignment_id is null in that case)",
    )
    work_site_id = Column(
        BigInteger,
        ForeignKey("work_sites.id"),
        nullable=True,
        comment="Set for service-work approvals; null for trip approvals (trips have no work_site)",
    )
    type_id = Column(
        BigInteger,
        nullable=True,
        comment="References types.id in projects DB; null for trip approvals",
    )
    vendor_id = Column(
        BigInteger,
        nullable=False,
        comment="References vendors.id in employees DB (cross-DB, no FK)",
    )
    step = Column(String, nullable=False, comment="PM / OPS")
    approver_id = Column(
        BigInteger,
        nullable=True,
        comment="References employees.employee_id in employees DB",
    )
    status = Column(
        SmallInteger,
        nullable=False,
        default=0,
        comment="0=pending, 1=approved, 2=rejected",
    )
    approved_at = Column(TIMESTAMP(timezone=True), nullable=True)
    remarks = Column(String, nullable=True)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


# ─────────────────────────────────────────────────────────────────────
# Vendor bills + transporter trips
# ─────────────────────────────────────────────────────────────────────
#
# Bills are CREATED on Zoho Books from this product (line-item-wise).
# Locally we store only the link, status, and the actual-vs-billed variance
# the senior asked for. Everything else (sub_total, tax, line items, payment
# history, PDF) lives on Zoho. Webhooks keep us in sync — see
# vendor_bill_zoho_events for the audit trail.
#
# Two bill_type values:
#   "service"   — built from L2_ACCEPTED vendor_work_assignments
#                 (linked via vendor_bill_assignments)
#   "transport" — built from accumulated vendor_transport_trips
#                 (linked via vendor_bill_trips)
#
# Status: 1=UNPAID, 2=PAID, 3=PARTIALLY_PAID.
# Voided/deleted bills are soft-deleted (is_active=0), not given a status code.
# zoho_status mirrors Zoho's own status string verbatim for transparency.


class VendorBill(ReimbursementBase):
    """
    Vendor bill header. One row per Zoho bill we generate. Lives in the
    reimbursement DB alongside claims. Lean by design — Zoho is the source
    of truth for line items and payment history. We cache the few fields
    the list page filters/sorts on (bill_number, bill_date, sub_total,
    tax_amount, billed_amount) and persist the actual-vs-billed variance.
    """

    __tablename__ = "vendor_bills"
    __table_args__ = (
        Index("ix_vendor_bills_zoho_bill_id", "zoho_bill_id", unique=True),
        Index("ix_vendor_bills_vendor_id", "vendor_id"),
        Index("ix_vendor_bills_bill_number", "bill_number"),
        Index("ix_vendor_bills_status", "status"),
        Index("ix_vendor_bills_bill_type", "bill_type"),
        Index("ix_vendor_bills_bill_date", "bill_date"),
        Index(
            "ix_vendor_bills_vendor_bill_number",
            "vendor_id",
            "bill_number",
            unique=True,
        ),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    zoho_bill_id = Column(
        String,
        nullable=False,
        comment="Primary link to Zoho bill (zoho_books bill_id)",
    )
    bill_number = Column(
        String,
        nullable=False,
        comment=(
            "For service bills: vendor's invoice number typed by user. "
            "For transport bills: auto-generated (e.g. TRIP-{vendor}-{YYYYMM}-{seq}). "
            "Same value as the Bill# field on Zoho's New Bill screen."
        ),
    )
    vendor_id = Column(
        BigInteger,
        nullable=False,
        comment="References vendors.id in employees DB (cross-DB, no FK)",
    )
    bill_type = Column(
        String,
        nullable=False,
        comment="'service' = from L2_ACCEPTED assignments; 'transport' = from trips",
    )

    bill_date = Column(Date, nullable=False)
    due_date = Column(Date, nullable=True)
    period_start = Column(
        Date,
        nullable=True,
        comment="Earliest source date covered (assignment date or trip date)",
    )
    period_end = Column(Date, nullable=True)

    # Variance tracking 
    actual_amount = Column(
        Float,
        nullable=False,
        comment=(
            "Computed at generate-time from source rows (sum of assignment rates "
            "or trip amounts). FROZEN — never updated by webhooks. This is what "
            "the work was 'supposed' to bill at."
        ),
    )
    sub_total = Column(
        Float,
        nullable=True,
        comment="Sum of line items before tax. Cached from Zoho — refreshed on sync/webhook.",
    )
    billed_amount = Column(
        Float,
        nullable=False,
        comment=(
            "Grand total on Zoho (sub_total + tax - discount + adjustment). "
            "Updated by webhook on every Zoho edit. May differ from actual_amount."
        ),
    )
    amount_difference = Column(
        Float,
        nullable=False,
        default=0,
        comment="actual_amount - billed_amount. Stored (not computed) so dashboards can filter/sort fast.",
    )

    tax_amount = Column(Float, nullable=True, comment="Cached from Zoho")
    balance = Column(
        Float,
        nullable=True,
        comment="Outstanding amount from Zoho (grand_total - paid)",
    )

    status = Column(
        SmallInteger,
        nullable=False,
        default=1,
        comment="1=UNPAID, 2=PAID, 3=PARTIALLY_PAID. Voided bills are soft-deleted (is_active=0).",
    )
    zoho_status = Column(
        String,
        nullable=True,
        comment="Raw Zoho status string (e.g. 'open', 'paid', 'void', 'overdue')",
    )

    notes = Column(Text, nullable=True)
    generated_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    generated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    last_synced_at = Column(
        TIMESTAMP(timezone=True),
        nullable=True,
        comment="Last time we pulled fresh data from Zoho (manual sync or webhook)",
    )
    last_webhook_at = Column(
        TIMESTAMP(timezone=True),
        nullable=True,
        comment="Last time a Zoho webhook touched this row",
    )
    paid_at = Column(TIMESTAMP(timezone=True), nullable=True)

    is_active = Column(SmallInteger, nullable=False, default=1)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class VendorBillAssignment(ReimbursementBase):
    """
    Link table — service bill ↔ vendor_work_assignments.
    Each L2_ACCEPTED assignment can be billed exactly ONCE
    (vendor_work_assignment_id is unique).
    """

    __tablename__ = "vendor_bill_assignments"
    __table_args__ = (
        Index("ix_vendor_bill_assignments_vendor_bill_id", "vendor_bill_id"),
        Index(
            "ix_vendor_bill_assignments_assignment_id",
            "vendor_work_assignment_id",
            unique=True,
        ),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    vendor_bill_id = Column(
        BigInteger, ForeignKey("vendor_bills.id"), nullable=False
    )
    vendor_work_assignment_id = Column(
        BigInteger,
        nullable=False,
        comment="References vendor_work_assignments.id in attendance DB (cross-DB, no FK)",
    )
    expected_amount = Column(
        Float,
        nullable=False,
        comment="Snapshot of the assignment's rate × qty at bill-generation time",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class VendorTransportTrip(AttendanceBase):
    """
    Trip log for vendors whose vendor_type is 'Transporter' or 'Monthly Cab'.
    Created from the Mileage page. The form differs based on the picked
    vendor's type — Transporter has multi-leg routes (legs in
    vendor_transport_trip_legs), Monthly Cab has a single from/to.

    Trips have the same status lifecycle as work assignments (see
    VENDOR_STATUSES) plus DRAFT (0) for "Save as Draft":
      0 = DRAFT
      1 = PENDING_ACCEPTANCE  ← set when ops clicks "Submit Trip"
      2 = IN_PROGRESS
      3 = READY_TO_SUBMIT
      4 = L1_REVIEW
      5 = L1_APPROVED
      6 = L2_ACCEPTED
      7 = BILLED

    Approval audit trail lives in vendor_trip_approvals (parallel to
    vendor_work_approvals but trip-keyed).
    """

    __tablename__ = "vendor_transport_trips"
    __table_args__ = (
        Index("ix_vendor_transport_trips_vendor_id", "vendor_id"),
        Index("ix_vendor_transport_trips_trip_date", "trip_date"),
        Index("ix_vendor_transport_trips_status", "status"),
        Index("ix_vendor_transport_trips_vendor_bill_id", "vendor_bill_id"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    vendor_id = Column(
        BigInteger,
        nullable=False,
        comment="References vendors.id in employees DB (cross-DB, no FK)",
    )
    trip_date = Column(Date, nullable=False)
    vehicle_no = Column(String, nullable=True, comment="e.g. 'HR-26-AB-1234'")
    vehicle_type = Column(
        String,
        nullable=True,
        comment="Free-text vehicle classification, e.g. 'Truck', 'Sedan', '12-wheeler'",
    )
    driver_name = Column(String, nullable=True)

    total_km = Column(
        Float,
        nullable=True,
        default=0,
        comment="Computed sum of leg KMs (or end_odometer - start_odometer for single-leg)",
    )
    rate_per_km = Column(
        Float,
        nullable=True,
        comment="Per-trip dynamic rate entered on the form (₹/km)",
    )
    trip_amount = Column(
        Float,
        nullable=True,
        default=0,
        comment="total_km × rate_per_km (computed)",
    )
    cargo_details = Column(String, nullable=True, comment="Transporter only")
    weight_kg = Column(Float, nullable=True, comment="Transporter only")
    remarks = Column(Text, nullable=True)

    # Odometer photo attachments — uploaded multipart with the trip create call
    start_odometer_filepath = Column(
        String, nullable=True, comment="Path to start odometer photo (optional)"
    )
    end_odometer_filepath = Column(
        String, nullable=True, comment="Path to end odometer photo (optional)"
    )

    status = Column(
        SmallInteger,
        nullable=False,
        default=0,
        comment=(
            "Mirrors VENDOR_STATUSES: 0=DRAFT, 1=PENDING_ACCEPTANCE, 2=IN_PROGRESS, "
            "3=READY_TO_SUBMIT, 4=L1_REVIEW, 5=L1_APPROVED, 6=L2_ACCEPTED, 7=BILLED"
        ),
    )
    vendor_bill_id = Column(
        BigInteger,
        nullable=True,
        comment="Set when this trip is billed. Cross-DB ref to vendor_bills.id (reimbursement DB).",
    )

    accepted_at = Column(TIMESTAMP(timezone=True), nullable=True)
    started_at = Column(TIMESTAMP(timezone=True), nullable=True)
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    submitted_at = Column(TIMESTAMP(timezone=True), nullable=True)

    created_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    is_active = Column(SmallInteger, nullable=False, default=1)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class VendorTransportTripLeg(AttendanceBase):
    """
    One leg (start → end) of a multi-stop transport trip. For single-leg
    trips there is exactly one row. For multi-drop trips, N rows ordered
    by leg_order.
    """

    __tablename__ = "vendor_transport_trip_legs"
    __table_args__ = (
        Index(
            "ix_vendor_transport_trip_legs_trip_id",
            "vendor_transport_trip_id",
        ),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    vendor_transport_trip_id = Column(
        BigInteger, ForeignKey("vendor_transport_trips.id"), nullable=False
    )
    leg_order = Column(
        Integer, nullable=False, comment="1, 2, 3 ... in route order"
    )

    from_location = Column(String, nullable=False)
    from_site_id = Column(
        BigInteger,
        nullable=True,
        comment=(
            "Optional. References sites.id in projects DB (cross-DB, no FK). "
            "Set when the from-point is a known site from the master sites list."
        ),
    )
    from_odometer = Column(Float, nullable=True)

    to_location = Column(String, nullable=False)
    to_site_id = Column(
        BigInteger,
        nullable=True,
        comment=(
            "Optional. References sites.id in projects DB (cross-DB, no FK). "
            "Set when the to-point is a known site from the master sites list."
        ),
    )
    to_odometer = Column(Float, nullable=True)

    leg_km = Column(Float, nullable=False, default=0)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class VendorBillTrip(ReimbursementBase):
    """
    Link table — transport bill ↔ vendor_transport_trips.
    Each trip can be billed exactly ONCE (vendor_transport_trip_id is unique).
    """

    __tablename__ = "vendor_bill_trips"
    __table_args__ = (
        Index("ix_vendor_bill_trips_vendor_bill_id", "vendor_bill_id"),
        Index(
            "ix_vendor_bill_trips_trip_id",
            "vendor_transport_trip_id",
            unique=True,
        ),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    vendor_bill_id = Column(
        BigInteger, ForeignKey("vendor_bills.id"), nullable=False
    )
    vendor_transport_trip_id = Column(
        BigInteger,
        nullable=False,
        comment="References vendor_transport_trips.id in attendance DB (cross-DB, no FK)",
    )
    expected_amount = Column(
        Float,
        nullable=False,
        comment="Snapshot of trip_amount at bill-generation time",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class VendorBillZohoEvent(ReimbursementBase):
    """
    Webhook audit log for two-way sync. Every Zoho push (bill edit, bill
    delete, payment created/deleted) is inserted here with the raw payload
    BEFORE we mutate any other table — so failed handlers can be replayed
    and we have a forensic record of what Zoho told us and when.
    """

    __tablename__ = "vendor_bill_zoho_events"
    __table_args__ = (
        Index("ix_vendor_bill_zoho_events_zoho_bill_id", "zoho_bill_id"),
        Index("ix_vendor_bill_zoho_events_vendor_bill_id", "vendor_bill_id"),
        Index("ix_vendor_bill_zoho_events_event_type", "event_type"),
        Index("ix_vendor_bill_zoho_events_processed", "processed"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    event_type = Column(
        String,
        nullable=False,
        comment=(
            "'bill.updated', 'bill.deleted', 'payment.created', 'payment.deleted'"
        ),
    )
    zoho_bill_id = Column(
        String,
        nullable=True,
        comment="Zoho bill_id from the payload (may be null for malformed events)",
    )
    vendor_bill_id = Column(
        BigInteger,
        ForeignKey("vendor_bills.id"),
        nullable=True,
        comment="Resolved local bill row (null if Zoho bill not present locally)",
    )
    payload = Column(
        Text,
        nullable=False,
        comment="Raw JSON payload from Zoho webhook (stored as text for safety)",
    )
    processed = Column(
        SmallInteger,
        nullable=False,
        default=0,
        comment="0=pending, 1=ok, 2=error",
    )
    error_message = Column(Text, nullable=True)
    received_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    processed_at = Column(TIMESTAMP(timezone=True), nullable=True)


# ═════════════════════════════════════════════════════════════
# Inventory module — items, per-site assignments, movement ledger
# ═════════════════════════════════════════════════════════════
# Items are line-item masters pulled from Zoho Books. Ops then
# tags each item with a category (local enum) and assigns it to
# one project + multiple sites with a per-site reorder threshold.
# Stock balances are NEVER stored — they're computed in real time
# from the inventory_item_movements ledger so we have a single
# source of truth and no drift.
# Lives in projects DB alongside projects/sites/circles.
# ═════════════════════════════════════════════════════════════


class InventoryItem(ProjectsBase):
    """
    Item master — synced from Zoho Books line items.
    One row per Zoho item; category is set locally (post-sync) via
    POST /inventory/{id}/category. Sync NEVER touches category_code.
    """

    __tablename__ = "inventory_items"
    __table_args__ = (
        Index("ix_inventory_items_zoho_item_id", "zoho_item_id"),
        Index("ix_inventory_items_sku", "sku"),
        Index("ix_inventory_items_category_code", "category_code"),
        Index("ix_inventory_items_is_active", "is_active"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    zoho_item_id = Column(
        String,
        nullable=True,
        unique=True,
        comment="Zoho Books item_id; NULL for manually added items",
    )
    name = Column(String, nullable=False)
    sku = Column(String, nullable=True, comment="Zoho SKU; not all items have one")
    product_type = Column(
        String,
        nullable=True,
        comment=(
            "Zoho item.product_type — 'goods' or 'service'. Tells whether a "
            "synced item is a physical good or a service item. NULL if Zoho "
            "omits it on the payload."
        ),
    )
    item_type = Column(
        String,
        nullable=True,
        comment=(
            "Zoho item.item_type — 'inventory' when 'Track Inventory' is "
            "enabled (goods only), else 'sales' / 'purchases' / "
            "'sales_and_purchases'. Determines whether an inventory account "
            "and stock fields are present."
        ),
    )
    track_inventory = Column(
        SmallInteger,
        nullable=False,
        server_default="0",
        comment=(
            "Derived from item_type: 1 when Zoho inventory tracking is on "
            "(item_type='inventory'), 0 otherwise. 1 = item carries an "
            "inventory account + live stock; 0 = non-tracked good or service."
        ),
    )
    category_code = Column(
        SmallInteger,
        nullable=True,
        comment=(
            "ItemCategory enum code (1=Electrical, 2=Civil, 3=Mechanical, "
            "4=Safety, 5=General). NULL = freshly synced, awaiting category."
        ),
    )
    unit = Column(
        String,
        nullable=True,
        comment="Unit of measure from Zoho (Set, Bag, Ton, Meter, Nos, ...)",
    )
    unit_cost = Column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
        comment="Master purchase cost from Zoho; drives Total Stock Value KPI",
    )
    stock_on_hand = Column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
        comment=(
            "Live stock count from Zoho's items API (`stock_on_hand`). Refreshed "
            "on every sync. Zoho is the source of truth — we don't maintain a "
            "ledger; bills created on Zoho move this number automatically."
        ),
    )
    available_stock = Column(
        Numeric(12, 2),
        nullable=False,
        server_default="0",
        comment="Zoho `available_stock` (stock_on_hand minus reservations).",
    )
    stock_value_zoho = Column(
        Numeric(14, 2),
        nullable=True,
        comment=(
            "Zoho's pre-computed stock value if present in the payload. "
            "Fallback for display = stock_on_hand × unit_cost computed at query time."
        ),
    )
    description = Column(Text, nullable=True)
    is_active = Column(SmallInteger, nullable=False, default=1)
    # Chart-of-Accounts references from Zoho. All 6 captured per item at
    # sync time — director may use them downstream (bill generation,
    # reports, audits). NULL when Zoho omits the field for an item type.
    sales_account_id = Column(
        String,
        nullable=True,
        comment="Zoho item.account_id — Sales account (income side)",
    )
    sales_account_name = Column(
        String,
        nullable=True,
        comment="Zoho item.account_name — Sales account name",
    )
    sales_account_type = Column(
        String,
        nullable=True,
        comment="Zoho chartofaccounts.account_type for the Sales account (e.g. 'income')",
    )
    sales_account_code = Column(
        String,
        nullable=True,
        comment="Zoho chartofaccounts.account_code for the Sales account",
    )
    purchase_account_id = Column(
        String,
        nullable=True,
        comment="Zoho item.purchase_account_id — Purchase account (expense side)",
    )
    purchase_account_name = Column(
        String,
        nullable=True,
        comment="Zoho item.purchase_account_name — Purchase account name",
    )
    purchase_account_type = Column(
        String,
        nullable=True,
        comment="Zoho chartofaccounts.account_type for the Purchase account (e.g. 'expense', 'cost_of_goods_sold')",
    )
    purchase_account_code = Column(
        String,
        nullable=True,
        comment="Zoho chartofaccounts.account_code for the Purchase account",
    )
    inventory_account_id = Column(
        String,
        nullable=True,
        comment="Zoho item.inventory_account_id — Inventory account (asset side; only when inventory tracking on)",
    )
    inventory_account_name = Column(
        String,
        nullable=True,
        comment="Zoho item.inventory_account_name — Inventory account name",
    )
    inventory_account_type = Column(
        String,
        nullable=True,
        comment="Zoho chartofaccounts.account_type for the Inventory account (e.g. 'stock', 'other_asset')",
    )
    inventory_account_code = Column(
        String,
        nullable=True,
        comment="Zoho chartofaccounts.account_code for the Inventory account",
    )
    last_synced_at = Column(
        TIMESTAMP(timezone=True),
        nullable=True,
        comment="When this row was last refreshed from Zoho",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class InventoryItemSiteAssignment(ProjectsBase):
    """
    Item ↔ project assignment.

    One row per (item, project) the item is active on. Multiple projects
    per item are allowed (the Stock Register dropdown is multi-select).

    `site_id` and `min_stock_threshold` are nullable — kept on the schema
    so a future per-site allocation feature can write into them without
    another migration, but the current product flow only assigns at the
    project level and leaves both NULL.
    """

    __tablename__ = "inventory_item_site_assignments"
    __table_args__ = (
        Index("ix_inv_item_site_assignments_item_id", "item_id"),
        Index("ix_inv_item_site_assignments_project_id", "project_id"),
        Index("ix_inv_item_site_assignments_site_id", "site_id"),
        Index("ix_inv_item_site_assignments_is_active", "is_active"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    item_id = Column(BigInteger, ForeignKey("inventory_items.id"), nullable=False)
    project_id = Column(BigInteger, ForeignKey("projects.id"), nullable=False)
    site_id = Column(
        BigInteger,
        ForeignKey("sites.id"),
        nullable=True,
        comment="Reserved for future per-site allocation; NULL under the current project-only flow",
    )
    min_stock_threshold = Column(
        Numeric(12, 2),
        nullable=True,
        comment=(
            "Per-item reorder point (lives on the assignment row, one per "
            "active item↔project pair). When live in_stock drops at or below "
            "this, the row's stock_status switches to Low Stock."
        ),
    )
    assigned_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB — who assigned this item to the site",
    )
    assigned_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    is_active = Column(SmallInteger, nullable=False, default=1)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class InventoryItemMovement(ProjectsBase):
    """
    Append-only ledger of stock IN/OUT movements per (item, project, site).

    movement_type = 1 (IN)  → reserved for future Zoho-bill sync.
    movement_type = 2 (OUT) → consumption recorded on work-exit.

    `current_stock` is NEVER stored on any table — it is computed as
    SUM(IN.qty) − SUM(OUT.qty) filtered on (item_id, project_id, site_id).
    `last_in_at` is computed as MAX(movement_date) WHERE movement_type=IN.
    """

    __tablename__ = "inventory_item_movements"
    __table_args__ = (
        Index("ix_inv_item_movements_item_id", "item_id"),
        Index("ix_inv_item_movements_project_id", "project_id"),
        Index("ix_inv_item_movements_site_id", "site_id"),
        Index("ix_inv_item_movements_movement_date", "movement_date"),
        Index("ix_inv_item_movements_movement_type", "movement_type"),
        Index("ix_inv_item_movements_zoho_synced", "zoho_synced"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    item_id = Column(BigInteger, ForeignKey("inventory_items.id"), nullable=False)
    project_id = Column(BigInteger, ForeignKey("projects.id"), nullable=False)
    site_id = Column(BigInteger, ForeignKey("sites.id"), nullable=False)
    movement_type = Column(
        SmallInteger,
        nullable=False,
        comment="1=IN (Zoho bill receipt), 2=OUT (work-exit consumption)",
    )
    quantity = Column(
        Numeric(12, 2),
        nullable=False,
        comment="Always positive; sign is implicit in movement_type",
    )
    movement_date = Column(
        Date,
        nullable=False,
        comment="Business date the movement happened (work-exit date, not row insert)",
    )
    employee_id = Column(
        BigInteger,
        nullable=True,
        comment="References employees.employee_id in employees DB — who performed the work-exit",
    )
    vendor_id = Column(
        BigInteger,
        nullable=True,
        comment="References vendors.id in employees DB — when the consumption is by a vendor crew",
    )
    work_assignment_id = Column(
        BigInteger,
        nullable=True,
        comment="References work_assignments.id or vendor_work_assignments.id in attendance DB",
    )
    notes = Column(Text, nullable=True)
    zoho_synced = Column(
        SmallInteger,
        nullable=False,
        default=0,
        comment="0=pending push to Zoho, 1=synced; powers 'Pending Zoho Sync' KPI",
    )
    created_by = Column(
        BigInteger,
        nullable=False,
        comment="References employees.employee_id in employees DB",
    )
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


class InventoryBillLine(ProjectsBase):
    """
    Per-line snapshot of a Zoho vendor bill, kept in projects DB so the
    Movement Log can look up an item's most-recent bill_number with a
    local join (no cross-DB hop).

    Source of truth lives in Zoho. We mirror line_items[] via the
    existing /vendor/bills/sync flow — that endpoint already pulls the
    bill detail; this table just persists the per-line view.

    `vendor_bill_id` is a BigInt with no FK because `vendor_bills` lives
    in reimbursement DB. Same pattern used elsewhere for cross-DB refs.
    `bill_number`, `bill_date`, `vendor_id` are denormalized so reads
    don't need to hop databases.
    """

    __tablename__ = "inventory_bill_lines"
    __table_args__ = (
        Index("ix_inventory_bill_lines_zoho_bill_id", "zoho_bill_id"),
        Index("ix_inventory_bill_lines_zoho_item_id", "zoho_item_id"),
        Index("ix_inventory_bill_lines_item_id", "item_id"),
        Index("ix_inventory_bill_lines_bill_date", "bill_date"),
        Index(
            "uq_inventory_bill_lines_zoho_line",
            "zoho_bill_id",
            "zoho_line_item_id",
            unique=True,
        ),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    vendor_bill_id = Column(
        BigInteger,
        nullable=True,
        comment="References vendor_bills.id in reimbursement DB (cross-DB; no FK).",
    )
    zoho_bill_id = Column(String, nullable=False)
    zoho_line_item_id = Column(String, nullable=False)
    bill_number = Column(String, nullable=True, comment="Denormalized from vendor_bills")
    bill_date = Column(Date, nullable=True, comment="Denormalized from vendor_bills")
    vendor_id = Column(
        BigInteger,
        nullable=True,
        comment="References vendors.id in employees DB (cross-DB; no FK).",
    )
    zoho_item_id = Column(
        String,
        nullable=True,
        comment="Zoho item_id; matches inventory_items.zoho_item_id.",
    )
    item_id = Column(
        BigInteger,
        ForeignKey("inventory_items.id"),
        nullable=True,
        comment="Resolved at sync time; NULL if the Zoho item isn't in our local inventory_items yet.",
    )
    quantity = Column(Numeric(12, 2), nullable=False, server_default="0")
    rate = Column(Numeric(12, 2), nullable=False, server_default="0")
    is_active = Column(SmallInteger, nullable=False, default=1)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class InventoryZohoSyncLog(ProjectsBase):
    """
    Audit trail for Zoho Books item sync runs — mirrors VendorZohoSyncLog.
    completed_at of the latest successful row is the cursor for incremental sync.
    """

    __tablename__ = "inventory_zoho_sync_logs"
    __table_args__ = (
        Index("ix_inventory_zoho_sync_logs_started_at", "started_at"),
        Index("ix_inventory_zoho_sync_logs_status", "status"),
        Index("ix_inventory_zoho_sync_logs_triggered_by", "triggered_by"),
    )

    id = Column(BigInteger, primary_key=True, unique=True, nullable=False)
    sync_type = Column(
        SmallInteger,
        nullable=False,
        comment="1=Full, 2=Incremental, 3=Single, 4=Webhook",
    )
    triggered_by = Column(
        BigInteger,
        nullable=True,
        comment="References employees.employee_id; NULL for scheduled/system runs",
    )
    started_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at = Column(TIMESTAMP(timezone=True), nullable=True)
    status = Column(
        SmallInteger,
        nullable=False,
        default=1,
        comment="1=Running, 2=Success, 3=Failed, 4=Partial",
    )
    items_fetched = Column(Integer, nullable=False, default=0)
    items_created = Column(Integer, nullable=False, default=0)
    items_updated = Column(Integer, nullable=False, default=0)
    items_failed = Column(Integer, nullable=False, default=0)
    error_message = Column(Text, nullable=True)
    error_payload = Column(
        Text, nullable=True, comment="Full error JSON as text for debugging"
    )


# Public marketing-site "Connect with us / Book a demo" form submissions.
# Lives in the projects DB as it has no employee/role/auth context.
class ConnectionRequest(ProjectsBase):
    __tablename__ = "connection_requests"
    __table_args__ = (
        Index("ix_connection_requests_work_email", "work_email"),
        Index("ix_connection_requests_created_at", "created_at"),
    )

    id = Column(BigInteger, primary_key=True, autoincrement=True, nullable=False)
    full_name = Column(String(120), nullable=False)
    company = Column(String(200), nullable=True)
    work_email = Column(String(255), nullable=False)
    country_code = Column(String(8), nullable=True)
    phone = Column(String(20), nullable=True)
    workforce_size = Column(String(20), nullable=True)
    message = Column(
        Text,
        nullable=True,
        comment="Optional 'What are you trying to fix?' free-text answer",
    )
    is_active = Column(SmallInteger, nullable=False, default=1)
    created_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at = Column(
        TIMESTAMP(timezone=True), nullable=False, server_default=func.now()
    )


# Create tables in each DB
# if employees_engine:
#     EmployeesBase.metadata.create_all(bind=employees_engine)
# if roles_engine:
#     RolesBase.metadata.create_all(bind=roles_engine)
# if projects_engine:
#     ProjectsBase.metadata.create_all(bind=projects_engine)
# if attendance_engine:
#     AttendanceBase.metadata.create_all(bind=attendance_engine)
# if reimbursement_engine:
#     ReimbursementBase.metadata.create_all(bind=reimbursement_engine)
    

# ---------------------------------------------------------------------------
# Re-exports from feature-specific model modules.
# As the codebase grows, new models are defined in their own files under
# app/models/ and re-exported here to preserve the
# `from app.models.model import X` import surface used throughout the app.
# ---------------------------------------------------------------------------
from app.models.budget import (  # noqa: E402,F401
    BudgetApproval,
    BudgetMaterial,
    BudgetMiscCost,
    BudgetPO,
    BudgetPOActivity,
    BudgetSiteTarget,
    BudgetTeamMember,
    BudgetTeamCustomization,
    BudgetVendor,
    ProjectBudget,
)

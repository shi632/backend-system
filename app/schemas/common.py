"""
Common schemas that can be reused across different modules
"""

from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, Field, field_validator
from pydantic_core import PydanticCustomError


# ============= Numeric Filter Schemas =============

class NumericFilterParams(BaseModel):
    """
    Schema for numeric filter parameters.
    Supports operations: equals, not equals, greater than, greater than or equal,
    less than, less than or equal, and between.
    
    This schema can be used across all APIs that need numeric filtering.
    
    Example usage:
        # Equals
        {"operator": "eq", "value": 100.0}
        
        # Greater than or equal
        {"operator": "gte", "value": 50.0}
        
        # Between two values
        {"operator": "between", "value": 10.0, "value_max": 100.0}
    """
    operator: str = Field(
        ..., 
        description="Filter operator: 'eq', 'neq', 'gt', 'gte', 'lt', 'lte', 'between'"
    )
    value: float = Field(..., description="Primary filter value")
    value_max: Optional[float] = Field(
        None, 
        description="Maximum value (required only for 'between' operator)"
    )
    
    @field_validator("operator")
    @classmethod
    def validate_operator(cls, v):
        """Validate that operator is one of the allowed values"""
        allowed = ["eq", "neq", "gt", "gte", "lt", "lte", "between"]
        if v not in allowed:
            raise PydanticCustomError(
                "custom",
                f"Operator must be one of: {', '.join(allowed)}"
            )
        return v
    
    @field_validator("value_max")
    @classmethod
    def validate_between_values(cls, v, info):
        """Ensure value_max is provided when operator is 'between'"""
        if info.data.get("operator") == "between" and v is None:
            raise PydanticCustomError(
                "custom",
                "value_max is required when operator is 'between'"
            )
        return v


# ============= Pagination Schemas =============

class PaginationMetadata(BaseModel):
    """
    Standard pagination metadata for all list APIs.
    Use this to ensure consistent field naming across all paginated responses.
    
    Example usage in your response schema:
        class MyDataResponse(PaginationMetadata):
            records: List[MyRecord] = []
            # Add any additional fields specific to your API
    """
    page: int = Field(..., description="Current page number (1-indexed)")
    page_size: int = Field(..., description="Number of records per page")
    total_count: int = Field(..., description="Total number of records")
    total_records: int = Field(..., description="Total number of records (duplicate of total_count for frontend compatibility)")
    total_pages: int = Field(..., description="Total number of pages")


# ============= Timestamp/Audit Schemas =============

class TimestampMixin(BaseModel):
    """
    Standard timestamp fields for record creation and updates.
    All timestamps should be returned as ISO 8601 strings (YYYY-MM-DDTHH:MM:SS).
    
    Use this as a mixin for schemas that need created_at/updated_at fields:
        class MyRecord(TimestampMixin):
            id: int
            name: str
            # created_at and updated_at inherited
    """
    created_at: Optional[datetime] = Field(None, description="Creation timestamp (ISO 8601 format)")
    updated_at: Optional[datetime] = Field(None, description="Last update timestamp (ISO 8601 format)")


class AuditMixin(BaseModel):
    """
    Standard audit fields for tracking who created/modified records.
    
    Use this as a mixin for schemas that need audit trail:
        class MyRecord(AuditMixin):
            id: int
            name: str
            # created_by, updated_by, etc. inherited
    """
    created_by: Optional[int] = Field(None, description="Employee ID who created the record")
    created_by_name: Optional[str] = Field(None, description="Name of employee who created the record")
    updated_by: Optional[int] = Field(None, description="Employee ID who last updated the record")
    updated_by_name: Optional[str] = Field(None, description="Name of employee who last updated the record")


class SubmissionAuditMixin(BaseModel):
    """
    Standard audit fields for submission workflows.
    
    Use this for schemas that track submission details:
        class MySubmission(SubmissionAuditMixin):
            id: int
            status: int
            # submitted_by, submitted_at, etc. inherited
    """
    submitted_by: Optional[int] = Field(None, description="Employee ID who submitted")
    submitted_by_name: Optional[str] = Field(None, description="Name of employee who submitted")
    submitted_at: Optional[datetime] = Field(None, description="Submission timestamp (ISO 8601 format)")
    submitted_role: Optional[str] = Field(None, description="Role of the submitter")


# ============= Common Data Structures =============

class StatusInfo(BaseModel):
    """
    Standard status representation with code and label.
    Use this consistently across all APIs that return status information.
    
    Example:
        status = StatusInfo(code=1, label="ACTIVE")
    """
    code: int = Field(..., description="Status code")
    label: str = Field(..., description="Human-readable status label")


class IDNamePair(BaseModel):
    """
    Standard ID-Name pair for reference data.
    Use this for dropdown options, lookup references, etc.
    
    Example:
        client = IDNamePair(id=123, name="ABC Corporation")
    """
    id: int = Field(..., description="Unique identifier")
    name: str = Field(..., description="Display name")


class EmployeeBasicInfo(BaseModel):
    """
    Standard employee basic information.
    Use this consistently when returning employee references.
    """
    id: int = Field(..., description="Employee ID")
    name: str = Field(..., description="Employee name")
    employee_code: Optional[str] = Field(None, description="Employee code")


# ============= Common Response Patterns =============

class BulkOperationResult(BaseModel):
    """
    Standard result format for bulk operations (upload, import, etc.).
    Use this to ensure consistent response format for all bulk operations.
    
    Example:
        result = BulkOperationResult(
            total_rows=100,
            success_count=95,
            error_count=5,
            errors=["Row 3: Invalid data", "Row 7: Missing field"]
        )
    """
    total_rows: int = Field(..., description="Total number of rows processed")
    success_count: int = Field(..., description="Number of rows successfully processed")
    error_count: int = Field(..., description="Number of rows with errors")
    errors: List[str] = Field(default_factory=list, description="List of error messages")


class FileUploadResponse(BaseModel):
    """
    Standard response for file upload operations.
    Use this to ensure consistent file upload response format.
    """
    file_id: str = Field(..., description="Unique identifier for the uploaded file")
    file_name: str = Field(..., description="Original filename")
    file_size: Optional[int] = Field(None, description="File size in bytes")
    uploaded_at: str = Field(..., description="Upload timestamp (ISO 8601 format)")

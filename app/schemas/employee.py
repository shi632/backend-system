from datetime import date
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app.utils.utils import normalize_string
from app.validators.common_validators import PaginationSchema, validate_coordinates

from app.schemas.salary import SalaryCreate


def parse_iso_date(*, value: Any, field: Field):
    """
    Parse a value into a date object if it's a valid ISO format date string.
    Raises a PydanticCustomError if the value is not a valid ISO format date.
    """
    msg = f"{field.field_name} must be a valid ISO format date (YYYY-MM-DD)"
    try:
        if isinstance(value, str):
            value = date.fromisoformat(value)
        else:
            raise PydanticCustomError(
                "custom",
                msg,
            )
    except ValueError:
        raise PydanticCustomError(
            "custom",
            msg,
        )
    return value


def validate_phone_number(value: Any, field: Field):
    """
    Validate the phone number format. The phone number must include a country code,
    start with a '+' sign, and be between 8 and 16 characters long.
    """
    if not isinstance(value, str):
        raise PydanticCustomError(
            "custom",
            f"Invalid {field.field_name} number format.",
        )
    if not value.startswith("+"):
        raise PydanticCustomError(
            "custom",
            f"{field.field_name} must include a country code and start with a '+' sign.",
        )
    if not value[1:].isdigit():
        raise PydanticCustomError(
            "custom",
            f"{field.field_name} must contain only digits after the '+' sign.",
        )
    if len(value) < 8 or len(value) > 16:
        raise PydanticCustomError(
            "custom",
            f"{field.field_name} must be between 8 and 16 characters long, including the country code.",
        )
    return value


# Core Employee Info (Required)
class EmployeeCore(BaseModel):
    email: EmailStr
    employee_code: str = Field(..., min_length=1)
    first_name: str = Field(..., min_length=1)
    middle_name: Optional[str] = Field(default=None)
    last_name: Optional[str] = Field(min_length=1, default=None)
    short_name: Optional[str] = Field(default=None)
    phone: str = Field(..., min_length=8, max_length=16)
    date_of_birth: Optional[date] = Field(default=None)
    gender: Optional[str] = Field(default=None)

    # Add validation for compulsary fields
    @field_validator(
        "email",
        "employee_code",
        "first_name",
        "phone",
        mode="before",
    )
    @classmethod
    def validate_non_empty(cls, value, field):
        if not value:
            raise PydanticCustomError(
                "custom",  # type
                f"{field.field_name} is required",  # msg
            )
        return value

    # Add validation to validate email format
    @field_validator("email", mode="before")
    @classmethod
    def validate_email(cls, value):
        if "@" not in value or "." not in value.split("@")[-1]:
            raise PydanticCustomError(
                "custom",
                "Invalid email format",
            )
        return value

    @field_validator("middle_name", "short_name", "last_name", mode="before")
    @classmethod
    def convert_empty_to_none(cls, value):
        return value if value else None

    # Add validation on date_of_birth
    @field_validator("date_of_birth", mode="before")
    @classmethod
    def validate_date_of_birth(cls, value, field):
        if value:
            return parse_iso_date(value=value, field=field)
        return None

    # Add validation for phone number considering phone number format with country code
    @field_validator("phone", mode="before")
    @classmethod
    def validate_phone(cls, value, field):
        if not value:
            return None

        return validate_phone_number(value=value, field=field)

    # Add validation for gender the input must be between the specified values
    @field_validator("gender", mode="before")
    @classmethod
    def validate_gender(cls, value, field):
        if not value:
            return None
        allowed_genders = ["male", "female", "other"]
        if value.lower() not in allowed_genders:
            raise PydanticCustomError(
                "custom",
                f"Invalid {field.field_name}. Must be one of: {', '.join(allowed_genders)}",
            )
        return value


class EmployeeJobDetailsCreate(BaseModel):
    circle: str
    designation: str
    department: str
    branch: str
    division: str
    date_of_joining: date
    reporting_manager: int
    date_of_leaving: Optional[date] = Field(default=None)

    @field_validator("circle", mode="before")
    @classmethod
    def validate_circle_code(cls, val):
        if not isinstance(val, str):
            raise PydanticCustomError("custom", "Circle code must be a string")
        if not val or not val.strip():
            raise PydanticCustomError("custom", "Circle code is required")
        if len(val) < 2 or len(val) > 3:
            raise PydanticCustomError(
                "custom",
                "Circle code must be at least 2 and at most 3 uppercase alphabetic characters",
            )
        if not val.isalpha():
            raise PydanticCustomError(
                "custom", "Circle code must contain only Alphabets"
            )
        if val.upper() != val:
            raise PydanticCustomError("custom", "Circle code must be in uppercase")
        return val

    @field_validator(
        "designation",
        "department",
        "branch",
        "division",
        mode="before",
    )
    @classmethod
    def validate_non_empty(cls, value, field):
        if not value:
            raise PydanticCustomError(
                "custom",  # type
                f"{field.field_name} is required",  # msg
            )
        return value

    @field_validator("date_of_joining", mode="before")
    @classmethod
    def validate_date_of_joining(cls, value, field):
        return parse_iso_date(value=value, field=field)

    @field_validator("reporting_manager", mode="before")
    @classmethod
    def validate_reporting_manager_id(cls, value, field):
        if value is None:
            raise PydanticCustomError(
                "custom",
                f"{field.field_name} is required",
            )
        if not isinstance(value, int) or value <= 0:
            raise PydanticCustomError(
                "custom",
                f"Invalid {field.field_name}. Reporting manager ID must be a positive integer.",
            )
        return value

    @field_validator("date_of_leaving", mode="before")
    @classmethod
    def validate_date_of_leaving(cls, value, field):
        if value:
            return parse_iso_date(value=value, field=field)
        return None


class EmployeeOfficialLocationCreate(BaseModel):
    latitude: float
    longitude: float

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def validate_coordinates(cls, val, info):
        return validate_coordinates(val, info)


# Employee Details (Optional Info)
class EmployeeDetailsCreate(BaseModel):
    fathers_name: Optional[str] = Field(default=None)
    mothers_name: Optional[str] = Field(default=None)
    marital_status: Optional[str] = Field(default=None)
    spouse_name: Optional[str] = Field(default=None)
    alternate_phone: Optional[str] = Field(default=None, min_length=7, max_length=15)
    pan_no: Optional[str] = Field(default=None, min_length=10, max_length=10)
    adhar_no: Optional[str] = Field(default=None, min_length=12, max_length=12)

    @field_validator(
        "fathers_name",
        "mothers_name",
        "spouse_name",
        "pan_no",
        "adhar_no",
        mode="before",
    )
    @classmethod
    def convert_empty_to_none(cls, value):
        return value if value else None

    @field_validator("alternate_phone", mode="before")
    @classmethod
    def validate_phone(cls, value, field):
        if not value:
            return None

        return validate_phone_number(value=value, field=field)

    @field_validator("marital_status", mode="before")
    @classmethod
    def validate_marital_status(cls, value, field):
        if not value:
            return None
        if str(value).lower() not in [
            "single",
            "married",
            "widow",
            "widower",
            "divorced",
        ]:
            raise PydanticCustomError(
                "custom",
                f"Invalid {field.field_name}. Must be one of: Single, Married, Widow, Widower, Divorced",
            )
        return value

    # Add validation for PAN number format
    @field_validator("pan_no", mode="before")
    @classmethod
    def validate_pan_no(cls, value, field):
        if not value:
            return None
        if not isinstance(value, str) or len(value) != 10 or not value.isalnum():
            raise PydanticCustomError(
                "custom",
                f"Invalid {field.field_name}. PAN number must be a 10-character alphanumeric string",
            )
        return value

    # Add validation for Aadhar number format
    @field_validator("adhar_no", mode="before")
    @classmethod
    def validate_adhar_no(cls, value, field):
        if not value:
            return None
        if not isinstance(value, str) or len(value) != 12 or not value.isdigit():
            raise PydanticCustomError(
                "custom",
                f"Invalid {field.field_name}. Aadhar number must be a 12-digit number",
            )
        return value

    @model_validator(mode="before")
    @classmethod
    def validate_marital_logic(cls, values: dict[str, Any]):
        marital = values.get("marital_status")
        spouse = values.get("spouse_name")

        if str(marital).lower() == "married" and not spouse:
            raise PydanticCustomError(
                "custom",
                "Spouse name is required when marital status is 'Married'",
            )

        if (
            str(marital).lower() in ["single", "widow", "widower", "divorced"]
            and spouse
        ):
            raise PydanticCustomError(
                "custom",
                "Spouse name should not be provided for non-married employees",
            )

        # Add validation if marital status not provided and spouse name is provided
        if not marital and spouse:
            raise PydanticCustomError(
                "custom",
                "Marital status is required when spouse name is provided",
            )

        return values


# Address Details (Optional Info)
class EmployeeAddressCreate(BaseModel):
    type: Optional[str] = Field(default=None, pattern="^(present|permanent)$")
    res_no: Optional[str] = Field(default=None)
    res_name: Optional[str] = Field(default=None)
    road_street: Optional[str] = Field(default=None)
    locality_area: Optional[str] = Field(default=None)
    city: Optional[str] = Field(default=None, min_length=1)
    state: Optional[str] = Field(default=None, min_length=1)
    pincode: Optional[int] = Field(default=None, ge=100, le=9999999999)

    # Add validation if the field is empty
    @field_validator(
        "res_no",
        "res_name",
        "road_street",
        "locality_area",
        "city",
        "state",
        mode="before",
    )
    @classmethod
    def convert_empty_to_none(cls, value):
        return value if value else None

    @field_validator("type", mode="before")
    @classmethod
    def validate_address_type(cls, value, field):
        if not value:
            return None

        if value and str(value).lower() not in ["present", "permanent"]:
            raise PydanticCustomError(
                "custom",
                f"Invalid {field.field_name}. Address type must be either 'present' or 'permanent'",
            )
        return value

    @field_validator("pincode", mode="before")
    @classmethod
    def validate_pincode(cls, value):
        if value is None or value == "":
            return None

        # Accept numeric strings ("10022") as well as ints; postal codes
        # are not Indian-specific, so allow any 3–10 digit positive number
        # (covers AU 4, US 5, IN 6, JP 7, US ZIP+4 9, etc).
        try:
            value = int(value)
        except (TypeError, ValueError):
            raise PydanticCustomError(
                "custom",
                "Pincode must be a numeric postal code",
            )

        if not (100 <= value <= 9999999999):
            raise PydanticCustomError(
                "custom",
                "Pincode must be a 3 to 10 digit number",
            )
        return value

    @model_validator(mode="before")
    @classmethod
    def validate_address_logic(cls, values: dict[str, Any]) -> dict[str, Any]:
        required_fields = [
            "type",
            "res_no",
            "res_name",
            "road_street",
            "locality_area",
            "city",
            "state",
            "pincode",
        ]
        provided_fields = [field for field in required_fields if values.get(field)]

        if provided_fields and len(provided_fields) != len(required_fields):
            missing_fields = [
                field for field in required_fields if field not in provided_fields
            ]
            raise PydanticCustomError(
                "custom",
                f"The following address fields are missing: {', '.join(missing_fields)}. If any address field is provided, all address fields must be filled.",
            )

        return values

    # Add validation for address that there should be at most to objects in array one for present and other for permanent
    # @model_validator(mode="before")
    # @classmethod
    # def validate_address_type_logic(cls, values: dict[str, Any]) -> dict[str, Any]:
    #     print(values)
    #     address_types = [address.get("type") for address in values if address.get("type")]
    #     if len(address_types) > 2:
    #         raise PydanticCustomError(
    #             "custom",
    #             "There can be at most two addresses: one for 'present' and one for 'permanent'.",
    #         )
    #     if address_types.count("present") > 1 or address_types.count("permanent") > 1:
    #         raise PydanticCustomError(
    #             "custom",
    #             "There can only be one 'present' address and one 'permanent' address.",
    #         )
    #     return values


# Combine Everything
class CompleteEmployeeDetails(BaseModel):
    role_id: int
    core: EmployeeCore
    job_details: EmployeeJobDetailsCreate
    emp_details: Optional[EmployeeDetailsCreate] = None
    addresses: Optional[List[EmployeeAddressCreate]] = None
    official_location: EmployeeOfficialLocationCreate
    salary: Optional[SalaryCreate] = None

    # Add validation for role_id
    @field_validator("role_id", mode="before")
    @classmethod
    def validate_role_id(cls, value, field):
        if not value:
            raise PydanticCustomError(
                "custom",
                f"{field.field_name} is required",
            )
        if not isinstance(value, int) or value <= 0:
            raise PydanticCustomError(
                "custom",
                f"Invalid {field.field_name}. Role ID must be a positive integer.",
            )
        return value


class UpdateEmployeeDetails(BaseModel):
    core: EmployeeCore
    job_details: EmployeeJobDetailsCreate
    emp_details: Optional[EmployeeDetailsCreate] = None
    addresses: Optional[List[EmployeeAddressCreate]] = None
    official_location: EmployeeOfficialLocationCreate = None
    salary: Optional[SalaryCreate] = None


class AssignEmployeeRoleRequest(BaseModel):
    employee_id: int
    role_id: int


class UpdateEmployeeRoleRequest(BaseModel):
    role_id: int


class EmployeeCoreResponse(BaseModel):
    employee_id: int
    employee_code: str
    email: str
    first_name: str
    middle_name: Optional[str]
    last_name: Optional[str]
    short_name: Optional[str]
    phone: str
    dob: Optional[Any]
    gender: Optional[str]
    is_active: int
    created_at: Optional[Any]
    role: Optional[dict]


class EmployeeDetailsSectionResponse(BaseModel):
    fathers_name: Optional[str]
    mothers_name: Optional[str]
    marital_status: Optional[str]
    spouse_name: Optional[str]
    alternate_phone: Optional[str]
    pan_no: Optional[str]
    adhar_no: Optional[str]


class EmployeeOfficialLocationResponse(BaseModel):
    latitude: float
    longitude: float


class EmployeeAddressSectionResponse(BaseModel):
    type: Optional[str]
    res_no: Optional[str]
    res_name: Optional[str]
    road_street: Optional[str]
    locality_area: Optional[str]
    city: Optional[str]
    state: Optional[str]
    pincode: Optional[Any]


class EmployeeJobDetailsResponse(BaseModel):
    designation: Optional[str]
    circle: Optional[str]
    branch: Optional[str]
    department: Optional[str]
    division: Optional[str]
    date_of_joining: Optional[Any]
    date_of_leaving: Optional[Any]


class EmployeeDetailsResponse(BaseModel):
    core: EmployeeCoreResponse
    emp_details: EmployeeDetailsSectionResponse
    addresses: list[EmployeeAddressSectionResponse]
    job_details: EmployeeJobDetailsResponse
    official_location: Optional[EmployeeOfficialLocationResponse] = (
        None  # <-- Add this line
    )


def build_employee_details_response(
    employee,
    employee_details,
    present_address,
    permanent_address,
    employee_job_details,
    role_data,
    official_location,
):
    addresses = []
    if present_address:
        addresses.append(
            EmployeeAddressSectionResponse(
                type=getattr(present_address, "type", None),
                res_no=getattr(present_address, "res_no", None),
                res_name=getattr(present_address, "res_name", None),
                road_street=getattr(present_address, "road_street", None),
                locality_area=getattr(present_address, "locality_area", None),
                city=getattr(present_address, "city", None),
                state=getattr(present_address, "state", None),
                pincode=getattr(present_address, "pincode", None),
            )
        )
    if permanent_address:
        addresses.append(
            EmployeeAddressSectionResponse(
                type=getattr(permanent_address, "type", None),
                res_no=getattr(permanent_address, "res_no", None),
                res_name=getattr(permanent_address, "res_name", None),
                road_street=getattr(permanent_address, "road_street", None),
                locality_area=getattr(permanent_address, "locality_area", None),
                city=getattr(permanent_address, "city", None),
                state=getattr(permanent_address, "state", None),
                pincode=getattr(permanent_address, "pincode", None),
            )
        )
    if official_location:
        location_obj = EmployeeOfficialLocationResponse(
            latitude=official_location.latitude,
            longitude=official_location.longitude,
        )
    else:
        location_obj = None

    return EmployeeDetailsResponse(
        core=EmployeeCoreResponse(
            employee_id=employee.employee_id,
            employee_code=employee.employee_code,
            email=employee.email,  # changed from employee.email_id
            first_name=employee.first_name,
            middle_name=employee.middle_name,
            last_name=employee.last_name,
            short_name=employee.short_name,
            phone=employee.phone,
            dob=employee.date_of_birth,
            gender=employee.gender,
            is_active=employee.is_active,
            created_at=getattr(employee, "created_at", None),
            role=role_data,
        ),
        emp_details=EmployeeDetailsSectionResponse(
            fathers_name=getattr(employee_details, "fathers_name", None),
            mothers_name=getattr(employee_details, "mothers_name", None),
            marital_status=getattr(employee_details, "marital_status", None),
            spouse_name=getattr(employee_details, "spouse_name", None),
            alternate_phone=getattr(employee_details, "alternate_phone", None),
            pan_no=getattr(employee_details, "pan_no", None),
            adhar_no=getattr(employee_details, "adhar_no", None),
        ),
        addresses=addresses,
        job_details=EmployeeJobDetailsResponse(
            designation=getattr(employee_job_details, "designation", None),
            circle=getattr(employee_job_details, "circle", None),
            branch=getattr(employee_job_details, "branch", None),
            department=getattr(employee_job_details, "department", None),
            division=getattr(employee_job_details, "division", None),
            date_of_joining=getattr(employee_job_details, "date_of_joining", None),
            date_of_leaving=getattr(employee_job_details, "date_of_leaving", None),
        ),
        official_location=location_obj,
    )


def validate_file_id(val):
    """
    Validate that file_id is not empty or None.
    """
    if not isinstance(val, str):
        raise PydanticCustomError("custom", "File ID must be a string.")

    if not val or val.strip() == "":
        raise PydanticCustomError("custom", "File ID is required.")

    return normalize_string(val)


def validate_mapped_columns(val):
    """
    Validate that mapped_columns is a dictionary and not empty.
    """
    if not isinstance(val, dict):
        raise PydanticCustomError("custom", "Mapped columns must be a dictionary.")

    if not val:
        raise PydanticCustomError("custom", "Mapped columns cannot be empty.")

    return val


class EmployeeBulkPreview(BaseModel):
    file_id: str
    mapped_columns: Dict[str, str]

    @field_validator("file_id", mode="before")
    @classmethod
    def validate_file_id(cls, value, field):
        return validate_file_id(value)

    @field_validator("mapped_columns", mode="before")
    @classmethod
    def validate_mapped_columns(cls, value, field):
        return validate_mapped_columns(value)


class EmployeeBulkImport(BaseModel):
    file_id: str
    mapped_columns: Dict[str, str]

    @field_validator("file_id", mode="before")
    @classmethod
    def validate_file_id(cls, value, field):
        return validate_file_id(value)

    @field_validator("mapped_columns", mode="before")
    @classmethod
    def validate_mapped_columns(cls, value, field):
        return validate_mapped_columns(value)


class EmployeeFilters(PaginationSchema):
    is_active: Optional[int] = None
    circle: Optional[str] = None
    designation: Optional[str] = None
    role_id: Optional[str] = None
    search: Optional[str] = None
    from_date: Optional[str] = None
    to_date: Optional[str] = None
    columns: Optional[str] = None
    is_all: Optional[bool] = False

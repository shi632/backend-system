# Numeric Filtering System

## Overview

A robust, reusable numeric filtering solution that provides comprehensive filtering capabilities for numeric fields across the application. This system supports six filter operations: equals, not equals, greater than, greater than or equal to, less than, less than or equal to, and between.

## Architecture

The numeric filtering system consists of three main components:

### 1. Filter Operations Enum

**Location**: [app/utils/utils.py](../app/utils/utils.py)

```python
class NumericFilterOperator(str, Enum):
    """Enum for numeric filter operations"""
    EQUALS = "eq"                      # Equal to
    NOT_EQUALS = "neq"                 # Not equal to
    GREATER_THAN = "gt"                # Greater than
    GREATER_THAN_OR_EQUAL = "gte"      # Greater than or equal to
    LESS_THAN = "lt"                   # Less than
    LESS_THAN_OR_EQUAL = "lte"         # Less than or equal to
    BETWEEN = "between"                # Between two values (inclusive)
```

### 2. Utility Functions

**Location**: [app/utils/utils.py](../app/utils/utils.py)

#### `numeric_filter(query, column, filter_params)`

Apply numeric filters at the **database query level** (for direct table columns).

**Parameters**:

- `query`: SQLAlchemy query object
- `column`: SQLAlchemy column object to filter
- `filter_params`: Dictionary with:
    - `operator`: Filter operation (eq, neq, gt, gte, lt, lte, between)
    - `value`: Primary numeric value
    - `value_max`: Maximum value (required only for 'between')

**Example**:

```python
from app.utils.utils import numeric_filter

# Filter work done records where amount equals 100
query = numeric_filter(
    query,
    WorkDoneSubmission.amount,
    {"operator": "eq", "value": 100.0}
)

# Filter between two values
query = numeric_filter(
    query,
    Employee.salary,
    {"operator": "between", "value": 50000.0, "value_max": 100000.0}
)
```

#### `apply_numeric_filters_to_records(records, field_path, filter_params)`

Apply numeric filters at the **application level** (for aggregated/calculated fields).

**Parameters**:

- `records`: List of objects/records to filter
- `field_path`: Dot-notation path to the field (e.g., "work_done" or "assignee.total_cost")
- `filter_params`: Same as above

**Example**:

```python
from app.utils.utils import apply_numeric_filters_to_records

# Filter records where work_done >= 100
filtered_records = apply_numeric_filters_to_records(
    records,
    "work_done",
    {"operator": "gte", "value": 100.0}
)

# Filter nested field
filtered_records = apply_numeric_filters_to_records(
    records,
    "assignee.total_cost",
    {"operator": "lt", "value": 5000.0}
)
```

### 3. Pydantic Schemas

**Location**: [app/schemas/work_done.py](../app/schemas/work_done.py)

#### `NumericFilterParams`

Base schema for numeric filter validation:

```python
class NumericFilterParams(BaseModel):
    operator: str  # One of: eq, neq, gt, gte, lt, lte, between
    value: float
    value_max: Optional[float] = None  # Required only for 'between'
```

## Usage

### API Integration

#### 1. Add Filter Fields to Schema

```python
class YourFiltersSchema(PaginationSchema):
    # ... existing filters ...

    # Add numeric filter fields
    amount_filter: Optional[str] = Field(
        None,
        description='JSON string for amount filter. Example: {"operator": "gte", "value": 100.0}'
    )
    cost_filter: Optional[str] = Field(
        None,
        description='JSON string for cost filter'
    )
```

#### 2. Database-Level Filtering (Direct Columns)

For filtering on database columns (non-calculated fields):

```python
import json
from app.utils.utils import numeric_filter

# Extract filter from request
amount_filter = filters.amount_filter

# Parse JSON string
if amount_filter:
    try:
        filter_params = json.loads(amount_filter)
        # Apply to query
        query = numeric_filter(query, YourModel.amount, filter_params)
    except json.JSONDecodeError:
        pass  # Invalid JSON, skip filter
```

#### 3. Application-Level Filtering (Calculated Fields)

For filtering on calculated/aggregated fields:

```python
import json
from app.utils.utils import apply_numeric_filters_to_records

# After building records list
records = [...]  # Your records

# Apply filters
work_done_filter = filters.work_done_filter
if work_done_filter:
    try:
        filter_params = json.loads(work_done_filter)
        records = apply_numeric_filters_to_records(
            records,
            "work_done",  # Field path
            filter_params
        )
    except json.JSONDecodeError:
        pass
```

### API Request Examples

#### Example 1: Work Done Greater Than or Equal to 100

**Request**:

```bash
GET /api/work-done/records?work_done_filter={"operator":"gte","value":100.0}
```

**Query Parameter**:

```json
{
    "operator": "gte",
    "value": 100.0
}
```

#### Example 2: Salary Between 50,000 and 100,000

**Request**:

```bash
GET /api/work-done/records?salary_filter={"operator":"between","value":50000.0,"value_max":100000.0}
```

**Query Parameter**:

```json
{
    "operator": "between",
    "value": 50000.0,
    "value_max": 100000.0
}
```

#### Example 3: Total Cost Not Equal to 0

**Request**:

```bash
GET /api/work-done/records?total_cost_filter={"operator":"neq","value":0}
```

**Query Parameter**:

```json
{
    "operator": "neq",
    "value": 0
}
```

#### Example 4: Multiple Filters

**Request**:

```bash
GET /api/work-done/records?work_done_filter={"operator":"gte","value":100}&total_cost_filter={"operator":"lte","value":5000}
```

## Available Filter Operations

| Operator              | Code      | Description                             | Example                                                  |
| --------------------- | --------- | --------------------------------------- | -------------------------------------------------------- |
| Equals                | `eq`      | Field equals value                      | `{"operator": "eq", "value": 100}`                       |
| Not Equals            | `neq`     | Field does not equal value              | `{"operator": "neq", "value": 0}`                        |
| Greater Than          | `gt`      | Field is greater than value             | `{"operator": "gt", "value": 50}`                        |
| Greater Than or Equal | `gte`     | Field is greater than or equal to value | `{"operator": "gte", "value": 100}`                      |
| Less Than             | `lt`      | Field is less than value                | `{"operator": "lt", "value": 1000}`                      |
| Less Than or Equal    | `lte`     | Field is less than or equal to value    | `{"operator": "lte", "value": 500}`                      |
| Between               | `between` | Field is between two values (inclusive) | `{"operator": "between", "value": 10, "value_max": 100}` |

## Implementation in Work Done Records

The work done records API implements numeric filters for the following fields:

- **work_done**: Total work done amount
- **salary**: Total salary cost (total_salary_cost)
- **total_cost**: Total cost
- **transport**: Transport cost
- **material**: Material cost
- **misc**: Miscellaneous cost

### Filter Schema

**File**: [app/schemas/work_done.py](../app/schemas/work_done.py)
**Common Schema**: [app/schemas/common.py](../app/schemas/common.py)

```python
class WorkDoneRecordsFilters(PaginationSchema):
    # ... other filters ...

    work_done_filter: Optional[str] = Field(None, description="...")
    salary_filter: Optional[str] = Field(None, description="...")
    total_cost_filter: Optional[str] = Field(None, description="...")
    transport_filter: Optional[str] = Field(None, description="...")
    material_filter: Optional[str] = Field(None, description="...")
    misc_filter: Optional[str] = Field(None, description="...")
```

### Implementation

**File**: [app/crud/work_done/work_done_records.py](../app/crud/work_done/work_done_records.py)

Filters are applied after records are built but before pagination:

```python
# Parse and apply filters
if work_done_filter:
    filter_params = parse_filter_json(work_done_filter)
    if filter_params:
        records = apply_numeric_filters_to_records(
            records, "work_done", filter_params
        )
```

## Best Practices

### 1. Choose the Right Function

- **Use `numeric_filter()`** when filtering on direct database columns
    - More efficient (filters at DB level)
    - Reduces data transfer
    - Better performance for large datasets

- **Use `apply_numeric_filters_to_records()`** when:
    - Filtering on calculated/aggregated fields
    - Working with nested/joined data
    - Post-processing is required

### 2. Error Handling

Always wrap JSON parsing in try-catch:

```python
def parse_filter_json(filter_str: Optional[str]) -> Optional[Dict]:
    if not filter_str:
        return None
    try:
        return json.loads(filter_str)
    except (json.JSONDecodeError, TypeError):
        return None
```

### 3. Value Validation

The utility functions handle type conversion automatically:

- Non-numeric values are safely ignored
- None/null values skip filtering
- Invalid operators are silently ignored

### 4. Between Operation

For 'between' operations, the functions automatically:

- Validate that `value_max` is provided
- Order values correctly (min to max)
- Apply inclusive range filtering

## Testing Examples

### Python Test

```python
def test_numeric_filter_greater_than():
    # Setup
    records = [
        {"id": 1, "work_done": 50.0},
        {"id": 2, "work_done": 150.0},
        {"id": 3, "work_done": 200.0},
    ]

    # Apply filter
    filter_params = {"operator": "gt", "value": 100.0}
    result = apply_numeric_filters_to_records(
        records, "work_done", filter_params
    )

    # Assert
    assert len(result) == 2
    assert result[0]["id"] == 2
    assert result[1]["id"] == 3
```

### cURL Example

```bash
# Test equals filter
curl -X GET "http://localhost:8000/api/work-done/records?work_done_filter=%7B%22operator%22%3A%22eq%22%2C%22value%22%3A100.0%7D"

# Test between filter (URL encoded)
curl -X GET "http://localhost:8000/api/work-done/records?salary_filter=%7B%22operator%22%3A%22between%22%2C%22value%22%3A50000.0%2C%22value_max%22%3A100000.0%7D"
```

## Extending to Other APIs

To add numeric filtering to other endpoints:

### Step 1: Add Filter Fields to Schema

```python
class YourFiltersSchema(BaseModel):
    amount_filter: Optional[str] = Field(None, description="...")
    price_filter: Optional[str] = Field(None, description="...")
```

### Step 2: Import Utilities

```python
from app.utils.utils import numeric_filter, apply_numeric_filters_to_records
import json
```

### Step 3: Apply Filters

```python
# Database level (during query building)
if amount_filter:
    filter_params = json.loads(amount_filter)
    query = numeric_filter(query, YourModel.amount, filter_params)

# Application level (after data fetching)
if price_filter:
    filter_params = json.loads(price_filter)
    records = apply_numeric_filters_to_records(
        records, "price", filter_params
    )
```

## Performance Considerations

1. **Database-level filtering** (`numeric_filter`):
    - Runs in SQL query
    - Reduces memory usage
    - Faster for large datasets
    - **Use whenever possible**

2. **Application-level filtering** (`apply_numeric_filters_to_records`):
    - Runs in Python after data fetch
    - Required for calculated fields
    - More flexible for complex logic
    - May be slower for large datasets

3. **Optimization tips**:
    - Apply database filters first
    - Apply application filters before pagination
    - Cache calculated values when possible
    - Consider adding database indexes for frequently filtered columns

## Troubleshooting

### Filter Not Working

1. **Check JSON format**: Ensure filter string is valid JSON
2. **Verify operator**: Must be one of: eq, neq, gt, gte, lt, lte, between
3. **Check field path**: For nested fields, use dot notation correctly
4. **Validate data types**: Ensure numeric values are numbers, not strings

### "between" Not Working

- Ensure `value_max` is provided
- Both `value` and `value_max` must be numeric
- Order doesn't matter (automatically sorted)

### No Results Returned

- Check if field exists in records
- Verify field contains numeric values
- Consider None/null values are excluded

## Related Files

- [app/utils/utils.py](../app/utils/utils.py) - Core utility functions and operators
- [app/schemas/common.py](../app/schemas/common.py) - NumericFilterParams schema (reusable)
- [app/schemas/work_done.py](../app/schemas/work_done.py) - Work done specific filter schema
- [app/crud/work_done/work_done_records.py](../app/crud/work_done/work_done_records.py) - Implementation example

## Support

For questions or issues with numeric filtering, contact the backend team or create an issue in the project repository.

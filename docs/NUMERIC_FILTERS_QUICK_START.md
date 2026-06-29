# Numeric Filters - Quick Start Guide

## 🚀 What Is This?

A robust, reusable system for filtering numeric fields with operations like equals, greater than, less than, between, etc.

## 📦 What Was Built?

### 1. Reusable Utilities (`app/utils/utils.py`)

- `NumericFilterOperator` enum - standardized operators
- `numeric_filter()` - filter at database query level
- `apply_numeric_filters_to_records()` - filter at application level

### 2. Schema & Validation

- `NumericFilterParams` (`app/schemas/common.py`) - validates filter parameters (reusable for all APIs)
- Updated `WorkDoneRecordsFilters` (`app/schemas/work_done.py`) - added 6 numeric filter fields

### 3. Implementation (`app/crud/work_done/work_done_records.py`)

- Applied filters to work done records endpoint
- Filters: work_done, salary, total_cost, transport, material, misc

## 🎯 Quick Usage

### API Request

```bash
# Greater than or equal
GET /api/work-done/records?work_done_filter={"operator":"gte","value":100.0}

# Between two values
GET /api/work-done/records?salary_filter={"operator":"between","value":50000.0,"value_max":100000.0}

# Multiple filters
GET /api/work-done/records?work_done_filter={"operator":"gte","value":100}&total_cost_filter={"operator":"lte","value":5000}
```

### Available Operators

- `eq` - Equals
- `neq` - Not equals
- `gt` - Greater than
- `gte` - Greater than or equal
- `lt` - Less than
- `lte` - Less than or equal
- `between` - Between two values (requires value_max)

## 💻 Code Examples

### Database-Level Filtering (Direct Columns)

```python
from app.utils.utils import numeric_filter
import json

# Parse filter
filter_params = json.loads(filters.amount_filter)

# Apply to query
query = numeric_filter(query, YourModel.amount, filter_params)
```

### Application-Level Filtering (Calculated Fields)

```python
from app.utils.utils import apply_numeric_filters_to_records
import json

# Parse filter
filter_params = json.loads(filters.work_done_filter)

# Apply to records
records = apply_numeric_filters_to_records(records, "work_done", filter_params)
```

## 📚 Documentation

- **Complete Guide**: [docs/numeric_filters.md](numeric_filters.md)
- **Code Examples**: [app/utils/numeric_filter_examples.py](../app/utils/numeric_filter_examples.py)
- **Implementation Summary**: [docs/IMPLEMENTATION_SUMMARY.md](IMPLEMENTATION_SUMMARY.md)

## ✨ Key Features

✅ Works on any numeric column  
✅ 6 filter operations  
✅ Database & application level filtering  
✅ Robust error handling  
✅ Fully documented  
✅ Reusable across codebase  
✅ Backward compatible

## 🔧 Adding to New Endpoints

**3 Simple Steps:**

1. Add filter field to schema:

```python
amount_filter: Optional[str] = Field(None, description="Amount filter")
```

2. Import utility:

```python
from app.utils.utils import apply_numeric_filters_to_records
```

3. Apply filter:

```python
if amount_filter:
    params = json.loads(amount_filter)
    records = apply_numeric_filters_to_records(records, "amount", params)
```

## 📋 Testing

```bash
# Test equals
curl "localhost:8000/api/work-done/records?work_done_filter=%7B%22operator%22%3A%22eq%22%2C%22value%22%3A100%7D"

# Test greater than
curl "localhost:8000/api/work-done/records?total_cost_filter=%7B%22operator%22%3A%22gt%22%2C%22value%22%3A1000%7D"

# Test between
curl "localhost:8000/api/work-done/records?salary_filter=%7B%22operator%22%3A%22between%22%2C%22value%22%3A50000%2C%22value_max%22%3A100000%7D"
```

## 🐛 Troubleshooting

**Filter not working?**

- Check JSON format is valid
- Verify operator spelling
- Ensure field name is correct

**No results?**

- Field must contain numeric values
- None/null values are excluded
- Check if filter criteria matches your data

## 📁 Files Changed

### Modified

- `app/utils/utils.py` - Added utilities
- `app/schemas/work_done.py` - Updated with filter fields
- `app/crud/work_done/work_done_records.py` - Applied filters

### Created

- `app/schemas/common.py` - NumericFilterParams (reusable)
- `docs/numeric_filters.md` - Full documentation
- `docs/IMPLEMENTATION_SUMMARY.md` - Implementation summary
- `docs/NUMERIC_FILTERS_QUICK_START.md` - This file

## 🎉 Done!

The numeric filtering system is production-ready and can be used across your entire codebase!

For detailed documentation, see [docs/numeric_filters.md](numeric_filters.md)

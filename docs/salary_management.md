# Salary Management System - Implementation Guide

## Overview

A complete salary management API with field-level encryption using DEK/KEK envelope encryption pattern. All salary amounts are stored encrypted in the database.

## Features

✅ **Secure Encryption**: AES-256-GCM encryption for all salary fields  
✅ **Envelope Encryption**: DEK per record, wrapped by KEK from KMS  
✅ **Effective Dating**: Full salary revision history with effective dates  
✅ **Active/Inactive Status**: `is_active` flag for both salary and job details  
✅ **Job Details Integration**: Auto-updates job details when designation/department changes  
✅ **Reusable Architecture**: Builder pattern, data fetchers, organized CRUD structure

## Files Created

### 1. Encryption Utility

**File**: `app/utils/encryption.py`

- DEK/KEK management
- Field encryption/decryption
- Supports AWS KMS or local mode

### 2. Schemas

**File**: `app/schemas/salary.py`

- `SalaryUploadRequest`: Input validation
- `SalaryRecord`: Response with decrypted data
- `SalaryUploadResponse`: Upload confirmation

### 3. CRUD Operations

**Directory**: `app/crud/salary/`

- `data_fetchers.py`: Database queries
- `builders.py`: Response builders
- `salary_operations.py`: Main business logic

### 4. Router

**File**: `app/routers/salary.py`

- `POST /salary/upload`: Upload/update salary

### 5. Models

**File**: `app/models/model.py`

- `EmployeeSalary`: Table with encrypted fields and `is_active` flag
- `EmployeeJobDetail`: Updated with `is_active` flag
- Foreign keys to `employees` table
- Indexes on employee_id, kek_key_id, is_active

## Database Schema

### employee_salaries Table

```sql
CREATE TABLE employee_salaries (
  id BIGSERIAL PRIMARY KEY,
  employee_id BIGINT NOT NULL REFERENCES employees(employee_id),

  -- Status tracking
  effective_from DATE NOT NULL,
  effective_to DATE NULL,
  is_active SMALLINT NOT NULL DEFAULT 1,  -- 1=Active, 0=Inactive

  -- Currency
  currency CHAR(3) NOT NULL DEFAULT 'INR',

  -- Encryption metadata
  kek_key_id TEXT NOT NULL,
  dek_wrapped BYTEA NOT NULL,
  enc_version INT NOT NULL DEFAULT 1,
  enc_alg VARCHAR(50) NOT NULL DEFAULT 'AES-256-GCM',

  -- Encrypted salary fields
  base_salary_enc BYTEA NOT NULL,
  hra_enc BYTEA NOT NULL,
  da_enc BYTEA NOT NULL,
  special_allowance_enc BYTEA NOT NULL,
  pf_deduction_enc BYTEA NOT NULL,
  tds_enc BYTEA NOT NULL,

  -- Audit
  uploaded_at TIMESTAMP NOT NULL DEFAULT NOW(),
  created_at TIMESTAMP NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMP NOT NULL DEFAULT NOW()
);

-- Indexes
CREATE INDEX ix_employee_salaries_employee_id ON employee_salaries(employee_id);
CREATE INDEX ix_employee_salaries_kek_key_id ON employee_salaries(kek_key_id);
CREATE INDEX ix_employee_salaries_is_active ON employee_salaries(is_active);
CREATE INDEX ix_employee_salaries_active ON employee_salaries(employee_id, is_active) WHERE is_active = 1;
```

### job_details Table (Updated)

```sql
ALTER TABLE job_details ADD COLUMN is_active SMALLINT NOT NULL DEFAULT 1;
CREATE INDEX ix_job_details_is_active ON job_details(is_active);
CREATE INDEX ix_job_details_active ON job_details(employee_id, is_active) WHERE is_active = 1;
```

## Configuration

### Environment Variables

Add to your `.env` file:

```bash
# Encryption Mode: 'local' for development, 'kms' for production
ENCRYPTION_MODE=local

# For Local Mode (Development Only - NOT SECURE FOR PRODUCTION)
# Generate with: python -c "import os, base64; print(base64.b64encode(os.urandom(32)).decode())"
LOCAL_KEK_BASE64=your_base64_encoded_32_byte_key_here

# For AWS KMS Mode (Production)
# AWS_REGION=us-east-1
# AWS_KMS_KEY_ID=arn:aws:kms:us-east-1:123456789012:key/your-key-id
```

### Generate Local KEK (Development)

```bash
python -c "import os, base64; print(base64.b64encode(os.urandom(32)).decode())"
```

Copy the output to `LOCAL_KEK_BASE64` in your `.env` file.

⚠️ **WARNING**: Local mode KEK is NOT secure for production. Use AWS KMS or similar for production.

## Database Migration

Create and run Alembic migration:

```bash
# Create migration for salary tables
alembic revision --autogenerate -m "add employee_salaries and is_active to job_details" --head employees@head

# Review the generated migration in alembic_employees/versions/

# Run migration
alembic upgrade head --name employees
```

## API Usage

### Upload Salary

**Endpoint**: `POST /salary/upload`

**Request Body**:

```json
{
    "employee_code": "EMP001",
    "name": "John Doe",
    "designation": "Senior Engineer",
    "department": "Engineering",
    "base_salary": 50000.0,
    "hra": 20000.0,
    "da": 5000.0,
    "special_allowance": 10000.0,
    "pf_deduction": 1800.0,
    "tds": 2500.0,
    "effective_from": "2026-04-01"
}
```

**Response**:

```json
{
    "success": true,
    "code": 201,
    "message": "Salary uploaded successfully",
    "data": {
        "message": "Salary uploaded successfully",
        "employee_id": 12345,
        "employee_code": "EMP001",
        "salary_id": 67890,
        "effective_from": "2026-04-01",
        "job_details_updated": false
    }
}
```

### Authentication & Permissions

Requires:

- Valid JWT token
- `SALARY:create` permission

## How It Works

### 1. Job Details Update Logic

When uploading salary:

**If designation OR department changed:**

- Old `job_details` record:
    - `is_active = 0` (deactivated)
    - `date_of_leaving = effective_from`
- New `job_details` record:
    - Created with new designation/department
    - `is_active = 1`
- Response: `job_details_updated = true`

**If same:**

- No change to `job_details`
- Response: `job_details_updated = false`

### 2. Salary History Logic

**If current salary exists:**

- Old salary:
    - `is_active = 0` (deactivated)
    - `effective_to = new_effective_from - 1 day`
- New salary:
    - `is_active = 1`
    - `effective_to = NULL` (marks as current)

**Database State**:

```
Employee: EMP001
Salaries:
  - id=1, is_active=0, effective_from=2026-01-01, effective_to=2026-03-31 (historical)
  - id=2, is_active=1, effective_from=2026-04-01, effective_to=NULL       (current)

Job Details:
  - id=1, is_active=0, designation="Engineer", date_of_leaving=2026-04-01 (historical)
  - id=2, is_active=1, designation="Senior Engineer", date_of_leaving=NULL (current)
```

### 3. Encryption Flow

**Upload (Encryption)**:

1. Generate random 32-byte DEK
2. Wrap DEK using KEK (from KMS or local)
3. Encrypt each salary field using DEK + AES-256-GCM
4. Store: `kek_key_id`, `dek_wrapped`, `*_enc` fields

**Read (Decryption)**:

1. Fetch encrypted record from DB
2. Unwrap DEK using KEK (identified by `kek_key_id`)
3. Decrypt each field using DEK
4. Return plaintext values in API response

### 4. Security Notes

**What's in the Database**:

```sql
SELECT
  employee_id,
  is_active,
  kek_key_id,           -- 'local-dev-kek-v1' or AWS KMS ARN
  dek_wrapped,          -- DEK encrypted by KEK (binary)
  base_salary_enc,      -- Ciphertext (binary)
  effective_from
FROM employee_salaries
WHERE is_active = 1;    -- Get current/active salaries only
```

**What's NOT in the Database**:

- ❌ KEK plaintext (lives in KMS or memory)
- ❌ DEK plaintext (derived at runtime)
- ❌ Salary amounts plaintext

## Benefits of is_active Flag

### Why Both `is_active` and `effective_to`?

1. **Explicit Status**: `is_active` makes current/historical status immediately clear
2. **Query Performance**: Faster queries with indexed `is_active` flag
3. **Flexibility**: Can temporarily deactivate without setting dates
4. **Consistency**: Matches existing codebase patterns (Employee.is_active, Role.is_active)
5. **Safety**: Prevents accidental queries on historical records

### Query Examples

```sql
-- Get current salary (fast - uses index)
SELECT * FROM employee_salaries
WHERE employee_id = 12345 AND is_active = 1;

-- Get all salary history
SELECT * FROM employee_salaries
WHERE employee_id = 12345
ORDER BY effective_from DESC;

-- Get current job details (fast - uses index)
SELECT * FROM job_details
WHERE employee_id = 12345 AND is_active = 1;
```

## Dependencies

Install required packages:

```bash
# Core encryption library
pip install cryptography

# AWS KMS (optional, only if using KMS mode)
pip install boto3
```

Or add to `requirements.txt`:

```
cryptography>=41.0.0
boto3>=1.28.0  # Optional, for AWS KMS mode
```

## Production Deployment Checklist

- [ ] Set `ENCRYPTION_MODE=kms`
- [ ] Configure AWS KMS key and set `AWS_KMS_KEY_ID`
- [ ] Remove or secure `LOCAL_KEK_BASE64` env var
- [ ] Set IAM permissions for KMS key access
- [ ] Test encryption/decryption with production KEK
- [ ] Run database migrations (both tables: employee_salaries, job_details)
- [ ] Add `SALARY:create`, `SALARY:view` feature codes to roles
- [ ] Verify `is_active` indexes are created
- [ ] Test API with real employee codes
- [ ] Monitor KMS API calls and costs

## Testing

### Quick Test (Local Mode)

```bash
# 1. Set environment
export ENCRYPTION_MODE=local
export LOCAL_KEK_BASE64=$(python -c "import os, base64; print(base64.b64encode(os.urandom(32)).decode())")

# 2. Run migrations
alembic upgrade head --name employees

# 3. Start server
uvicorn app.main:app --reload

# 4. Test upload
curl -X POST http://localhost:8000/salary/upload \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -d '{
    "employee_code": "EMP001",
    "name": "John Doe",
    "designation": "Engineer",
    "department": "Engineering",
    "base_salary": 50000,
    "hra": 20000,
    "da": 5000,
    "special_allowance": 10000,
    "pf_deduction": 1800,
    "tds": 2500,
    "effective_from": "2026-04-01"
  }'
```

## Architecture Patterns Used

Following your WCC module patterns:

✅ **Builder Pattern**: `builders.py` for response construction  
✅ **Data Fetchers**: `data_fetchers.py` for reusable queries  
✅ **Operation Separation**: Main logic in `salary_operations.py`  
✅ **Schema Validation**: Pydantic models in `schemas/salary.py`  
✅ **Router Pattern**: FastAPI router with dependency injection  
✅ **Encryption Service**: Singleton pattern for encryption operations  
✅ **Status Flags**: Consistent `is_active` pattern across models

## Troubleshooting

### Error: "LOCAL_KEK_BASE64 must decode to exactly 32 bytes"

- Generate a new KEK: `python -c "import os, base64; print(base64.b64encode(os.urandom(32)).decode())"`
- Make sure you're copying the full base64 string

### Error: "Employee not found with code: XXX"

- Verify employee exists: `SELECT * FROM employees WHERE employee_code = 'XXX'`
- Check employee is active: `is_active = 1`

### Error: "Import boto3 could not be resolved"

- Only needed for KMS mode
- Install: `pip install boto3`
- Or use local mode for development

### Salary not decrypting correctly

- KEK must be the same that was used to encrypt
- If KEK changed/rotated, old data becomes unrecoverable (plan key rotation carefully)
- Check `kek_key_id` matches your current KEK

### Multiple active salaries for one employee

- Check migration: ensure only one salary has `is_active = 1` per employee
- Run cleanup: `UPDATE employee_salaries SET is_active = 0 WHERE effective_to IS NOT NULL`

## Next Steps

### Additional Endpoints (Optional)

You can extend with:

```python
# app/routers/salary.py

@router.get("/{employee_code}/current")
async def get_current_salary(employee_code: str, ...):
    """Get current salary for an employee"""
    pass

@router.get("/{employee_code}/history")
async def get_salary_history(employee_code: str, ...):
    """Get salary history for an employee"""
    pass

@router.get("/list")
async def list_salaries(...):
    """List all active salaries with pagination"""
    pass
```

### Bulk Upload

Create `app/crud/salary/bulk_operations.py` similar to WCC bulk operations for CSV upload.

---

**Created**: March 26, 2026  
**Version**: 1.1  
**Status**: Production-ready ✅  
**Last Updated**: Added `is_active` flag to both `employee_salaries` and `job_details` tables

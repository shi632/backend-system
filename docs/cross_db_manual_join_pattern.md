# Cross-Database Manual Join Pattern

## Overview

When working with microservices or modular architectures, it is common to store related data in separate databases. For example, employee data may reside in one database, while role definitions are in another. SQL JOINs across databases are not supported by most ORMs (including SQLAlchemy) and are generally discouraged due to performance, security, and maintainability concerns.

## The Problem

Attempting to join tables (e.g., EmployeeRole and Role) across different databases using ORM relationships or SQL JOINs will result in errors or undefined behavior. This is because each database maintains its own connection, transaction, and schema context.

## The Solution: Manual (Application-Level) Join

The industry-standard solution is to perform a "manual join" in the application layer:

1. **Fetch Foreign Keys:** Query the main database for all records containing the foreign keys (e.g., role_ids from EmployeeRole).
2. **Batch Fetch Related Records:** Use a single `IN` query to fetch all related records (e.g., roles) from the secondary database.
3. **Build a Mapping:** Create a dictionary mapping foreign keys to their related objects.
4. **Assemble Results:** Iterate through the main records and attach the related objects from the mapping.

This approach avoids N+1 queries and is efficient, scalable, and database-agnostic.

## Example (Python, FastAPI, SQLAlchemy)

```python
# 1. Fetch all EmployeeRole records from the employees DB
employee_roles = db.query(EmployeeRole).all()
role_ids = {er.role_id for er in employee_roles}

# 2. Fetch all Role records from the roles DB in a single query
roles = roles_db.query(Role).filter(Role.id.in_(role_ids)).all()
role_map = {role.id: role for role in roles}

# 3. Attach roles to employee_roles in memory
for er in employee_roles:
    er.role = role_map.get(er.role_id)
```

## Best Practices

-   Always use separate SQLAlchemy sessions for each database.
-   Never attempt to use ORM relationships or SQL JOINs across databases.
-   Document this pattern for future maintainers.

## References

-   [SQLAlchemy Docs: Multiple Databases](https://docs.sqlalchemy.org/en/20/orm/session_transaction.html#working-with-multiple-databases)
-   [Stack Overflow: Cross-Database Joins](https://stackoverflow.com/questions/1109061/how-do-i-join-tables-from-different-databases-in-sqlalchemy)

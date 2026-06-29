# API Performance Optimization Techniques

This document logs the techniques and strategies used to optimize API performance in the WFMS backend. It serves as a reference for current and future developers to understand and replicate these improvements.

---

## 1. Query Optimization

-   **Bulk Fetching & Manual Joins:**
    Avoided N+1 query problems by fetching related data in bulk and joining in Python when cross-database joins were needed.

    **Example:**

    ```python
    # Bulk fetch roles for all employees
    emp_roles = (
        roles_db.query(EmployeeRole.employee_id, Role.role_name)
        .join(Role, EmployeeRole.role_id == Role.id)
        .filter(EmployeeRole.employee_id.in_(employee_ids))
        .filter(EmployeeRole.is_active == 1)
        .filter(Role.is_active == 1)
        .all()
    )
    roles_map = {emp_id: role_name for emp_id, role_name in emp_roles}
    ```

-   **Selective Column Fetching:**
    Queried only the necessary columns instead of entire rows to reduce data transfer and parsing overhead.

---

## 2. Code Optimization

-   **Avoiding Redundant Computation:**
    Moved repeated calculations or lookups outside of loops and reused results.

    **Example:**

    ```python
    # Instead of querying inside a loop, build a map once and use it
    circle_ids = {job.circle_id for job in job_details if job.circle_id}
    circles = projects_db.query(Circle.id, Circle.code).filter(Circle.id.in_(circle_ids)).all()
    circle_map = {c.id: c.code for c in circles}
    # Use circle_map in a loop instead of querying each time
    ```

-   **Early Returns:**
    Used early returns to exit functions as soon as an error or empty result is detected, reducing unnecessary processing.

    **Example:**

    ```python
    if not employee_ids:
        response_data = {...}
        await cache_set(cache_key, {"data": response_data}, ttl=300)
        return SuccessResponse(...)
    ```

-   **Efficient Data Structures:**
    Used dictionaries and sets for fast lookups instead of lists when mapping or searching by keys.

    **Example:**

    ```python
    roles_map = {emp_id: role_name for emp_id, role_name in emp_roles}
    # Fast O(1) lookup for role by employee_id
    ```

-   **Batch Operations:**
    Performed batch inserts/updates where possible instead of one-by-one operations.

-   **Consistent Lowercasing:**
    Standardized email and code comparisons to lowercase to avoid case-sensitivity bugs and improve index usage.

    **Example:**

    ```python
    core.email = core.email.lower()
    ...
    func.lower(Employee.email) == core.email.lower()
    ```

---

## 3. Database Indexing & Connection Pooling

-   **Indexing:**
    Added indexes to frequently queried columns (e.g., `employee_id`, `email`, `employee_code`) to speed up lookups and joins.

-   **Connection Pooling:**
    Configured SQLAlchemy connection pooling to reuse database connections and reduce connection overhead.

---

## 4. Performance Profiling

-   **pyinstrument Integration:**
    Integrated [pyinstrument](https://github.com/joerick/pyinstrument) to profile API endpoints and identify slow operations.

    **Usage Example:**

    ```python
    from pyinstrument import Profiler
    from fastapi import Request

    @app.middleware("http")
    async def pyinstrument_middleware(request: Request, call_next):
    s    profiler = Profiler()
        profiler.start()
        response = await call_next(request)
        profiler.stop()
        print(profiler.output_text(unicode=True, color=True))
        return response
    ```

-   **Manual Timing Counters:**
    Added manual timing using `time.perf_counter()` to measure and log the duration of critical operations.

    **Example:**

    ```python
    import time
    start = time.perf_counter()
    # ...operation...
    end = time.perf_counter()
    print(f"Operation took {end - start:.4f} seconds")
    ```

---

## 5. Redis Caching

-   **Read-Heavy Endpoints:**
    Implemented Redis caching for endpoints with high read frequency and infrequent data changes.

    **Example:**

    ```python
    cache_key = f"employees:page={page or 1}:size={page_size or 'all'}:active={is_active if is_active is not None else 'all'}"
    cached_data = await cache_get(cache_key)
    if cached_data:
        return SuccessResponse(
            code=200,
            message="Employees fetched successfully",
            data=cached_data["data"],
            success=True,
        )
    # ...fetch from DB and cache the result...
    await cache_set(cache_key, {"data": response_data}, ttl=300)
    ```

-   **Cache Invalidation:**
    Used pattern-based invalidation (e.g., `employees:*`) after data mutations to ensure cache consistency.

---

## 6. Network Latency Mitigation

-   **Region Alignment:**
    Identified high latency due to server and database being in different regions (e.g., server in Mumbai, DB in US-East).
    Migrated the database to the same region as the server, resulting in a drastic reduction in query response times.

---

## Summary

By combining query optimization, code optimization, caching, profiling, and infrastructure alignment, we achieved significant improvements in API response times and scalability.
Future developers are encouraged to follow these patterns and revisit this document when optimizing or extending the API.

---

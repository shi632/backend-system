# RBAC Architecture and Authorization Implementation

## Overview

This document describes the Role-Based Access Control (RBAC) architecture and the authorization implementation in our backend system. The RBAC system ensures that users can only access resources and perform actions for which they have explicit permissions, based on their assigned roles.

---

## 1. Core Concepts

-   **Role**: A collection of roles. Each user is assigned one active role at a time.
-   **Feature**: A functional area or resource in the system (e.g., 'project', 'employee deck', 'circle').
-   **Access Level**: The type of action allowed on a feature (e.g., 'view', 'create', 'edit', 'delete').
-   **RolePermission**: A mapping between a role, a feature, and an access level, representing a specific permission.
-   **EmployeeRole**: Associates an employee (user) with a role.

---

## 2. Database Models

-   `Role`: Stores role definitions.
-   `Feature`: Stores features/resources.
-   `AccessLevel`: Stores access levels/actions.
-   `RolePermission`: Maps roles to features and access levels.
-   `EmployeeRole`: Maps employees to roles (only one active at a time).

---

## 3. Permission Assignment

-   When a role is created or updated, features and access levels are assigned to it via `RolePermission` records.
-   Employees are assigned roles via `EmployeeRole` records. Only one role per employee is active at a time.

---

## 4. Authorization Flow

1. **Authentication**: User logs in and receives a token. The backend fetches the user's active role.
2. **Route Protection**: Each API route declares required permissions using the `require_permission(feature, access_level)` dependency.
3. **Permission Check**: The `require_permission` dependency checks if the user's active role has the required `RolePermission` for the feature and access level.
4. **Access Decision**: If the permission exists and is active, the request proceeds. Otherwise, a 403 Forbidden error is returned.

---

## 5. Implementation Details

-   **Dependency Injection**: FastAPI's `Depends(require_permission(...))` is used on protected routes.
-   **Permission Logic**: Implemented in `app/utils/permissions.py`:
    -   `has_permission(db, user, feature, access_level)`: Checks if the user's role has the required permission.
    -   `require_permission(feature, access_level)`: FastAPI dependency that enforces the permission check.
-   **Example Usage**:
    ```python
    @router.post("/create", response_model=SuccessResponse)
    def create_project_route(
        payload: ProjectCreate,
        db: Session = Depends(get_projects_db),
        employees_db: Session = Depends(get_employees_db),
        current_user: dict = Depends(get_current_user),
        permission: None = Depends(require_permission("project", "create")),
    ):
        ...
    ```
-   **Role Management**: Roles and their permissions can be created, updated, and deleted via dedicated endpoints.

---

## 6. Extending RBAC

-   To add a new feature or access level, update the `Feature` and `AccessLevel` tables.
-   Assign the new permissions to roles as needed.
-   Use `require_permission` in new routes to enforce authorization.

---

## 7. Security Notes

-   Only authenticated users with an active role can access protected resources.
-   Admin-only actions (e.g., deleting roles) may include additional role checks in the route logic.

---

## 8. References

-   Implementation: `app/utils/permissions.py`, `app/models/model.py`, `app/routers/roles.py`, `app/crud/roles.py`
-   Example routes: `app/routers/projects.py`, `app/routers/employee.py`, `app/routers/circles.py`

---

For further details, see the code and comments in the referenced files.

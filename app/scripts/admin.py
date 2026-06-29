import os
import sys

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database.sqlalchemy_models import get_employees_db, get_roles_db
from app.models.model import (
    AccessLevel,
    Employee,
    EmployeeRole,
    Feature,
    Role,
    RolePermission,
)
from app.utils.email_service import send_email
from app.utils.email_templates import account_setup_template
from app.utils.response import ErrorResponse
from app.utils.utils import generate_random_digit_id, register_supabase_user

# Add the project root directory to sys.path for module imports
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))


import app.config  # noqa: F401

# load_dotenv(dotenv_path="/Users/simarpreetsingh/Desktop/WFMS_Backend/.env.development")
# print("loaded .env.development")

ADMIN_EMAIL = os.getenv("BOOTSTRAP_ADMIN_EMAIL", "admin@atvantiq.com")
ADMIN_FIRST_NAME = os.getenv("BOOTSTRAP_ADMIN_FIRST_NAME", "Admin")
ADMIN_LAST_NAME = os.getenv("BOOTSTRAP_ADMIN_LAST_NAME", "User")
ADMIN_SHORT_NAME = os.getenv("BOOTSTRAP_ADMIN_SHORT_NAME", "Admin3")
ADMIN_EMPLOYEE_CODE = os.getenv("BOOTSTRAP_ADMIN_EMPLOYEE_CODE", "ADMIN235")
ADMIN_PHONE = os.getenv("BOOTSTRAP_ADMIN_PHONE", "9876543210")


def main():
    print("Starting admin setup script...")
    employees_db: Session = next(get_employees_db())
    roles_db: Session = next(get_roles_db())

    # 1. Check if admin user exists
    admin = employees_db.query(Employee).filter(Employee.email == ADMIN_EMAIL).first()
    if not admin:
        print("Admin user not found, creating...")

        # Generate secure password
        # password = generate_secure_password()
        password = "Admin@123"  # For testing, use a fixed password. In production, generate a secure one.

        # Generate unique employee_id for employee_id column
        employee_id = generate_random_digit_id(employees_db)

        # 2. Register admin in Supabase authentication
        result = register_supabase_user(email=ADMIN_EMAIL, password=password)
        if isinstance(result, ErrorResponse):
            print("Failed to create admin in authentication table:", result.message)
            return
        auth_user_id = result.data["user_id"]
        print(f"Admin registered in Supabase auth: {auth_user_id}")

        # 3. Create admin in local Employee table
        admin = Employee(
            id=auth_user_id,  # UUID from Supabase
            employee_id=employee_id,
            employee_code=ADMIN_EMPLOYEE_CODE,
            first_name=ADMIN_FIRST_NAME,
            last_name=ADMIN_LAST_NAME,
            short_name=ADMIN_SHORT_NAME,
            email=ADMIN_EMAIL,
            phone=ADMIN_PHONE,
            is_active=1,
        )
        employees_db.add(admin)
        employees_db.commit()
        print(f"Admin user created: {ADMIN_EMAIL} / {password}")

        # Optionally send email
        subject, html_content = account_setup_template(
            ADMIN_FIRST_NAME, ADMIN_EMAIL, password
        )
        send_email(
            to_email=ADMIN_EMAIL,
            to_name=ADMIN_FIRST_NAME,
            subject=subject,
            html_content=html_content,
        )
    else:
        print(f"Admin user already exists: {ADMIN_EMAIL}")

    # 4. Check if admin role exists
    admin_role = (
        roles_db.query(Role).filter(func.lower(Role.role_name) == "admin").first()
    )
    if not admin_role:
        print("Admin role not found, creating...")
        role_id = generate_random_digit_id(employees_db)
        admin_role = Role(
            id=role_id,
            role_name=admin_role.role_name,
            description="Super admin role with all permissions",
            is_active=1,
            created_by=admin.employee_id,
        )
        roles_db.add(admin_role)
        roles_db.commit()
        print("Admin role created.")
    else:
        print("Admin role already exists.")

    # 5. Assign admin role to admin user if not already assigned
    emp_role = (
        roles_db.query(EmployeeRole)
        .filter(
            EmployeeRole.employee_id == admin.employee_id,
            EmployeeRole.role_id == admin_role.id,
            EmployeeRole.is_active == 1,
        )
        .first()
    )
    if not emp_role:
        new_emp_role = EmployeeRole(
            id=generate_random_digit_id(employees_db),
            employee_id=admin.employee_id,
            role_id=admin_role.id,
            is_active=1,
            assigned_by=admin.employee_id,
        )
        roles_db.add(new_emp_role)
        roles_db.commit()
        print("Admin role assigned to admin user.")
    else:
        print("Admin user already has admin role.")

    # 6. Assign all existing features and access levels to admin role
    features = roles_db.query(Feature).filter(Feature.is_active == 1).all()
    access_levels = roles_db.query(AccessLevel).filter(AccessLevel.is_active == 1).all()
    for feature in features:
        for access in access_levels:
            exists = (
                roles_db.query(RolePermission)
                .filter(
                    RolePermission.role_id == admin_role.id,
                    RolePermission.feature_id == feature.id,
                    RolePermission.access_id == access.id,
                )
                .first()
            )
            if not exists:
                rp = RolePermission(
                    id=generate_random_digit_id(employees_db),
                    role_id=admin_role.id,
                    feature_id=feature.id,
                    access_id=access.id,
                    is_active=1,
                    assigned_by=admin.employee_id,
                )
                roles_db.add(rp)
    roles_db.commit()
    print("All features and access levels assigned to admin.")

    print("Script complete.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("ERROR:", e)

import os

from supabase import Client, create_client

# Employees DB
SUPABASE_EMPLOYEES_URL = os.getenv("SUPABASE_EMPLOYEES_URL")
SUPABASE_EMPLOYEES_KEY = os.getenv("SUPABASE_EMPLOYEES_KEY")
# Roles DB
SUPABASE_ROLES_URL = os.getenv("SUPABASE_ROLES_URL")
SUPABASE_ROLES_KEY = os.getenv("SUPABASE_ROLES_KEY")
# Projects/Circles/Sites DB
SUPABASE_PROJECTS_URL = os.getenv("SUPABASE_PROJECTS_URL")
SUPABASE_PROJECTS_KEY = os.getenv("SUPABASE_PROJECTS_KEY")

supabase_employees: Client = create_client(
    SUPABASE_EMPLOYEES_URL, SUPABASE_EMPLOYEES_KEY
)
supabase_roles: Client = create_client(SUPABASE_ROLES_URL, SUPABASE_ROLES_KEY)
supabase_projects: Client = create_client(SUPABASE_PROJECTS_URL, SUPABASE_PROJECTS_KEY)

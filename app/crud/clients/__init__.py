"""
Clients CRUD package.

The main client-entity CRUD lives in `client.py`. Zoho sync lives under
the `zoho/` subpackage. This `__init__` re-exports the public functions so
existing callers can continue using `from app.crud.clients import ...`.
"""

from app.crud.clients.client import (
    create_client,
    delete_client,
    get_all_clients,
    get_client_by_id,
    update_client,
)

__all__ = [
    "create_client",
    "delete_client",
    "get_all_clients",
    "get_client_by_id",
    "update_client",
]

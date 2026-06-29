"""Global JSON serialization tweaks.

Importing this module installs custom encoders so that every API response
(anything that goes through ``fastapi.encoders.jsonable_encoder``, which is
the default JSON path) emits date/time values in a consistent, frontend-
friendly format:

* ``datetime`` -> ISO-8601 in UTC with trailing ``Z``::

      "2026-05-13T10:45:32.211370Z"

* ``date`` -> ISO ``YYYY-MM-DD``::

      "2026-05-13"

Naive datetimes (no ``tzinfo``) are assumed to be UTC -- this matches our DB
contract (all timestamp columns are stored as UTC; once the timestamptz
migration is applied the values are aware automatically).

This module must be imported exactly once during application startup, before
any request is served. It is idempotent.
"""
from datetime import date, datetime, timezone

from fastapi.encoders import ENCODERS_BY_TYPE


def _utc_iso_z(dt: datetime) -> str:
    if dt.tzinfo is None:
        # Treat naive datetimes as UTC -- this matches our storage convention.
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    # ``isoformat()`` emits "+00:00"; replace with the conventional "Z".
    return dt.isoformat().replace("+00:00", "Z")


def _date_iso(d: date) -> str:
    # ``date`` is a parent class of ``datetime``; the datetime encoder is
    # registered separately and takes precedence for ``datetime`` instances.
    return d.isoformat()


# IMPORTANT: register the more specific subclass (``datetime``) first so that
# FastAPI's encoder resolver matches it before the ``date`` fallback.
ENCODERS_BY_TYPE[datetime] = _utc_iso_z
ENCODERS_BY_TYPE[date] = _date_iso


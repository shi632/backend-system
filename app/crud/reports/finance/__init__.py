"""Finance reports.

Subpackages under this namespace implement the finance-domain report
endpoints exposed under ``/reports/finance/*``:

* :mod:`vendor_balance` — per-vendor total / billed / WIP / open rollup.
* :mod:`pnl_by_project` — revenue, direct cost, gross margin per project.

Each report is its own ``{queries,formulas,service}.py`` triple,
mirroring the dashboard layout (``app/crud/dashboard/<feature>/``).
Add new finance reports as sibling packages here and surface them via
``app/crud/reports/fetchers.py``.
"""

"""Vendor-domain reports.

Houses per-report packages (``work_done_vs_billed`` etc.) that
aggregate data across the reimbursement DB (``vendor_bills``) and the
employees DB (``vendors``). Cross-DB walks are always done in Python —
never via ORM joins — per the project's manual-join convention.
"""

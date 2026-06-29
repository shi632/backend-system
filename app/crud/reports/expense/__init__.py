"""Expense / reimbursement reports.

Per-report packages aggregate ``claims`` + ``claim_expense`` from the
reimbursement DB and decorate rows with employee / department / project
metadata fetched from the employees and projects DBs (cross-DB walks
done in Python — never ORM-joined).
"""

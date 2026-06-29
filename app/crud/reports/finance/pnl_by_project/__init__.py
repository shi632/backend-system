"""P&L by Project report.

Revenue minus direct costs per project, with gross margin and margin %.

Data sources (joined manually across DBs — see
``docs/cross_db_manual_join_pattern.md``):

* **projects DB** — :class:`Project` + :class:`Client` for the master
  list and customer / region filters.
* **attendance DB** — :class:`WorkSite` for project↔site mapping,
  :class:`InvoiceSubmission` for revenue, :class:`VendorWorkAssignment`
  / :class:`VendorTransportTrip` for cost allocation.
* **reimbursement DB** — :class:`VendorBill` +
  :class:`VendorBillAssignment` / :class:`VendorBillTrip` for direct
  cost (vendor bills attributable to a project).
"""

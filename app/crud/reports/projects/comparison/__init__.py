"""Project Comparison (Plan vs Actual) snapshot.

Aggregate rollup across every project that has an active budget. Returns:

* ``project_tracked``  -- count by latest-budget status (approved / submitted / draft).
* ``project_revenue``  -- Σ planned (budget revenue) vs Σ actual (approved work-done).
* ``project_cost``     -- Σ planned (budget total cost) vs Σ actual (vendor-bill allocations).
* ``project_margin``   -- weighted plan / actual margin %.
* ``sites``            -- Σ planned sites vs work_sites created / completed.

Cross-DB strategy follows ``docs/cross_db_manual_join_pattern.md`` -- each
helper in ``queries.py`` is scoped to a single physical DB and ``service.py``
stitches the maps in Python. Revenue and cost helpers are reused from the
P&L by Project report so both reports stay consistent.
"""

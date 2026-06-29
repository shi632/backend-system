"""Pure response builders for Budget & Resource Management.

Builders are pure functions: they take ORM rows + reference maps (produced
by data_fetchers.py) and return Pydantic instances ready for JSON
serialization. They MUST NOT touch the DB -- this guarantees zero N+1 from
the response layer and keeps the call graph predictable.

This package preserves the public API of the original `builders.py`
module; existing imports (``from app.crud.budget.builders import ...``)
continue to work unchanged.
"""

from .header import build_budget_header, build_budget_step1
from .misc import build_misc, build_misc_item
from .scope import (
    build_material,
    build_materials,
    build_scope_response,
    build_vendor,
    build_vendors,
)
from .site_targets import (
    build_budget_po,
    build_po_activity,
    build_pos,
    build_site_target,
    build_site_targets,
    build_site_targets_response,
)
from .summary import (
    build_cost_breakdown,
    build_full_budget,
    build_money_flow,
    build_per_site_average,
)
from .team import build_team

__all__ = [
    # Step 1
    "build_budget_step1",
    "build_budget_header",
    # Step 2
    "build_team",
    # Step 3
    "build_site_target",
    "build_site_targets",
    "build_po_activity",
    "build_budget_po",
    "build_pos",
    "build_site_targets_response",
    # Step 4
    "build_vendor",
    "build_vendors",
    "build_material",
    "build_materials",
    "build_scope_response",
    # Step 5
    "build_misc_item",
    "build_misc",
    # Step 6 / aggregate
    "build_cost_breakdown",
    "build_money_flow",
    "build_per_site_average",
    "build_full_budget",
]

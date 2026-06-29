"""Step 6 builders -- derived display widgets + full-budget aggregator."""

from decimal import Decimal

from app.models.model import ProjectBudget
from app.schemas.budget import (
    CostBreakdownItemOut,
    FullBudgetOut,
    MoneyFlowOut,
)

from ._helpers import _to_float
from .header import build_budget_header
from .misc import build_misc
from .scope import build_materials, build_vendors
from .site_targets import build_pos, build_site_targets
from .team import build_team


def build_cost_breakdown(budget: ProjectBudget) -> list[CostBreakdownItemOut]:
    total_cost = Decimal(budget.projected_total_cost or 0)

    def pct(part) -> float:
        part = Decimal(part or 0)
        if total_cost <= 0:
            return 0.0
        return float((part / total_cost * Decimal("100")).quantize(Decimal("0.01")))

    return [
        CostBreakdownItemOut(
            key="MANPOWER",
            label="Manpower",
            amount=_to_float(budget.projected_manpower_cost),
            percent=pct(budget.projected_manpower_cost),
        ),
        CostBreakdownItemOut(
            key="VENDOR",
            label="Vendor / Partner",
            amount=_to_float(budget.projected_vendor_cost),
            percent=pct(budget.projected_vendor_cost),
        ),
        CostBreakdownItemOut(
            key="MATERIAL",
            label="Material / Procurement",
            amount=_to_float(budget.projected_material_cost),
            percent=pct(budget.projected_material_cost),
        ),
        CostBreakdownItemOut(
            key="MISC",
            label="Miscellaneous",
            amount=_to_float(budget.projected_misc_cost),
            percent=pct(budget.projected_misc_cost),
        ),
    ]


def build_money_flow(budget: ProjectBudget) -> MoneyFlowOut:
    return MoneyFlowOut(
        revenue=_to_float(budget.projected_revenue),
        manpower=_to_float(budget.projected_manpower_cost),
        vendor=_to_float(budget.projected_vendor_cost),
        material=_to_float(budget.projected_material_cost),
        misc=_to_float(budget.projected_misc_cost),
        total_cost=_to_float(budget.projected_total_cost),
        margin=_to_float(budget.projected_margin),
        margin_percentage=_to_float(budget.margin_percentage),
    )


def build_per_site_average(budget: ProjectBudget) -> float:
    revenue = Decimal(budget.projected_revenue or 0)
    sites = Decimal(budget.total_project_sites or 0)
    if sites <= 0 or revenue <= 0:
        return 0.0
    return float((revenue / sites).quantize(Decimal("0.01")))


# ---------------------------------------------------------------------------
# Aggregate (Step 6)
# ---------------------------------------------------------------------------
def build_full_budget(budget: ProjectBudget, bundle: dict) -> FullBudgetOut:
    """Assemble the complete Step 6 summary response from a fetched bundle."""
    children = bundle["children"]
    refs = bundle["refs"]
    return FullBudgetOut(
        header=build_budget_header(budget, refs),
        team=build_team(budget, children["members"], refs),
        site_targets=build_site_targets(
            budget, children["site_targets"], refs
        ),
        pos=build_pos(
            budget,
            children["budget_pos"],
            children["activities_by_po"],
            refs,
        ),
        vendors=build_vendors(budget, children["vendors"], refs),
        materials=build_materials(budget, children["materials"], refs),
        misc=build_misc(budget, children["misc"]),
        cost_breakdown=build_cost_breakdown(budget),
        money_flow=build_money_flow(budget),
        per_site_average=build_per_site_average(budget),
    )

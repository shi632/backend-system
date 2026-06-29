"""Step 6 -- Derived display widgets + Full Budget aggregate.

`FullBudgetOut` composes the per-section response models defined in the
sibling submodules (header / team / site_targets / scope / misc).
"""

from typing import List

from pydantic import BaseModel

from .header import BudgetHeaderOut
from .misc import MiscOut
from .scope import MaterialsOut, VendorsOut
from .site_targets import POsLegacyOut, SiteTargetsLegacyOut
from .team import TeamOut


class CostBreakdownItemOut(BaseModel):
    key: str
    label: str
    amount: float = 0.0
    percent: float = 0.0


class MoneyFlowOut(BaseModel):
    revenue: float = 0.0
    manpower: float = 0.0
    vendor: float = 0.0
    material: float = 0.0
    misc: float = 0.0
    total_cost: float = 0.0
    margin: float = 0.0
    margin_percentage: float = 0.0


class FullBudgetOut(BaseModel):
    """Complete Step-6 summary response."""

    header: BudgetHeaderOut
    team: TeamOut
    site_targets: SiteTargetsLegacyOut
    pos: POsLegacyOut
    vendors: VendorsOut
    materials: MaterialsOut
    misc: MiscOut
    cost_breakdown: List[CostBreakdownItemOut] = []
    money_flow: MoneyFlowOut
    per_site_average: float = 0.0

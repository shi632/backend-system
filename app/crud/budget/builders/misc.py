"""Step 5 builders -- miscellaneous costs."""

from app.models.model import BudgetMiscCost, ProjectBudget
from app.schemas.budget import MiscItemOut, MiscOut

from ._helpers import _to_float


def build_misc_item(item: BudgetMiscCost) -> MiscItemOut:
    return MiscItemOut(
        id=item.id,
        description=item.description,
        remarks=item.remarks,
        amount=_to_float(item.amount),
    )


def build_misc(budget: ProjectBudget, items: list[BudgetMiscCost]) -> MiscOut:
    return MiscOut(
        budget_id=budget.id,
        projected_misc_cost=_to_float(budget.projected_misc_cost),
        items=[build_misc_item(i) for i in items],
    )

"""Pydantic schemas for Budget & Resource Management APIs.

This module is a package: the schemas are split by budget wizard step
across sibling submodules to keep each file focused (~100-300 lines).
This file re-exports the public API so existing imports continue to work
unchanged, e.g.::

    from app.schemas.budget import BudgetCreate, TeamOut, FullBudgetOut

Layout
------
    _common.py       shared validators + reusable response refs
    header.py        Step 1 -- header create/update, list filters, headers
    team.py          Step 2 -- team request/response, candidates, exclusions
    site_targets.py  Step 3 -- site targets + PO scope (request + response)
    scope.py         Step 4 -- vendor + material scope (request + response)
    misc.py          Step 5 -- miscellaneous costs
    summary.py       Step 6 -- derived widgets + full-budget aggregate
    emp_analytics.py Cross-budget employee analytics

Naming convention:
    *Create / *Update  -> request payloads
    *Item              -> nested item inside a bulk payload
    *Out               -> response shapes
"""

from .emp_analytics import (
    EmployeeAnalyticsFilters,
    EmployeeDailyActivityRef,
    EmployeeDailyAnalyticsFilters,
    EmployeeDailyAnalyticsOut,
    EmployeeDailyItemOut,
    EmployeeDailySiteRef,
    EmpAnalyticsAttendanceBlock,
    EmpAnalyticsCircleRef,
    EmpAnalyticsEmployeeRef,
    EmpAnalyticsItemOut,
    EmpAnalyticsListOut,
    EmpAnalyticsProjectRef,
    EmpAnalyticsRevenueBlock,
    EmpAnalyticsSitesBlock,
)
from .header import (
    BudgetCreate,
    BudgetHeaderOut,
    BudgetListFilters,
    BudgetListOut,
    BudgetStatusActionOut,
    BudgetStep1Out,
    BudgetUpdate,
)
from .approvals import (
    BudgetApprovalActionIn,
    BudgetApprovalActionOut,
    BudgetApprovalActorRef,
    BudgetApprovalEventOut,
    BudgetApprovalStageOut,
    BudgetApprovalTimelineOut,
)
from .misc import (
    BudgetMiscBulkUpsert,
    BudgetMiscItem,
    MiscItemOut,
    MiscOut,
)
from .scope import (
    MaterialOut,
    MaterialsOut,
    ScopeBulkUpsert,
    ScopeData,
    ScopeMaterialItem,
    ScopeMaterialOut,
    ScopeResponse,
    ScopeVendorItem,
    ScopeVendorOut,
    VendorOut,
    VendorsOut,
)
from .site_targets import (
    BudgetPOActivityItem,
    BudgetPOItem,
    BudgetPOLegacyOut,
    MonthlyAvailability,
    MonthlyTeamMember,
    POActivityLegacyOut,
    POPurchaseOrderRef,
    POsLegacyOut,
    SiteTargetItem,
    SiteTargetLegacyItemOut,
    SiteTargetOut,
    SiteTargetsBulkUpsert,
    SiteTargetsData,
    SiteTargetsLegacyOut,
    SiteTargetsPOActivityOut,
    SiteTargetsPOOut,
    SiteTargetsPurchaseOrderRef,
    SiteTargetsResponse,
)
from .summary import (
    CostBreakdownItemOut,
    FullBudgetOut,
    MoneyFlowOut,
)
from .team import (
    TeamAssignmentItem,
    TeamBulkUpsert,
    TeamCandidateOut,
    TeamCandidateRoleRef,
    TeamCandidateSalary,
    TeamCandidatesFilters,
    TeamCandidatesOut,
    TeamCustomizationClearOut,
    TeamCustomizationListOut,
    TeamCustomizationMonthOut,
    TeamCustomizationRoleItem,
    TeamCustomizationRoleOut,
    TeamCustomizationUpsert,
    TeamCustomizationUpsertOut,
    TeamMemberRowOut,
    TeamMembersByRole,
    TeamMembersByRoleOut,
    TeamOut,
    TeamRoleBlock,
    TeamRoleBlockOut,
)

# Re-export the internal helpers / reusable refs too, since `builders.py`
# imports `_IdNameRef`, `_ClientRef`, `_CircleRef`, `_BudgetStatusOut` from
# `app.schemas.budget`.
from ._common import (
    _BudgetStatusOut,
    _CircleRef,
    _ClientRef,
    _IdNameRef,
)
from .mobile import (
    EmpMobileFilters,
    MobileActiveDaysBlock,
    MobileHoursWorkedBlock,
    MobileRevenueBlock,
    MobileSitesBlock,
    MyProjectCircleRef,
    MyProjectClientRef,
    MyProjectItemOut,
    MyProjectRef,
    MyProjectsOut,
    MyTargetsEmployeeRef,
    MyTargetsOut,
)

__all__ = [
    # _common (reusable refs)
    "_BudgetStatusOut",
    "_CircleRef",
    "_ClientRef",
    "_IdNameRef",
    # header
    "BudgetCreate",
    "BudgetUpdate",
    "BudgetListFilters",
    "BudgetStep1Out",
    "BudgetHeaderOut",
    "BudgetListOut",
    "BudgetStatusActionOut",
    # approvals
    "BudgetApprovalActionIn",
    "BudgetApprovalActionOut",
    "BudgetApprovalActorRef",
    "BudgetApprovalEventOut",
    "BudgetApprovalStageOut",
    "BudgetApprovalTimelineOut",
    # team
    "TeamAssignmentItem",
    "TeamRoleBlock",
    "TeamMembersByRole",
    "TeamBulkUpsert",
    "TeamMemberRowOut",
    "TeamRoleBlockOut",
    "TeamMembersByRoleOut",
    "TeamOut",
    "TeamCandidateRoleRef",
    "TeamCandidateSalary",
    "TeamCandidateOut",
    "TeamCandidatesFilters",
    "TeamCandidatesOut",
    "TeamCustomizationRoleItem",
    "TeamCustomizationUpsert",
    "TeamCustomizationUpsertOut",
    "TeamCustomizationClearOut",
    "TeamCustomizationRoleOut",
    "TeamCustomizationMonthOut",
    "TeamCustomizationListOut",
    # site_targets
    "SiteTargetItem",
    "BudgetPOActivityItem",
    "BudgetPOItem",
    "SiteTargetsBulkUpsert",
    "SiteTargetOut",
    "SiteTargetsPOActivityOut",
    "SiteTargetsPurchaseOrderRef",
    "SiteTargetsPOOut",
    "MonthlyTeamMember",
    "MonthlyAvailability",
    "SiteTargetsData",
    "SiteTargetsResponse",
    "SiteTargetLegacyItemOut",
    "SiteTargetsLegacyOut",
    "POActivityLegacyOut",
    "POPurchaseOrderRef",
    "BudgetPOLegacyOut",
    "POsLegacyOut",
    # scope
    "ScopeVendorItem",
    "ScopeMaterialItem",
    "ScopeBulkUpsert",
    "ScopeVendorOut",
    "ScopeMaterialOut",
    "ScopeData",
    "ScopeResponse",
    "VendorOut",
    "VendorsOut",
    "MaterialOut",
    "MaterialsOut",
    # misc
    "BudgetMiscItem",
    "BudgetMiscBulkUpsert",
    "MiscItemOut",
    "MiscOut",
    # summary
    "CostBreakdownItemOut",
    "MoneyFlowOut",
    "FullBudgetOut",
    # emp_analytics
    "EmployeeAnalyticsFilters",
    "EmpAnalyticsEmployeeRef",
    "EmpAnalyticsProjectRef",
    "EmpAnalyticsCircleRef",
    "EmpAnalyticsRevenueBlock",
    "EmpAnalyticsSitesBlock",
    "EmpAnalyticsAttendanceBlock",
    "EmpAnalyticsItemOut",
    "EmpAnalyticsListOut",
    "EmployeeDailyAnalyticsFilters",
    "EmployeeDailySiteRef",
    "EmployeeDailyActivityRef",
    "EmployeeDailyItemOut",
    "EmployeeDailyAnalyticsOut",
    # mobile dashboard -- My Targets / Projects
    "EmpMobileFilters",
    "MobileRevenueBlock",
    "MobileSitesBlock",
    "MobileActiveDaysBlock",
    "MobileHoursWorkedBlock",
    "MyTargetsEmployeeRef",
    "MyTargetsOut",
    "MyProjectRef",
    "MyProjectClientRef",
    "MyProjectCircleRef",
    "MyProjectItemOut",
    "MyProjectsOut",
]

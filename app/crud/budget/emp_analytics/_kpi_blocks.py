"""Pure formula helpers for employee budget analytics.

Side-effect-free: no DB, no I/O. Easy to unit test.
"""

# Working-days-per-month used in the efficiency denominator. Kept as a
# constant so it's easy to tune (or swap to a calendar later).
_WORKING_DAYS_PER_MONTH = 22


def _calc_variation(target: float, achieved: float) -> float:
    """target minus achieved (positive = under-delivery)."""
    return round(float(target) - float(achieved), 2)


def _calc_achievement_percentage(target: float, achieved: float) -> str:
    """`achieved / target * 100`, formatted as a `"NN%"` string."""
    target_f = float(target or 0)
    if target_f <= 0:
        return "0%"
    pct = (float(achieved or 0) / target_f) * 100
    return f"{round(pct, 2)}%"


def _build_revenue_block(target: float, achieved: float) -> dict:
    return {
        "target": round(float(target or 0), 2),
        "achieved": round(float(achieved or 0), 2),
        "variation": _calc_variation(target, achieved),
        "achievement_percentage": _calc_achievement_percentage(target, achieved),
    }


def _build_sites_block(target: int, achieved: int) -> dict:
    return {
        "target": int(target or 0),
        "achieved": int(achieved or 0),
        "variation": int(_calc_variation(target, achieved)),
        "achievement_percentage": _calc_achievement_percentage(target, achieved),
    }


def _calc_efficiency(
    achieved_sites: int, target_sites: int, active_days: int
) -> str:
    """`(achieved/target) * (active_days/WORKING_DAYS) * 100`, formatted as %."""
    target_f = float(target_sites or 0)
    if target_f <= 0 or not active_days:
        return "0%"
    sites_ratio = float(achieved_sites or 0) / target_f
    attendance_ratio = float(active_days) / _WORKING_DAYS_PER_MONTH
    return f"{round(sites_ratio * attendance_ratio * 100, 2)}%"


# ---------------------------------------------------------------------------
# Mobile dashboard builders -- additive (GET /budget/emp/my-targets)
# ---------------------------------------------------------------------------
# Standard paid hours in a full working day. With `_WORKING_DAYS_PER_MONTH`
# this yields the 176h monthly hours target on the "My Targets" screen.
_STANDARD_HOURS_PER_DAY = 8.0


def _achievement_pct_value(target: float, achieved: float) -> float:
    """`achieved / target * 100` as a rounded float (0.0 when no target)."""
    target_f = float(target or 0)
    if target_f <= 0:
        return 0.0
    return round((float(achieved or 0) / target_f) * 100, 2)


def _build_active_days_block(active_days: int) -> dict:
    """Active-days block for the mobile screen (target = working days/month)."""
    target = _WORKING_DAYS_PER_MONTH
    achieved = int(active_days or 0)
    return {
        "target": target,
        "achieved": achieved,
        "achievement_percentage": _calc_achievement_percentage(target, achieved),
    }


def _build_hours_block(worked_seconds: float) -> dict:
    """Hours-worked block (target = working days/month * standard hours/day)."""
    target = round(_WORKING_DAYS_PER_MONTH * _STANDARD_HOURS_PER_DAY, 2)
    achieved = round(float(worked_seconds or 0) / 3600.0, 2)
    return {
        "target": target,
        "achieved": achieved,
        "achievement_percentage": _calc_achievement_percentage(target, achieved),
    }

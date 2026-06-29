"""Pure helpers for the EAC / ETC Forecast report."""

from __future__ import annotations

from app.schemas.reports.projects import EacFormula


def _safe_div(a: float, b: float) -> float:
    """Return ``a / b`` rounded to 4 dp, or ``0.0`` when ``b`` is zero."""
    if b == 0:
        return 0.0
    return round(a / b, 4)


def compute_eac_etc(
    bac: float,
    pv: float,
    ev: float,
    ac: float,
    formula: EacFormula,
) -> tuple[float, float, float]:
    """Return ``(eac, etc, cpi)`` for the requested PMBOK formula variant.

    * ``cpi``     — EAC = BAC / CPI;       ETC = EAC − AC.
    * ``average`` — EAC = AC + (BAC − EV); ETC = BAC − EV.
    * ``spi_cpi`` — EAC = AC + (BAC − EV) / (CPI × SPI); ETC = EAC − AC.

    Any divide-by-zero collapses to ``EAC = BAC`` / ``ETC = BAC − AC``
    so the dashboard renders a stable number.
    """
    cpi = _safe_div(ev, ac)
    spi = _safe_div(ev, pv)

    if formula == EacFormula.AVERAGE:
        eac = ac + (bac - ev)
        etc = bac - ev
    elif formula == EacFormula.SPI_CPI:
        denom = cpi * spi
        if denom <= 0:
            eac = bac
            etc = bac - ac
        else:
            eac = ac + (bac - ev) / denom
            etc = eac - ac
    else:  # EacFormula.CPI (default)
        if cpi <= 0:
            eac = bac
            etc = bac - ac
        else:
            eac = bac / cpi
            etc = eac - ac

    return round(eac, 2), round(etc, 2), cpi


def variance_at_completion(bac: float, eac: float) -> float:
    """VAC = BAC − EAC (positive = expected savings)."""
    return round(bac - eac, 2)

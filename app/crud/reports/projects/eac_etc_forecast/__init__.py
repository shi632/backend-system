"""EAC / ETC Forecast Report.

Wraps the per-project EVM snapshot (see ``..snapshot``) and applies
the requested EAC formula variant.
"""

from app.crud.reports.projects.eac_etc_forecast.service import (
    compute_eac_etc_forecast,
)

__all__ = ["compute_eac_etc_forecast"]

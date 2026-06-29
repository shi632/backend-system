"""
Inventory module constants — item categories, stock statuses, sync enums.

`ItemCategory.code` is what we store in `inventory_items.category_code`
(SmallInteger). Labels are display-only. Sync NEVER overwrites the code,
so once ops assigns a category it stays through every future Zoho refresh.

`StockStatus` is derived per (item, project, site) at query time — never
stored. It's computed in helpers.compute_stock_status() from the real-time
SUM of inventory_item_movements minus the assignment's min_stock_threshold.
"""

from typing import Optional


class ItemCategory:
    """Fixed enum of inventory item categories (5 fixed values)."""

    ELECTRICAL = 1
    CIVIL = 2
    MECHANICAL = 3
    SAFETY = 4
    GENERAL = 5

    LABELS = {
        ELECTRICAL: "Electrical",
        CIVIL: "Civil",
        MECHANICAL: "Mechanical",
        SAFETY: "Safety",
        GENERAL: "General",
    }

    NAMES = {
        "ELECTRICAL": ELECTRICAL,
        "CIVIL": CIVIL,
        "MECHANICAL": MECHANICAL,
        "SAFETY": SAFETY,
        "GENERAL": GENERAL,
    }

    @classmethod
    def label(cls, code) -> Optional[str]:
        if code is None:
            return None
        try:
            return cls.LABELS[int(code)]
        except (KeyError, TypeError, ValueError):
            return "Unknown"

    @classmethod
    def is_valid(cls, code) -> bool:
        if code is None:
            return False
        try:
            return int(code) in cls.LABELS
        except (TypeError, ValueError):
            return False

    @classmethod
    def block(cls, code) -> Optional[dict]:
        """Standardized response block: { code, label }. None if not set."""
        if code is None:
            return None
        try:
            code_int = int(code)
        except (TypeError, ValueError):
            return None
        if code_int not in cls.LABELS:
            return {"code": code_int, "label": "Unknown"}
        return {"code": code_int, "label": cls.LABELS[code_int]}

    @classmethod
    def resolve_csv(cls, csv_value) -> list:
        """
        Parse CSV of int codes OR label/name strings into valid int codes.
        Accepts e.g. '1,2', 'Electrical,Civil', 'mechanical'.
        Unknown tokens are dropped silently.
        """
        if not csv_value:
            return []
        out = []
        label_to_code_lower = {v.lower(): k for k, v in cls.LABELS.items()}
        name_to_code_lower = {k.lower(): v for k, v in cls.NAMES.items()}
        for part in str(csv_value).split(","):
            token = part.strip()
            if not token:
                continue
            try:
                code = int(token)
                if code in cls.LABELS:
                    out.append(code)
                    continue
            except ValueError:
                pass
            code = label_to_code_lower.get(token.lower())
            if code:
                out.append(code)
                continue
            code = name_to_code_lower.get(token.lower())
            if code:
                out.append(code)
        return out


class StockStatus:
    """
    Derived per (item, project, site). Three states only:
      - IN_STOCK     → current_stock > min_threshold (or no threshold set)
      - LOW_STOCK    → 0 < current_stock ≤ min_threshold
      - OUT_OF_STOCK → current_stock == 0
    Status for freshly synced items (no movements yet, no threshold) is
    treated as IN_STOCK with a 0 balance. Once a threshold is set and
    consumption begins, transitions are computed in real time.
    """

    IN_STOCK = 1
    LOW_STOCK = 2
    OUT_OF_STOCK = 3

    LABELS = {
        IN_STOCK: "In Stock",
        LOW_STOCK: "Low Stock",
        OUT_OF_STOCK: "Out of Stock",
    }

    @classmethod
    def block(cls, code) -> Optional[dict]:
        if code is None:
            return None
        try:
            code_int = int(code)
        except (TypeError, ValueError):
            return None
        if code_int not in cls.LABELS:
            return {"code": code_int, "label": "Unknown"}
        return {"code": code_int, "label": cls.LABELS[code_int]}

    @classmethod
    def resolve_csv(cls, csv_value) -> list:
        if not csv_value:
            return []
        out = []
        label_to_code_lower = {v.lower(): k for k, v in cls.LABELS.items()}
        for part in str(csv_value).split(","):
            token = part.strip()
            if not token:
                continue
            try:
                code = int(token)
                if code in cls.LABELS:
                    out.append(code)
                    continue
            except ValueError:
                pass
            code = label_to_code_lower.get(token.lower())
            if code:
                out.append(code)
        return out


class ItemMovementType:
    """inventory_item_movements.movement_type values."""

    IN = 1
    OUT = 2
    LABELS = {IN: "In", OUT: "Out"}


class InventorySyncType:
    """inventory_zoho_sync_logs.sync_type values."""

    FULL = 1
    INCREMENTAL = 2
    SINGLE = 3
    WEBHOOK = 4


class InventorySyncStatus:
    """inventory_zoho_sync_logs.status values."""

    RUNNING = 1
    SUCCESS = 2
    FAILED = 3
    PARTIAL = 4

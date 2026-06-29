"""
Vendor trip read endpoints — list + detail.

list_vendor_trips → GET /vendor/trips
get_trip_by_id    → GET /vendor/trips/{id}

Mileage page consumes the list:
- Uses same VendorTripStatus codes as overview (0=DRAFT through 7=BILLED).
- 5 stats cards: total_trips, total_kms, billable_amount, unbilled_trips, active_vehicles.
- Tabs map to status codes (CSV in `status` filter).
"""

from datetime import date as _date, datetime, timedelta
from typing import Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.crud.vendors.constants import VendorType
from app.crud.vendors.trips.constants import VehicleType, VendorTripStatus
from app.crud.vendors.trips.helpers import is_role_allowed_for_trips
from app.models.model import (
    Vendor,
    VendorTransportTrip,
    VendorTransportTripLeg,
)
from app.utils.response import ErrorResponse, SuccessResponse


def _parse_csv_ints(raw: Optional[str]) -> list:
    if not raw:
        return []
    out = []
    for part in str(raw).split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError:
            continue
    return out


def _parse_csv_strs(raw: Optional[str]) -> list:
    if not raw:
        return []
    return [p.strip() for p in str(raw).split(",") if p.strip()]


def _parse_date(raw: Optional[str]):
    if not raw:
        return None
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _resolve_period(
    period: Optional[str], from_date: Optional[str], to_date: Optional[str]
) -> tuple:
    start = _parse_date(from_date)
    end = _parse_date(to_date)
    if start or end:
        return start, end
    if not period:
        return None, None
    today = _date.today()
    p = period.strip().lower()
    if p == "this_month":
        s = today.replace(day=1)
        return s, today
    if p == "last_month":
        first_this = today.replace(day=1)
        e = first_this - timedelta(days=1)
        s = e.replace(day=1)
        return s, e
    if p == "last_30_days":
        return today - timedelta(days=30), today
    return None, None


# ─────────────────────────────────────────────────────────────────────
# List — GET /vendor/trips
# ─────────────────────────────────────────────────────────────────────


def list_vendor_trips(
    *,
    filters: dict,
    employees_db: Session,
    attendance_db: Session,
    current_user: dict,
):
    if not is_role_allowed_for_trips(current_user):
        return ErrorResponse(
            code=403, message="You don't have permission to view vendor trips."
        )

    page = max(1, int(filters.get("page") or 1))
    page_size = max(1, int(filters.get("page_size") or 10))
    is_export = bool(filters.get("is_export"))

    # ── Base query: active trips ──
    q = attendance_db.query(VendorTransportTrip).filter(
        VendorTransportTrip.is_active == 1
    )

    # Status filter (CSV of codes)
    status_codes = _parse_csv_ints(filters.get("status"))
    if status_codes:
        q = q.filter(VendorTransportTrip.status.in_(status_codes))

    # Vendor filter
    vendor_ids = _parse_csv_ints(filters.get("vendor_id"))
    if vendor_ids:
        q = q.filter(VendorTransportTrip.vendor_id.in_(vendor_ids))

    # Date filters
    start_date, end_date = _resolve_period(
        filters.get("period"), filters.get("from_date"), filters.get("to_date")
    )
    if start_date:
        q = q.filter(VendorTransportTrip.trip_date >= start_date)
    if end_date:
        q = q.filter(VendorTransportTrip.trip_date <= end_date)

    # Vehicle / driver filters
    veh = (filters.get("vehicle_no") or "").strip()
    if veh:
        q = q.filter(VendorTransportTrip.vehicle_no.ilike(f"%{veh}%"))
    vtype = (filters.get("vehicle_type") or "").strip()
    if vtype:
        tokens = []
        for raw in vtype.split(","):
            try:
                norm = VehicleType.normalize(raw)
            except ValueError:
                norm = None
            if norm and norm not in tokens:
                tokens.append(norm)
        if tokens:
            q = q.filter(VendorTransportTrip.vehicle_type.in_(tokens))
        else:
            # User supplied something but none matched the enum → force empty result
            q = q.filter(VendorTransportTrip.id == -1)
    drv = (filters.get("driver_name") or "").strip()
    if drv:
        q = q.filter(VendorTransportTrip.driver_name.ilike(f"%{drv}%"))

    # Vendor-type filter — accepts CSV of int codes or label strings
    type_codes = VendorType.resolve_csv(filters.get("vendor_type"))
    vendor_filter_ids: Optional[set] = None
    if type_codes:
        v_rows = (
            employees_db.query(Vendor.id)
            .filter(Vendor.vendor_type_id.in_(type_codes))
            .all()
        )
        vendor_filter_ids = {r.id for r in v_rows}
        if vendor_filter_ids:
            q = q.filter(VendorTransportTrip.vendor_id.in_(vendor_filter_ids))
        else:
            q = q.filter(VendorTransportTrip.id == -1)

    # Search — across vehicle, driver, cargo, remarks + vendor name (cross-DB lookup)
    search = (filters.get("search") or "").strip()
    if search:
        like = f"%{search}%"
        v_rows = (
            employees_db.query(Vendor.id)
            .filter(
                or_(
                    Vendor.display_name.ilike(like),
                    Vendor.company_name.ilike(like),
                )
            )
            .all()
        )
        matching_vendor_ids = [r.id for r in v_rows]
        local_filters = [
            VendorTransportTrip.vehicle_no.ilike(like),
            VendorTransportTrip.vehicle_type.ilike(like),
            VendorTransportTrip.driver_name.ilike(like),
            VendorTransportTrip.cargo_details.ilike(like),
            VendorTransportTrip.remarks.ilike(like),
        ]
        if matching_vendor_ids:
            local_filters.append(
                VendorTransportTrip.vendor_id.in_(matching_vendor_ids)
            )
        q = q.filter(or_(*local_filters))

    # Materialize filtered set
    all_filtered = q.order_by(
        VendorTransportTrip.trip_date.desc(), VendorTransportTrip.id.desc()
    ).all()
    total = len(all_filtered)

    # Hydrate vendor info
    needed_vendor_ids = {t.vendor_id for t in all_filtered}
    vendors_q = (
        employees_db.query(Vendor)
        .filter(Vendor.id.in_(needed_vendor_ids))
        .all()
        if needed_vendor_ids
        else []
    )
    vendor_info = {
        v.id: (v, VendorType.label(v.vendor_type_id)) for v in vendors_q
    }

    # Slice for pagination
    if is_export:
        rows_source = all_filtered
    else:
        start = (page - 1) * page_size
        rows_source = all_filtered[start : start + page_size]

    # Hydrate legs for visible rows
    visible_trip_ids = [t.id for t in rows_source]
    leg_rows = (
        attendance_db.query(VendorTransportTripLeg)
        .filter(VendorTransportTripLeg.vendor_transport_trip_id.in_(visible_trip_ids))
        .order_by(VendorTransportTripLeg.leg_order.asc())
        .all()
        if visible_trip_ids
        else []
    )
    legs_by_trip: dict = {}
    for leg in leg_rows:
        legs_by_trip.setdefault(leg.vendor_transport_trip_id, []).append(leg)

    rows = []
    for t in rows_source:
        vinfo = vendor_info.get(t.vendor_id)
        if vinfo:
            vendor_obj, vt_name = vinfo
            vendor_name = vendor_obj.display_name
        else:
            vendor_name = f"vendor-{t.vendor_id}"
            vt_name = None

        legs = legs_by_trip.get(t.id, [])
        route = _build_route_summary(legs)

        if is_export:
            rows.append(
                {
                    "trip_id": t.id,
                    "trip_date": t.trip_date,
                    "vendor": vendor_name,
                    "vendor_type": vt_name,
                    "vehicle_no": t.vehicle_no,
                    "vehicle_type": VehicleType.label(t.vehicle_type),
                    "driver_name": t.driver_name,
                    "route": route,
                    "total_km": t.total_km,
                    "rate_per_km": t.rate_per_km,
                    "trip_amount": t.trip_amount,
                    "status": VendorTripStatus.name(t.status),
                    "cargo_details": t.cargo_details,
                    "weight_kg": t.weight_kg,
                }
            )
        else:
            rows.append(
                {
                    "id": t.id,
                    "trip_date": t.trip_date,
                    "vendor": {
                        "id": t.vendor_id,
                        "name": vendor_name,
                        "type": vt_name,
                    },
                    "vehicle_no": t.vehicle_no,
                    "vehicle_type": {
                        "code": t.vehicle_type,
                        "label": VehicleType.label(t.vehicle_type),
                    } if t.vehicle_type else None,
                    "driver_name": t.driver_name,
                    "route": route,
                    "total_km": t.total_km,
                    "rate_per_km": t.rate_per_km,
                    "trip_amount": t.trip_amount,
                    "status": {
                        "code": t.status,
                        "label": VendorTripStatus.name(t.status),
                    },
                    "has_attachments": bool(
                        t.start_odometer_filepath or t.end_odometer_filepath
                    ),
                }
            )

    if is_export and filters.get("columns"):
        wanted = _parse_csv_strs(filters.get("columns"))
        if wanted:
            rows = [{k: r.get(k) for k in wanted} for r in rows]

    # ── Status counts + 5 stat cards (GLOBAL — all active trips, ignoring filters) ──
    global_rows = (
        attendance_db.query(VendorTransportTrip)
        .filter(VendorTransportTrip.is_active == 1)
        .all()
    )

    status_counts = {
        VendorTripStatus.name(code).lower(): sum(1 for r in global_rows if r.status == code)
        for code in VendorTripStatus.LABELS
    }
    status_counts["all"] = len(global_rows)

    today = _date.today()
    first_of_month = today.replace(day=1)

    trips_this_month = [r for r in global_rows if r.trip_date and r.trip_date >= first_of_month]
    total_trips = len(trips_this_month)
    total_kms = sum(float(r.total_km or 0) for r in trips_this_month)

    BILLED = VendorTripStatus.BILLED
    L2_ACCEPTED = VendorTripStatus.L2_ACCEPTED

    billable_rows = [
        r for r in global_rows if r.status >= L2_ACCEPTED and r.status != BILLED
    ]
    billable_amount = sum(float(r.trip_amount or 0) for r in billable_rows)
    unbilled_count = len(billable_rows)

    active_vehicles = len(
        {
            r.vehicle_no
            for r in trips_this_month
            if r.vehicle_no
        }
    )

    stats = {
        "total_trips": {"count": total_trips, "subtitle": "This month"},
        "total_kms": {"count": round(total_kms, 2), "subtitle": "All vendors"},
        "billable_amount": {
            "amount": round(billable_amount, 2),
            "subtitle": "Unbilled trips",
        },
        "unbilled_trips": {"count": unbilled_count, "subtitle": "Ready to invoice"},
        "active_vehicles": {
            "count": active_vehicles,
            "subtitle": "Distinct this month",
        },
    }

    if is_export:
        return SuccessResponse(
            code=200,
            message="Trips exported successfully.",
            data={
                "records": rows,
                "total_records": len(rows),
                "status_counts": status_counts,
                "stats": stats,
            },
        )

    total_pages = max(1, (total + page_size - 1) // page_size) if total else 0
    return SuccessResponse(
        code=200,
        message="Trips fetched successfully.",
        data={
            "page": page,
            "page_size": page_size,
            "total_count": total,
            "total_records": len(rows),
            "total_pages": total_pages,
            "status_counts": status_counts,
            "stats": stats,
            "records": rows,
        },
    )


# ─────────────────────────────────────────────────────────────────────
# Detail — GET /vendor/trips/{id}
# ─────────────────────────────────────────────────────────────────────


def get_trip_by_id(
    *,
    trip_id: int,
    employees_db: Session,
    attendance_db: Session,
    projects_db: Session,
    current_user: dict,
):
    if not is_role_allowed_for_trips(current_user):
        return ErrorResponse(
            code=403, message="You don't have permission to view vendor trips."
        )

    trip = (
        attendance_db.query(VendorTransportTrip)
        .filter(VendorTransportTrip.id == trip_id, VendorTransportTrip.is_active == 1)
        .first()
    )
    if not trip:
        return ErrorResponse(code=404, message=f"Trip {trip_id} not found.")

    # Vendor + type
    vendor_obj = (
        employees_db.query(Vendor).filter(Vendor.id == trip.vendor_id).first()
    )
    vendor_name = vendor_obj.display_name if vendor_obj else f"vendor-{trip.vendor_id}"
    vendor_type_name = (
        VendorType.label(vendor_obj.vendor_type_id) if vendor_obj else None
    )

    # Legs
    legs = (
        attendance_db.query(VendorTransportTripLeg)
        .filter(VendorTransportTripLeg.vendor_transport_trip_id == trip.id)
        .order_by(VendorTransportTripLeg.leg_order.asc())
        .all()
    )

    # Resolve int site_ids → site code + name (cross-DB lookup)
    needed_site_pks = {leg.from_site_id for leg in legs if leg.from_site_id} | {
        leg.to_site_id for leg in legs if leg.to_site_id
    }
    site_map: dict = {}
    if needed_site_pks:
        from app.models.model import Site

        for s in (
            projects_db.query(Site.id, Site.site_id, Site.name)
            .filter(Site.id.in_(needed_site_pks))
            .all()
        ):
            site_map[s.id] = {"site_id": s.site_id, "name": s.name}

    def _site_block(int_id):
        if not int_id:
            return None
        info = site_map.get(int_id)
        if not info:
            return {"id": int_id, "site_id": None, "name": None}
        return {"id": int_id, "site_id": info["site_id"], "name": info["name"]}

    legs_payload = [
        {
            "id": leg.id,
            "leg_order": leg.leg_order,
            "from_location": leg.from_location,
            "from_site": _site_block(leg.from_site_id),
            "from_odometer": leg.from_odometer,
            "to_location": leg.to_location,
            "to_site": _site_block(leg.to_site_id),
            "to_odometer": leg.to_odometer,
            "leg_km": leg.leg_km,
        }
        for leg in legs
    ]

    return SuccessResponse(
        code=200,
        message="Trip detail fetched successfully.",
        data={
            "id": trip.id,
            "trip_date": trip.trip_date,
            "vendor": {
                "id": trip.vendor_id,
                "name": vendor_name,
                "type": vendor_type_name,
            },
            "vehicle_no": trip.vehicle_no,
            "vehicle_type": {
                "code": trip.vehicle_type,
                "label": VehicleType.label(trip.vehicle_type),
            } if trip.vehicle_type else None,
            "driver_name": trip.driver_name,
            "legs": legs_payload,
            "route": _build_route_summary(legs),
            "cargo_details": trip.cargo_details,
            "weight_kg": trip.weight_kg,
            "total_km": trip.total_km,
            "rate_per_km": trip.rate_per_km,
            "trip_amount": trip.trip_amount,
            "remarks": trip.remarks,
            "status": {
                "code": trip.status,
                "label": VendorTripStatus.name(trip.status),
            },
            "attachments": {
                "start_odometer": trip.start_odometer_filepath,
                "end_odometer": trip.end_odometer_filepath,
            },
            "submitted_at": trip.submitted_at,
            "accepted_at": trip.accepted_at,
            "started_at": trip.started_at,
            "completed_at": trip.completed_at,
            "created_at": trip.created_at,
            "updated_at": trip.updated_at,
        },
    )


def _build_route_summary(legs) -> str:
    """Format legs into 'A → B → C' route summary."""
    if not legs:
        return ""
    parts = [legs[0].from_location]
    for leg in legs:
        parts.append(leg.to_location)
    return " → ".join(p for p in parts if p)

"""Seed the Geo-Tracking DB: realistic home → site → home trail per worker
covering EVERY attendance day so the /geo-tracking/locations drill-down (used
when the user clicks an attendance row) returns a coherent ping trail."""

import datetime as dt

from sqlalchemy import select

from app.models import model as D

from ._common import att, geo, make, nid
from .attendance import ATT_IDLE, ATT_OUT, ATT_P
from .employees import ROSTER


def seed_geo_tracking(name_to_empid):
    """Per-attendance-day location trail. Reads the already-seeded Attendance
    rows so each ping aligns with the worker's actual status that day:

      * Present  → 7 pings: home (07:30) + 5 site pings (09:30–17:30) + home (19:00)
      * Outstation → 4 pings shifted ~1.3° from home (interstate trip)
      * Idle     → 2 pings near home (forgot to check out)
      * Other (L/H/WO/A) → no pings (worker not on duty)
    """
    print("Geo-Tracking DB: employee_locations per attendance day ...")
    workers = [
        (eid, idx)
        for idx, (_, (eid, role)) in enumerate(
            e for e in name_to_empid.items() if e[1][1] != "admin"
        )
    ]
    idx_by_eid = {eid: idx for eid, idx in workers}

    att_rows = att.execute(
        select(
            D.Attendance.employee_id,
            D.Attendance.status,
            D.Attendance.checkin_time,
            D.Attendance.created_at,
        )
    ).all()

    n = 0
    for row in att_rows:
        idx = idx_by_eid.get(row.employee_id)
        if idx is None:
            continue
        w = ROSTER[idx]
        home_lat, home_lon = w["home"]
        site_lat, site_lon = w["site"]
        anchor = row.checkin_time or row.created_at
        if anchor is None:
            continue
        day = anchor.date()
        eid = row.employee_id

        if row.status == ATT_P:
            # Morning at home
            make(geo, D.EmployeeLocation, id=nid(), employee_id=eid,
                 latitude=round(home_lat, 6), longitude=round(home_lon, 6),
                 created_at=dt.datetime.combine(day, dt.time(7, 30)))
            n += 1
            # 5 site pings across the workday with small drift
            for k in range(5):
                ts = dt.datetime.combine(day, dt.time(9, 30)) + dt.timedelta(hours=k * 2)
                drift = 0.0012 * k * (1 if idx % 2 == 0 else -1)
                make(geo, D.EmployeeLocation, id=nid(), employee_id=eid,
                     latitude=round(site_lat + drift, 6),
                     longitude=round(site_lon - drift, 6),
                     created_at=ts)
                n += 1
            # Evening back home
            make(geo, D.EmployeeLocation, id=nid(), employee_id=eid,
                 latitude=round(home_lat, 6), longitude=round(home_lon, 6),
                 created_at=dt.datetime.combine(day, dt.time(19, 0)))
            n += 1

        elif row.status == ATT_OUT:
            # Outstation: shifted ~1.3° from home; 4 pings across the day.
            for k in range(4):
                ts = dt.datetime.combine(day, dt.time(8, 30)) + dt.timedelta(hours=k * 3)
                make(geo, D.EmployeeLocation, id=nid(), employee_id=eid,
                     latitude=round(home_lat + 1.2 + 0.0009 * k, 6),
                     longitude=round(home_lon - 1.5 - 0.0009 * k, 6),
                     created_at=ts)
                n += 1

        elif row.status == ATT_IDLE:
            # Idle: 2 pings near home (no checkout).
            for k in range(2):
                ts = dt.datetime.combine(day, dt.time(9, 5)) + dt.timedelta(hours=k * 3)
                make(geo, D.EmployeeLocation, id=nid(), employee_id=eid,
                     latitude=round(home_lat + 0.001 * k, 6),
                     longitude=round(home_lon - 0.001 * k, 6),
                     created_at=ts)
                n += 1

    geo.commit()
    print(f"  locations={n} (per-day trail covering every attendance day)")

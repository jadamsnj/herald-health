"""Source-level technical freshness. Reading dates and link verification are independent."""
from collections import defaultdict
from datetime import timedelta
from hashlib import sha256
import os
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from models import Patient, SourceReading, WearableEnrollment


def freshness(day, future_day, today):
    if future_day:
        return "future_date"
    if day is None:
        return "awaiting_reading"
    return "current" if day >= today - timedelta(days=1) else "delayed"


def source_row(patient_id, patient, provider, key, reading, future, link, today, stopped=False):
    cloud = provider.startswith("ow:")
    day = reading.summary_date if reading else None
    future_day = future.summary_date if future else None
    if not (reading or future) and link and link["latest_day"]:
        latest = link["latest_day"]
        day, future_day = (latest, None) if latest <= today else (None, latest)
    measured = reading.measured if reading else {}
    identity = ((reading or future).measured.get("source") or {}) if reading or future else {}
    scoped = measured.get("sampling_window") == "source_scoped_observations"
    # Legacy raw identifiers can contain vendor serial numbers. Use a patient-bound display key.
    display_key = sha256(f"{patient_id}\0{provider}\0{key}".encode()).hexdigest()[:16] if key else None
    sync_time = link["provider_last_synced_at"] if link else None
    sync_day = sync_time.astimezone(ZoneInfo(os.getenv("WINSLOW_TIMEZONE", "America/New_York"))).date() if sync_time else None
    sync_state = "unknown"
    if sync_day:
        sync_state = freshness(sync_day, sync_day if sync_day > today else None, today)
    access = link["connection_status"] if link else "unknown"
    if stopped and cloud:
        access = "sharing_stopped"
    return {
        "patient_id": patient_id, "patient": patient,
        "provider": provider.removeprefix("ow:"), "origin": "open_wearables" if cloud else "direct",
        "writer": identity.get("source"), "device_model": identity.get("device"),
        "device_type": identity.get("device_type"), "device_key": display_key,
        "connection_status": access,
        "connection_checked_at": link["checked_at"] if link else None,
        "provider_last_synced_at": sync_time, "provider_sync_freshness": sync_state,
        "measurement_day": day, "future_measurement_day": future_day,
        "received_at": reading.observed_at if cloud and scoped else None,
        "freshness": freshness(day, future_day, today),
        # OW does not expose model-specific hardware telemetry in the observation contract.
        "wear_time_hours": None if cloud else measured.get("wear_time_hours"),
        "battery_percent": None, "device_available": None,
    }


async def source_rows(db, clinic, today, connections, patient_id=None):
    # At most two rows per identity reach the application: newest eligible day and newest future day.
    r = SourceReading
    ranked = (select(r.patient_id, Patient.full_name, r.provider, r.device_key, r.summary_date,
                     r.observed_at, r.measured, WearableEnrollment.revoked_at,
                     func.row_number().over(
                         partition_by=(r.patient_id, r.provider, r.device_key, r.summary_date > today),
                         order_by=r.summary_date.desc()).label("position"))
              .join(Patient, Patient.id == r.patient_id)
              .outerjoin(WearableEnrollment, (WearableEnrollment.patient_id == Patient.id)
                         & (WearableEnrollment.clinic_id == clinic))
              .where(Patient.clinic_id == clinic, Patient.is_active.is_(True)))
    if patient_id is not None:
        ranked = ranked.where(r.patient_id == patient_id)
    ranked = ranked.subquery()
    groups = defaultdict(dict)
    for row in await db.execute(select(ranked).where(ranked.c.position == 1)):
        groups[(row.patient_id, row.provider, row.device_key)][row.summary_date > today] = row
    links = {(row["patient_id"], "ow:" + row["provider"]): row for row in connections}
    rows = []
    seen = set()
    for (pid, provider, key), group in groups.items():
        current, future = group.get(False), group.get(True)
        details = current or future
        seen.add((pid, provider))
        rows.append(source_row(pid, details.full_name, provider, key, current, future,
                               links.get((pid, provider)), today, bool(details.revoked_at)))
    for (pid, provider), link in links.items():
        if (pid, provider) not in seen:
            rows.append(source_row(pid, link["patient"], provider, "", None, None, link, today))
    return sorted(rows, key=lambda row: (row["patient"], row["patient_id"], row["provider"],
                                         row["origin"], row["writer"] or "", row["device_key"] or ""))

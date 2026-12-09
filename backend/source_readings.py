"""Retain normalized observations before selecting the daily row consumed by rounds."""
from datetime import timezone

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from models import DailySummary, SourceReading, RoundsSourcePreference

IDENTITY = {"id", "clinic_id", "patient_id", "summary_date", "provider", "device_id", "last_sync_utc"}
FIELDS = tuple(c.name for c in DailySummary.__table__.columns if c.name not in IDENTITY)


async def retain(db, values, extras):
    observed = values["last_sync_utc"]
    if observed.tzinfo is None:
        observed = observed.replace(tzinfo=timezone.utc)
    measured = {field: values.get(field) for field in FIELDS}
    measured.update(extras)
    stmt = insert(SourceReading).values(
        patient_id=values["patient_id"], summary_date=values["summary_date"],
        provider=values["provider"], device_key=values.get("device_id") or "",
        measured=measured, observed_at=observed)
    return await db.scalar(stmt.on_conflict_do_update(
        index_elements=["patient_id", "summary_date", "provider", "device_key"],
        set_={"measured": stmt.excluded.measured, "observed_at": stmt.excluded.observed_at},
        where=SourceReading.observed_at <= stmt.excluded.observed_at).returning(SourceReading.provider))


async def store_reading(db, values, extras=None):
    """Keep the established source for each day; later sources remain available for review."""
    patient_id, day = values["patient_id"], values["summary_date"]
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 3))"),
                     {"key": f"{patient_id}:{day.isoformat()}"})
    existing = await db.scalar(select(DailySummary).where(
        DailySummary.patient_id == patient_id, DailySummary.summary_date == day))
    replace_legacy_projection = False
    if existing:
        key = (patient_id, day, existing.provider, existing.device_id or "")
        prior_reading = await db.get(SourceReading, key)
        if prior_reading is None:
            prior = {c.name: getattr(existing, c.name) for c in DailySummary.__table__.columns}
            metadata = {"hrv_method": "rmssd" if existing.hrv_rmssd_ms is not None else None}
            if existing.provider.startswith("ow:") and existing.wear_time_hours == 0:
                metadata["wear_time_hours"] = None
            if existing.provider.startswith("ow:"):
                metadata["sampling_window"] = "legacy_unverified_summary"
            await retain(db, prior, metadata)
        # Old merged summaries named only the winning device. A verified re-import can
        # legitimately have a different device key within that same provider.
        replace_legacy_projection = (
            existing.provider == values["provider"] and existing.provider.startswith("ow:")
            and (extras or {}).get("sampling_window") == "source_scoped_observations"
            and (prior_reading is None or prior_reading.measured.get("sampling_window") != "source_scoped_observations")
        )
    saved = await retain(db, values, extras or {"hrv_method": "rmssd" if values.get("hrv_rmssd_ms") is not None else None})
    if not saved:
        return False
    if existing and not replace_legacy_projection and (existing.provider, existing.device_id or "") != (values["provider"], values.get("device_id") or ""):
        preference = await db.scalar(select(RoundsSourcePreference.provider).where(
            RoundsSourcePreference.patient_id == patient_id,
            RoundsSourcePreference.from_day <= day).order_by(RoundsSourcePreference.from_day.desc()).limit(1))
        if values["provider"] != preference or existing.provider == preference:
            return False
    if existing and (replace_legacy_projection or existing.provider != values["provider"]):
        values = {**{k: None for k in FIELDS}, "device_id": None, "fda_cleared_device": False, "high_exertion_prev_day": False, **values}
    stmt = insert(DailySummary).values(**values)
    await db.execute(stmt.on_conflict_do_update(
        constraint="uq_patient_summary_date",
        set_={k: stmt.excluded[k] for k in values if k not in ("patient_id", "summary_date")}))
    return True

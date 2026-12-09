"""Import a patient-requested 21-day history, with retryable, transactional progress."""
from datetime import timedelta

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from models import WearableEnrollment, WearableHistoryRequest
from wearables_bridge import Enrollment, reconcile


async def import_history(db, patient_id, clinic, day, *, request_new=False):
    lock_key = f"{clinic}:{patient_id}"
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"),
        {"lock_key": lock_key},
    )
    enrollment = await db.get(WearableEnrollment, patient_id, populate_existing=True)
    if not enrollment or enrollment.clinic_id != clinic or enrollment.revoked_at or not enrollment.user_id:
        raise HTTPException(409, "An authorized device connection is required.")
    if request_new:
        await db.execute(insert(WearableHistoryRequest).values(
            patient_id=patient_id, through_day=day, status="pending").on_conflict_do_nothing())
    job = await db.scalar(select(WearableHistoryRequest).where(
        WearableHistoryRequest.patient_id == patient_id,
        WearableHistoryRequest.through_day == day).with_for_update())
    if not job:
        raise HTTPException(404, "No history request for this date.")
    if job.status == "pending":
        try:
            async with db.begin_nested():
                dates = await reconcile(db, Enrollment(patient_id=patient_id, clinic_id=clinic),
                                        enrollment.user_id, day - timedelta(days=20), day)
        except HTTPException as error:
            if error.status_code not in {502, 503}:
                raise
        else:
            job.status = "complete" if (dates or not request_new) else "pending"
            job.imported_days = len(dates)
    return {"status": job.status, "imported_days": job.imported_days, "through_day": day}

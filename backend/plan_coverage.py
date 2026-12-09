"""Clinic-wide monitoring plan revisions with primary-owner preservation and covering-author audit."""
from datetime import date, datetime, timezone
from typing import List, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import MonitoringPlanRevision, Patient

ALLOWED_METRICS = {
    "rhr_bpm", "hrv_rmssd_ms", "resp_rate_brpm", "spo2_mean_pct", "skin_temp_delta_c",
    "blood_pressure", "weight", "resting_hr", "hrv", "respiratory_rate", "oxygen_saturation", "sleep", "steps",
}


class SaveMonitoringPlanPayload(BaseModel):
    cadence: Literal["daily", "twice_weekly", "weekly", "monthly", "prn"]
    metrics: List[str] = Field(min_length=1)
    effective_date: date
    expected_revision: int | None = Field(default=None)
    reassign_owner_to_me: bool = False


async def save_plan_revision_with_coverage(
    db: AsyncSession,
    patient_id: str,
    staff: dict,
    payload: SaveMonitoringPlanPayload,
) -> dict:
    if staff.get("role", "clinician") not in {"clinician", "admin"}:
        raise HTTPException(403, "Only licensed clinicians or clinic admins may modify a monitoring plan.")

    invalid = set(payload.metrics) - ALLOWED_METRICS
    if invalid:
        raise HTTPException(422, f"Unsupported monitoring metrics: {', '.join(sorted(invalid))}")

    patient = await db.scalar(
        select(Patient)
        .where(Patient.id == patient_id, Patient.clinic_id == staff["clinic_id"], Patient.is_active.is_(True))
        .with_for_update()
    )
    if not patient:
        raise HTTPException(404, "Patient not found in this clinic.")

    latest = await db.scalar(
        select(MonitoringPlanRevision)
        .where(
            MonitoringPlanRevision.patient_id == patient_id,
            MonitoringPlanRevision.clinic_id == staff["clinic_id"],
        )
        .order_by(MonitoringPlanRevision.revision.desc())
        .limit(1)
    )

    current_rev = latest.revision if latest else 0
    if payload.expected_revision is not None and payload.expected_revision != current_rev:
        raise HTTPException(
            409,
            f"Plan changed in another window (at revision {current_rev}). Reopen the plan before saving.",
        )

    actor_id = staff["clinician_id"]
    actor_name = staff.get("clinician_name") or staff.get("name") or actor_id

    if latest is None or payload.reassign_owner_to_me:
        owner_id, owner_name = actor_id, actor_name
    else:
        owner_id, owner_name = latest.owner_id, latest.owner_name

    next_rev = current_rev + 1
    row = MonitoringPlanRevision(
        patient_id=patient_id,
        revision=next_rev,
        clinic_id=staff["clinic_id"],
        owner_id=owner_id,
        owner_name=owner_name,
        author_id=actor_id,
        author_name=actor_name,
        cadence=payload.cadence,
        metrics=payload.metrics,
        effective_date=payload.effective_date,
        recorded_at=datetime.now(timezone.utc),
    )
    db.add(row)
    return {
        "patient_id": patient_id,
        "revision": next_rev,
        "owner_id": owner_id,
        "owner_name": owner_name,
        "authored_by_id": actor_id,
        "authored_by_name": actor_name,
        "covered_by_colleague": owner_id != actor_id,
        "cadence": row.cadence,
        "metrics": row.metrics,
        "effective_date": row.effective_date,
    }

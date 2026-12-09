"""Append-only clinician monitoring plans with shift-coverage audit trail."""
import os
from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from models import MonitoringPlanRevision as Revision, Patient, get_db
from workspace_auth import require_operator

router = APIRouter(prefix="/api/v1/doctor/patients", tags=["Monitoring plans"])
Metric = Literal["resting_hr", "hrv", "respiratory_rate", "oxygen_saturation", "sleep", "steps"]


class PlanEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: int = Field(ge=0)
    effective_date: date
    cadence: Literal["daily", "weekly", "monthly"]
    metrics: list[Metric] = Field(min_length=1, max_length=6)
    cover_for_owner: bool = False
    reassign_owner_to_me: bool = False

    @field_validator("metrics")
    @classmethod
    def unique_metrics(cls, values):
        if len(values) != len(set(values)):
            raise ValueError("Select each metric once.")
        return values


async def patient_scope(db, patient_id, clinic_id, lock=False):
    stmt = select(Patient.id).where(Patient.id == patient_id, Patient.clinic_id == clinic_id)
    if lock:
        stmt = stmt.with_for_update()
    if await db.scalar(stmt) is None:
        raise HTTPException(404, "Patient not found in this clinic.")


def revisions(patient_id, clinic_id):
    return select(Revision).where(Revision.patient_id == patient_id, Revision.clinic_id == clinic_id).order_by(Revision.revision.desc())


def record(row):
    out = dict(
        revision=row.revision,
        owner_id=row.owner_id,
        owner_name=row.owner_name,
        effective_date=row.effective_date,
        recorded_at=row.recorded_at,
        cadence=row.cadence,
        metrics=row.metrics,
    )
    if getattr(row, "author_id", None):
        out["author_id"] = row.author_id
        out["author_name"] = row.author_name
    return out


@router.get("/{patient_id}/monitoring-plan")
async def view_plan(patient_id: str, request: Request, as_of: date, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    await patient_scope(db, patient_id, staff["clinic_id"])
    rows = (await db.scalars(revisions(patient_id, staff["clinic_id"]))).all()
    history = [record(row) for row in rows]
    return {"as_of": as_of, "effective": next((r for r in history if r["effective_date"] <= as_of), None),
            "history": history}


@router.post("/{patient_id}/monitoring-plan", status_code=201)
async def revise_plan(patient_id: str, edit: PlanEdit, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    if staff.get("role", "clinician") not in {"clinician", "admin"}:
        raise HTTPException(403, "Only licensed clinicians or clinic admins may revise a monitoring plan.")
    await patient_scope(db, patient_id, staff["clinic_id"], lock=True)
    latest = await db.scalar(revisions(patient_id, staff["clinic_id"]).limit(1))

    allow_coverage = edit.cover_for_owner or edit.reassign_owner_to_me or (
        os.getenv("WINSLOW_ALLOW_CLINIC_PLAN_COVERAGE") == "true"
    )
    if latest and latest.owner_id != staff["clinician_id"] and not allow_coverage:
        raise HTTPException(403, "Only the plan owner can revise this plan.")

    previous = latest.revision if latest else 0
    if edit.expected_revision != previous:
        raise HTTPException(409, "The plan has changed. Reopen it to review the latest revision.")
    if latest and edit.effective_date < latest.effective_date:
        raise HTTPException(422, "Choose an effective date on or after the latest revision.")

    if latest is None or edit.reassign_owner_to_me:
        owner_id, owner_name = staff["clinician_id"], staff["name"]
    else:
        owner_id, owner_name = latest.owner_id, latest.owner_name

    row = Revision(
        patient_id=patient_id,
        clinic_id=staff["clinic_id"],
        owner_id=owner_id,
        owner_name=owner_name,
        author_id=staff["clinician_id"],
        author_name=staff["name"],
        revision=previous + 1,
        effective_date=edit.effective_date,
        cadence=edit.cadence,
        metrics=edit.metrics,
    )
    db.add(row)
    await db.flush()
    return record(row)

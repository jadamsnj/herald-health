"""FHIR R4 Appointment & CSV Clinic Schedule Bridge for Herald Health v3.0."""
import csv
import io
from datetime import date, datetime, time, timedelta, timezone
import os
from typing import List, Literal, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from models import Base, DailySummary, DailyTriageScore, Patient, PatientDailyCheckIn, SpotObservation, get_db

schedule_router = APIRouter(prefix="/api/v1/doctor/schedule", tags=["v3 Clinic Schedule & Pre-Visit Prep"])

FHIR_STATUS = Literal["booked", "arrived", "checked-in", "fulfilled", "cancelled"]


class ClinicAppointment(Base):
    __tablename__ = "clinic_appointments"
    __table_args__ = (
        Index("ix_appt_clinic_start", "clinic_id", "scheduled_start_utc"),
    )

    id: Mapped[str] = mapped_column(String(96), primary_key=True)
    clinic_id: Mapped[str] = mapped_column(String(64), index=True)
    patient_id: Mapped[str] = mapped_column(ForeignKey("patients.id", ondelete="CASCADE"), index=True)
    clinician_id: Mapped[str] = mapped_column(String(64), index=True)
    clinician_name: Mapped[str] = mapped_column(String(160))
    scheduled_start_utc: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    duration_minutes: Mapped[int] = mapped_column(Integer, default=20)
    visit_type: Mapped[str] = mapped_column(String(120), default="Follow-Up Visit")
    fhir_status: Mapped[str] = mapped_column(String(24), default="booked")
    room_label: Mapped[Optional[str]] = mapped_column(String(40))
    external_source: Mapped[str] = mapped_column(String(40), default="manual")


class FhirAppointmentUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    appointment_id: str = Field(min_length=2, max_length=96)
    clinic_id: str = Field(min_length=2, max_length=64)
    patient_id: str = Field(min_length=2, max_length=64)
    clinician_id: str = Field(min_length=2, max_length=64)
    clinician_name: str = Field(min_length=2, max_length=160)
    scheduled_start: AwareDatetime
    duration_minutes: int = Field(default=20, ge=5, le=180)
    visit_type: str = Field(default="Follow-Up Visit", max_length=120)
    fhir_status: FHIR_STATUS = "booked"
    room_label: Optional[str] = Field(default=None, max_length=40)
    external_source: str = Field(default="fhir_r4", max_length=40)


def parse_csv_schedule_rows(csv_text: str, default_clinic_id: str) -> List[FhirAppointmentUpsert]:
    """Parses front-desk CSV exports into validated FhirAppointmentUpsert items."""
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    parsed: List[FhirAppointmentUpsert] = []
    for idx, raw in enumerate(reader, start=1):
        pid = (raw.get("patient_id") or "").strip()
        start_raw = (raw.get("scheduled_start") or "").strip()
        if not pid or not start_raw:
            continue
        appt_id = (raw.get("appointment_id") or f"csv_{default_clinic_id}_{pid}_{idx}").strip()
        status_val = (raw.get("fhir_status") or "booked").strip().lower()
        if status_val not in {"booked", "arrived", "checked-in", "fulfilled", "cancelled"}:
            status_val = "booked"
        parsed.append(
            FhirAppointmentUpsert(
                appointment_id=appt_id,
                clinic_id=(raw.get("clinic_id") or default_clinic_id).strip(),
                patient_id=pid,
                clinician_id=(raw.get("clinician_id") or "dr_patel_01").strip(),
                clinician_name=(raw.get("clinician_name") or "Dr. Arjun Patel").strip(),
                scheduled_start=start_raw,
                duration_minutes=int(raw.get("duration_minutes") or 20),
                visit_type=(raw.get("visit_type") or "Follow-Up Visit").strip(),
                fhir_status=status_val,  # type: ignore[arg-type]
                room_label=(raw.get("room_label") or "").strip() or None,
                external_source="csv_upload",
            )
        )
    return parsed


async def _upsert_appointment_item(db: AsyncSession, item: FhirAppointmentUpsert) -> str:
    patient = await db.scalar(
        select(Patient).where(
            Patient.id == item.patient_id,
            Patient.clinic_id == item.clinic_id,
            Patient.is_active.is_(True),
        )
    )
    if not patient:
        raise HTTPException(404, f"Active patient '{item.patient_id}' not found in clinic '{item.clinic_id}'.")

    values = {
        "id": item.appointment_id,
        "clinic_id": item.clinic_id,
        "patient_id": item.patient_id,
        "clinician_id": item.clinician_id,
        "clinician_name": item.clinician_name,
        "scheduled_start_utc": item.scheduled_start.astimezone(timezone.utc),
        "duration_minutes": item.duration_minutes,
        "visit_type": item.visit_type,
        "fhir_status": item.fhir_status,
        "room_label": item.room_label,
        "external_source": item.external_source,
    }
    stmt = pg_insert(ClinicAppointment).values(**values)
    stmt = stmt.on_conflict_do_update(
        index_elements=["id"],
        set_={k: stmt.excluded[k] for k in values if k != "id"},
    )
    await db.execute(stmt)
    return item.appointment_id


@schedule_router.post("/appointments")
async def upsert_fhir_appointment(
    item: FhirAppointmentUpsert,
    db: AsyncSession = Depends(get_db),
):
    appt_id = await _upsert_appointment_item(db, item)
    return {"status": "scheduled", "appointment_id": appt_id, "fhir_status": item.fhir_status}


@schedule_router.post("/import-csv")
async def import_schedule_csv(
    clinic_id: str = Query(...),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
):
    raw_bytes = await file.read()
    items = parse_csv_schedule_rows(raw_bytes.decode("utf-8"), default_clinic_id=clinic_id)
    imported_ids = []
    for item in items:
        imported_ids.append(await _upsert_appointment_item(db, item))
    return {"status": "imported", "count": len(imported_ids), "appointment_ids": imported_ids}


@schedule_router.get("/day")
async def get_scheduled_visits_for_day(
    clinic_id: str = Query(...),
    visit_date: date = Query(...),
    clinician_id: Optional[str] = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    """Returns chronological scheduled patients enriched with 21-day adherence, triage, and spot vitals."""
    zone = ZoneInfo(os.getenv("WINSLOW_TIMEZONE", "America/New_York"))
    day_start = datetime.combine(visit_date, time.min, zone).astimezone(timezone.utc)
    day_end = datetime.combine(visit_date + timedelta(days=1), time.min, zone).astimezone(timezone.utc)

    stmt = select(ClinicAppointment).where(
        ClinicAppointment.clinic_id == clinic_id,
        ClinicAppointment.scheduled_start_utc >= day_start,
        ClinicAppointment.scheduled_start_utc < day_end,
        ClinicAppointment.fhir_status != "cancelled",
    )
    if clinician_id:
        stmt = stmt.where(ClinicAppointment.clinician_id == clinician_id)

    appts = (await db.scalars(stmt.order_by(ClinicAppointment.scheduled_start_utc.asc()))).all()
    visits = []

    for appt in appts:
        patient = await db.get(Patient, appt.patient_id)
        if not patient:
            continue

        triage = await db.scalar(
            select(DailyTriageScore).where(
                DailyTriageScore.patient_id == patient.id,
                DailyTriageScore.summary_date == visit_date,
            )
        )
        recent_summaries = (
            await db.scalars(
                select(DailySummary)
                .where(
                    DailySummary.patient_id == patient.id,
                    DailySummary.summary_date.between(visit_date - timedelta(days=20), visit_date),
                )
                .order_by(DailySummary.summary_date.desc())
            )
        ).all()
        latest_checkin = await db.scalar(
            select(PatientDailyCheckIn)
            .where(
                PatientDailyCheckIn.patient_id == patient.id,
                PatientDailyCheckIn.log_date <= visit_date,
            )
            .order_by(PatientDailyCheckIn.log_date.desc())
            .limit(1)
        )
        latest_spots = (
            await db.scalars(
                select(SpotObservation)
                .where(
                    SpotObservation.patient_id == patient.id,
                    SpotObservation.measured_at < day_end,
                )
                .order_by(SpotObservation.measured_at.desc())
                .limit(4)
            )
        ).all()

        latest_sum = recent_summaries[0] if recent_summaries else None
        visits.append({
            "appointment_id": appt.id,
            "scheduled_start_utc": appt.scheduled_start_utc.isoformat(),
            "duration_minutes": appt.duration_minutes,
            "visit_type": appt.visit_type,
            "fhir_status": appt.fhir_status,
            "room_label": appt.room_label,
            "clinician_id": appt.clinician_id,
            "clinician_name": appt.clinician_name,
            "patient": {
                "patient_id": patient.id,
                "full_name": patient.full_name,
                "age": patient.age,
                "tags": patient.tags,
            },
            "pre_visit_glance": {
                "synced_days_21d": len(recent_summaries),
                "tier": triage.tier if triage else "STABLE",
                "priority_score": triage.priority_score if triage else 0,
                "headline": triage.headline_summary if triage else "Within 21-day personal baseline.",
                "latest_rhr_bpm": latest_sum.rhr_bpm if latest_sum else None,
                "latest_hrv_rmssd_ms": latest_sum.hrv_rmssd_ms if latest_sum else None,
                "latest_spo2_pct": latest_sum.spo2_mean_pct if latest_sum else None,
                "latest_symptoms": latest_checkin.symptoms if latest_checkin else [],
                "latest_note": latest_checkin.free_text_note if latest_checkin else None,
                "recent_spot_observations": [row.observation for row in latest_spots],
            },
        })

    return {"clinic_id": clinic_id, "visit_date": visit_date.isoformat(), "visits": visits}

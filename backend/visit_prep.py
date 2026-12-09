"""Clinic schedule from the EHR and the visit prep brief.

Schedule sources, all EHR-neutral:
- FHIR R4 push: POST an Appointment or a Bundle of Appointments (Epic, athenahealth, eClinicalWorks,
  Cerner/Oracle and most certified EHRs expose this resource).
- FHIR R4 pull: SMART Backend Services (signed JWT client assertion) against the clinic's FHIR server,
  run by /api/v1/jobs/sync-schedule and by the morning pipeline.
- CSV export from a front desk or calendar.
- Google or Outlook calendar, read through its private iCalendar address (calendar_feeds.py).

Patients and practitioners are matched through explicit external-id links. Nothing is matched by name.
The prep brief shows missing data as missing. It never fills a gap with "stable"."""
import csv
import io
import os
import time as clock
import uuid
from datetime import date, datetime, time, timedelta, timezone
from statistics import mean
from typing import Literal, Optional
from zoneinfo import ZoneInfo

import httpx
import jwt
from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from models import (BPAlert, CareTask, ClinicAppointment, DailySummary, DailyTriageScore, DeviceConnection, Patient,
                    PatientDailyCheckIn, PatientExternalId, SpotObservation, StaffExternalId, get_db)
from workspace_auth import clinic_id, require_operator

router = APIRouter(tags=["Clinic schedule & visit prep"])
STATUS_MAP = {"proposed": "booked", "pending": "booked", "booked": "booked", "arrived": "arrived",
              "checked-in": "checked-in", "fulfilled": "fulfilled", "cancelled": "cancelled",
              "noshow": "cancelled", "entered-in-error": "cancelled", "waitlist": "booked"}


def _zone():
    return ZoneInfo(os.getenv("WINSLOW_TIMEZONE", "America/New_York"))


def fhir_system() -> str:
    return os.getenv("FHIR_BASE_URL", "").rstrip("/") or "fhir"


# ---------- identity links ----------

class ExternalIds(BaseModel):
    model_config = ConfigDict(extra="forbid")
    system: str = Field(min_length=1, max_length=200)
    value: str = Field(min_length=1, max_length=128)


@router.put("/api/v1/doctor/patients/{patient_id}/external-ids")
async def link_patient(patient_id: str, payload: ExternalIds, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    patient = await db.scalar(select(Patient).where(Patient.id == patient_id, Patient.clinic_id == staff["clinic_id"]))
    if not patient:
        raise HTTPException(404, "Patient not found in this clinic.")
    stmt = insert(PatientExternalId).values(clinic_id=staff["clinic_id"], system=payload.system,
                                            value=payload.value, patient_id=patient_id)
    await db.execute(stmt.on_conflict_do_update(index_elements=["clinic_id", "system", "value"],
                                                set_={"patient_id": patient_id}))
    return {"status": "linked", "patient_id": patient_id, **payload.model_dump()}


# ---------- FHIR R4 Appointment parsing ----------

class ParsedVisit(BaseModel):
    appointment_id: str
    patient_ref: str
    practitioner_ref: Optional[str] = None
    practitioner_name: Optional[str] = None
    start: AwareDatetime
    duration_minutes: int = 20
    visit_type: str = "Follow-up visit"
    status: str = "booked"
    room_label: Optional[str] = None


def parse_fhir_appointment(resource: dict) -> ParsedVisit:
    if resource.get("resourceType") != "Appointment" or not resource.get("id") or not resource.get("start"):
        raise ValueError("An Appointment needs resourceType, id and start.")
    patient_ref = practitioner_ref = practitioner_name = room = None
    for participant in resource.get("participant") or []:
        actor = participant.get("actor") or {}
        ref = actor.get("reference") or ""
        if ref.startswith("Patient/"):
            patient_ref = ref.split("/", 1)[1]
        elif ref.startswith("Practitioner/") and not practitioner_ref:
            practitioner_ref, practitioner_name = ref.split("/", 1)[1], actor.get("display")
        elif ref.startswith("Location/"):
            room = actor.get("display")
    if not patient_ref:
        raise ValueError("The Appointment has no Patient participant.")
    start = datetime.fromisoformat(resource["start"].replace("Z", "+00:00"))
    minutes = resource.get("minutesDuration")
    if not minutes and resource.get("end"):
        minutes = int((datetime.fromisoformat(resource["end"].replace("Z", "+00:00")) - start).total_seconds() // 60)
    kind = ((resource.get("appointmentType") or {}).get("text")
            or next((s.get("text") for s in resource.get("serviceType") or [] if s.get("text")), None)
            or resource.get("description") or "Follow-up visit")
    return ParsedVisit(appointment_id=str(resource["id"]), patient_ref=patient_ref, practitioner_ref=practitioner_ref,
                       practitioner_name=practitioner_name, start=start, duration_minutes=max(5, min(int(minutes or 20), 480)),
                       visit_type=kind[:120], status=STATUS_MAP.get(resource.get("status", "booked"), "booked"),
                       room_label=(room or None) and room[:40])


async def store_visit(db, clinic: str, system: str, visit: ParsedVisit, source: str,
                      clinician: Optional[tuple] = None):
    """clinician=(id, name) pins the visit to a clinician, e.g. the owner of the calendar it came from."""
    patient_id = await db.scalar(select(PatientExternalId.patient_id).where(
        PatientExternalId.clinic_id == clinic, PatientExternalId.system == system,
        PatientExternalId.value == visit.patient_ref))
    if not patient_id:
        return {"appointment_id": visit.appointment_id, "status": "unmatched_patient", "patient_ref": visit.patient_ref}
    clinician_id = clinician[0] if clinician else None
    if clinician:
        visit = visit.model_copy(update={"practitioner_name": visit.practitioner_name or clinician[1]})
    elif visit.practitioner_ref:
        clinician_id = await db.scalar(select(StaffExternalId.clinician_id).where(
            StaffExternalId.clinic_id == clinic, StaffExternalId.system == system,
            StaffExternalId.value == visit.practitioner_ref))
    if not clinician_id:
        clinician_id = await db.scalar(select(Patient.assigned_clinician_id).where(Patient.id == patient_id))
    values = {"id": f"{source}:{visit.appointment_id}"[:96], "clinic_id": clinic, "patient_id": patient_id,
              "clinician_id": clinician_id, "clinician_name": (visit.practitioner_name or clinician_id)[:160],
              "scheduled_start_utc": visit.start.astimezone(timezone.utc), "duration_minutes": visit.duration_minutes,
              "visit_type": visit.visit_type, "fhir_status": visit.status, "room_label": visit.room_label,
              "external_source": source}
    stmt = insert(ClinicAppointment).values(**values)
    await db.execute(stmt.on_conflict_do_update(index_elements=["id"], set_={k: stmt.excluded[k] for k in values if k != "id"}))
    return {"appointment_id": values["id"], "status": "scheduled", "patient_id": patient_id}


async def ingest_fhir(db, clinic, body: dict, system: str, source="fhir_r4"):
    if body.get("resourceType") == "Bundle":
        resources = [e.get("resource") or {} for e in body.get("entry") or []]
    else:
        resources = [body]
    results = []
    for resource in resources:
        if resource.get("resourceType") != "Appointment":
            continue
        try:
            visit = parse_fhir_appointment(resource)
        except ValueError as error:
            results.append({"appointment_id": resource.get("id"), "status": "invalid", "detail": str(error)})
            continue
        results.append(await store_visit(db, clinic, system, visit, source))
    return results


@router.post("/api/v1/doctor/schedule/fhir")
async def push_fhir(request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    try:
        body = await request.json()
    except ValueError as error:
        raise HTTPException(422, "Send a FHIR R4 Appointment or Bundle as JSON.") from error
    results = await ingest_fhir(db, staff["clinic_id"], body, fhir_system())
    return {"results": results, "scheduled": sum(r["status"] == "scheduled" for r in results)}


@router.post("/api/v1/doctor/schedule/import-csv")
async def import_csv(request: Request, file: UploadFile = File(...), db: AsyncSession = Depends(get_db)):
    """Columns: appointment_id, mrn (or patient_id), scheduled_start (ISO with offset), duration_minutes,
    visit_type, status, practitioner_id, practitioner_name, room_label. MRNs match links under system 'mrn'."""
    staff = require_operator(request)
    reader = csv.DictReader(io.StringIO((await file.read()).decode("utf-8-sig")))
    results = []
    for n, row in enumerate(reader, start=2):
        mrn, pid = (row.get("mrn") or "").strip(), (row.get("patient_id") or "").strip()
        try:
            visit = ParsedVisit(appointment_id=(row.get("appointment_id") or f"row{n}").strip(), patient_ref=mrn or pid,
                                practitioner_ref=(row.get("practitioner_id") or "").strip() or None,
                                practitioner_name=(row.get("practitioner_name") or "").strip() or None,
                                start=(row.get("scheduled_start") or "").strip(),
                                duration_minutes=int(row.get("duration_minutes") or 20),
                                visit_type=(row.get("visit_type") or "Follow-up visit").strip()[:120],
                                status=STATUS_MAP.get((row.get("status") or "booked").strip().lower(), "booked"),
                                room_label=(row.get("room_label") or "").strip()[:40] or None)
        except (ValueError, TypeError) as error:
            results.append({"row": n, "status": "invalid", "detail": str(error)[:200]})
            continue
        if not mrn and pid:
            # Direct Herald ids are accepted only for patients in this clinic.
            if await db.scalar(select(Patient.id).where(Patient.id == pid, Patient.clinic_id == staff["clinic_id"])):
                await db.execute(insert(PatientExternalId).values(clinic_id=staff["clinic_id"], system="herald",
                                                                  value=pid, patient_id=pid).on_conflict_do_nothing())
        results.append(await store_visit(db, staff["clinic_id"], "mrn" if mrn else "herald", visit, "csv"))
    return {"results": results, "scheduled": sum(r.get("status") == "scheduled" for r in results)}


# ---------- FHIR R4 pull with SMART Backend Services ----------

def fhir_configured() -> bool:
    return all(os.getenv(k) for k in ("FHIR_BASE_URL", "FHIR_TOKEN_URL", "FHIR_CLIENT_ID", "FHIR_PRIVATE_KEY_PATH"))


def client_assertion() -> str:
    with open(os.environ["FHIR_PRIVATE_KEY_PATH"], "rb") as handle:
        key = handle.read()
    now = int(clock.time())
    headers = {"kid": os.environ["FHIR_KEY_ID"]} if os.getenv("FHIR_KEY_ID") else None
    return jwt.encode({"iss": os.environ["FHIR_CLIENT_ID"], "sub": os.environ["FHIR_CLIENT_ID"],
                       "aud": os.environ["FHIR_TOKEN_URL"], "jti": str(uuid.uuid4()), "exp": now + 240},
                      key, algorithm=os.getenv("FHIR_JWT_ALG", "RS384"), headers=headers)


async def pull_schedule(db, clinic: str, first_day: date, days: int = 2):
    if not fhir_configured():
        return {"status": "not_configured"}
    base = os.environ["FHIR_BASE_URL"].rstrip("/")
    zone = _zone()
    start = datetime.combine(first_day, time.min, zone).isoformat()
    end = datetime.combine(first_day + timedelta(days=days), time.min, zone).isoformat()
    async with httpx.AsyncClient(timeout=30) as client:
        token = await client.post(os.environ["FHIR_TOKEN_URL"], data={
            "grant_type": "client_credentials",
            "scope": os.getenv("FHIR_SCOPE", "system/Appointment.read system/Patient.read"),
            "client_assertion_type": "urn:ietf:params:oauth:client-assertion-type:jwt-bearer",
            "client_assertion": client_assertion()})
        token.raise_for_status()
        headers = {"Authorization": "Bearer " + token.json()["access_token"], "Accept": "application/fhir+json"}
        params = [("date", "ge" + start), ("date", "lt" + end), ("_count", "100")]
        if os.getenv("FHIR_SCHEDULE_FILTER"):  # e.g. "location=Location/123" or "practitioner=Practitioner/9"
            params.extend(tuple(p.split("=", 1)) for p in os.environ["FHIR_SCHEDULE_FILTER"].split("&"))
        url, results, pages = f"{base}/Appointment", [], 0
        while url and pages < 20:
            reply = await client.get(url, params=params if pages == 0 else None, headers=headers)
            reply.raise_for_status()
            bundle = reply.json()
            results.extend(await ingest_fhir(db, clinic, bundle, base))
            url = next((link["url"] for link in bundle.get("link") or [] if link.get("relation") == "next"), None)
            pages += 1
    return {"status": "synced", "appointments": len(results),
            "scheduled": sum(r["status"] == "scheduled" for r in results),
            "unmatched": [r["patient_ref"] for r in results if r["status"] == "unmatched_patient"]}


@router.post("/api/v1/jobs/sync-schedule")
async def sync_schedule_job(db: AsyncSession = Depends(get_db)):
    from calendar_feeds import sync_clinic_calendars
    today = datetime.now(_zone()).date()
    calendars = await sync_clinic_calendars(db, clinic_id(), today, days=2)
    try:
        async with db.begin_nested():
            ehr = await pull_schedule(db, clinic_id(), today, days=2)
    except (httpx.HTTPError, KeyError, ValueError, OSError) as error:
        raise HTTPException(502, "The EHR schedule could not be retrieved. Retry later.") from error
    return {**ehr, "calendars": calendars}


# ---------- visit prep brief ----------

async def prep_brief(db, patient: Patient, visit_date: date):
    zone = _zone()
    day_end = datetime.combine(visit_date + timedelta(days=1), time.min, zone)
    window_start = datetime.combine(visit_date - timedelta(days=20), time.min, zone)
    bp_rows = (await db.scalars(select(SpotObservation).where(
        SpotObservation.patient_id == patient.id, SpotObservation.clinic_id == patient.clinic_id,
        SpotObservation.measured_at >= window_start, SpotObservation.measured_at < day_end)
        .order_by(SpotObservation.measured_at.desc()))).all()
    bp = [r for r in bp_rows if r.observation.get("kind") == "blood_pressure"]
    weights = [r for r in bp_rows if r.observation.get("kind") == "weight"]
    last14 = [r for r in bp if r.measured_at >= day_end - timedelta(days=14)]
    summaries = (await db.scalars(select(DailySummary).where(
        DailySummary.patient_id == patient.id,
        DailySummary.summary_date.between(visit_date - timedelta(days=20), visit_date)))).all()
    triage = await db.scalar(select(DailyTriageScore).where(
        DailyTriageScore.patient_id == patient.id, DailyTriageScore.summary_date <= visit_date)
        .order_by(DailyTriageScore.summary_date.desc()).limit(1))
    checkin = await db.scalar(select(PatientDailyCheckIn).where(
        PatientDailyCheckIn.patient_id == patient.id, PatientDailyCheckIn.log_date <= visit_date)
        .order_by(PatientDailyCheckIn.log_date.desc()).limit(1))
    alerts = (await db.scalars(select(BPAlert).where(BPAlert.patient_id == patient.id, BPAlert.status == "open"))).all()
    sources = (await db.scalars(select(DeviceConnection).where(DeviceConnection.patient_id == patient.id))).all()

    bp_block = {"readings_14d": len(last14),
                "days_with_readings_14d": len({r.measured_at.astimezone(zone).date() for r in last14}),
                "average_14d": None, "latest": None}
    if last14:
        bp_block["average_14d"] = {"systolic": round(mean(r.observation["systolic"] for r in last14)),
                                   "diastolic": round(mean(r.observation["diastolic"] for r in last14))}
    if bp:
        o = bp[0].observation
        bp_block["latest"] = {"systolic": o["systolic"], "diastolic": o["diastolic"],
                              "measured_at": bp[0].measured_at.isoformat(), "source": o.get("source", {}).get("provider")}
    # Lead with the 7-day home average, the change since the last visit, and open follow-ups.
    week = [r for r in bp if r.measured_at >= day_end - timedelta(days=7)]
    bp_block["average_7d"] = None if not week else {
        "systolic": round(mean(r.observation["systolic"] for r in week)),
        "diastolic": round(mean(r.observation["diastolic"] for r in week)),
        "days": len({r.measured_at.astimezone(zone).date() for r in week})}
    last_visit = await db.scalar(select(ClinicAppointment).where(
        ClinicAppointment.patient_id == patient.id, ClinicAppointment.fhir_status != "cancelled",
        ClinicAppointment.scheduled_start_utc < datetime.combine(visit_date, time.min, zone))
        .order_by(ClinicAppointment.scheduled_start_utc.desc()).limit(1))
    bp_block["since_last_visit"] = None
    if last_visit:
        before = (await db.scalars(select(SpotObservation).where(
            SpotObservation.patient_id == patient.id, SpotObservation.clinic_id == patient.clinic_id,
            SpotObservation.measured_at >= last_visit.scheduled_start_utc - timedelta(days=7),
            SpotObservation.measured_at < last_visit.scheduled_start_utc))).all()
        before = [r.observation["systolic"] for r in before if r.observation.get("kind") == "blood_pressure"]
        bp_block["since_last_visit"] = {
            "last_visit": last_visit.scheduled_start_utc.astimezone(zone).date().isoformat(),
            "systolic_then": round(mean(before)) if before else None,
            "systolic_change": (bp_block["average_7d"]["systolic"] - round(mean(before)))
            if before and bp_block["average_7d"] else None}
    followups = (await db.scalars(select(CareTask).where(CareTask.patient_id == patient.id, CareTask.status == "open")
                                  .order_by(CareTask.due_on))).all()
    from preventive_metrics import bp_goal_for
    from models import AgentSuggestion
    goal = (await bp_goal_for(db, patient.clinic_id, [patient]))[patient.id]
    talking_points = []
    if bp_block["average_7d"]:
        a = bp_block["average_7d"]
        talking_points.append(f"7-day home average {a['systolic']}/{a['diastolic']} on {a['days']} days "
                              f"({'under' if a['systolic'] < goal[0] and a['diastolic'] < goal[1] else 'above'} the {goal[0]}/{goal[1]} goal).")
    # The agent's open (or recently approved) next step goes on the brief, so the visit can close it.
    agent = await db.scalar(select(AgentSuggestion).where(
        AgentSuggestion.clinic_id == patient.clinic_id, AgentSuggestion.patient_id == patient.id,
        AgentSuggestion.status.in_(("pending", "approved")),
        AgentSuggestion.created_at >= datetime.combine(visit_date - timedelta(days=30), time.min, zone))
        .order_by(AgentSuggestion.created_at.desc()).limit(1))
    for task in followups:
        overdue = (visit_date - task.due_on).days
        talking_points.append(f"Open follow-up: {task.title}" + (f" ({overdue} days overdue)." if overdue > 0 else "."))
    for alert in alerts:
        if alert.kind == "urgent":
            talking_points.append(f"Very high reading {alert.details.get('systolic'):g}/{alert.details.get('diastolic'):g} "
                                  f"on {str(alert.details.get('measured_at', ''))[:10]} is still open.")
        else:
            talking_points.extend(alert.details.get("reasons", []))
    if not last14:
        talking_points.append("No home blood pressure readings in the last 14 days.")
    elif bp_block["days_with_readings_14d"] < 6:
        talking_points.append(f"Home BP readings on only {bp_block['days_with_readings_14d']} of the last 14 days.")
    if not summaries:
        talking_points.append("No wearable data synced in the last 21 days.")
    if checkin and checkin.symptoms:
        talking_points.append("Latest check-in symptoms: " + ", ".join(checkin.symptoms) + ".")
    return {
        "patient": {"patient_id": patient.id, "full_name": patient.full_name, "age": patient.age},
        "blood_pressure": bp_block,
        "weight": {"latest": None if not weights else {k: weights[0].observation.get(k) for k in ("weight", "unit")}
                   | {"measured_at": weights[0].measured_at.isoformat()}},
        "wearable": {"synced_days_21d": len(summaries),
                     "sources": [{"provider": s.provider, "status": s.status, "latest_day": s.latest_day} for s in sources]},
        # None means "not scored". It is never shown as stable.
        "triage": None if not triage else {"tier": triage.tier, "summary_date": triage.summary_date.isoformat(),
                                           "headline": triage.headline_summary, "priority_score": triage.priority_score},
        "open_alerts": [{"id": a.id, "kind": a.kind, "opened_at": a.opened_at.isoformat()} for a in alerts],
        "open_followups": [{"id": t.id, "title": t.title, "due_on": t.due_on.isoformat()} for t in followups],
        "latest_checkin": None if not checkin else {"date": checkin.log_date.isoformat(), "symptoms": checkin.symptoms,
                                                    "note": checkin.free_text_note},
        "talking_points": talking_points,
        "agent": None if not agent else {"id": agent.id, "status": agent.status, "what_changed": agent.what_changed,
                                         "next_step": agent.next_step.get("text"), "step_id": agent.next_step.get("step_id"),
                                         "options": agent.next_step.get("options", [])},
        "disclaimer": "Summary of patient-reported and device data for clinician review. Not a diagnosis.",
    }


@router.get("/api/v1/doctor/schedule/day")
async def schedule_day(request: Request, visit_date: date, clinician_id: Optional[str] = None,
                       db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    zone = _zone()
    query = select(ClinicAppointment, Patient).join(Patient, Patient.id == ClinicAppointment.patient_id).where(
        ClinicAppointment.clinic_id == staff["clinic_id"], ClinicAppointment.fhir_status != "cancelled",
        ClinicAppointment.scheduled_start_utc >= datetime.combine(visit_date, time.min, zone),
        ClinicAppointment.scheduled_start_utc < datetime.combine(visit_date + timedelta(days=1), time.min, zone))
    if clinician_id:
        query = query.where(ClinicAppointment.clinician_id == clinician_id)
    rows = (await db.execute(query.order_by(ClinicAppointment.scheduled_start_utc))).all()
    visits = []
    for appt, patient in rows:
        visits.append({"appointment_id": appt.id, "scheduled_start": appt.scheduled_start_utc.astimezone(zone).isoformat(),
                       "duration_minutes": appt.duration_minutes, "visit_type": appt.visit_type,
                       "status": appt.fhir_status, "room_label": appt.room_label, "clinician_id": appt.clinician_id,
                       "clinician_name": appt.clinician_name, "source": appt.external_source,
                       "prep": await prep_brief(db, patient, visit_date)})
    return {"visit_date": visit_date.isoformat(), "visits": visits}

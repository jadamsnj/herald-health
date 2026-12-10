import csv
import hashlib
import io
import json
import os
import re
from uuid import UUID
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from bedrock_agent import (
    CohortFilterSpec,
    generate_patient_clinical_summary,
    parse_nl_cohort_query,
    model_credentials_configured,
)
from managed_agent import (
    AgentUnavailable,
    HistoryArguments,
    RecordArguments,
    SearchArguments,
    agent_cache_identity,
    agent_configuration,
    run_managed_agent,
)
from bedrock_agent import _offline_format_summary, _offline_parse_nl_query
from bedrock_assistant import DIRECT_MODE, assistant_configuration, run_bedrock_assistant
from models import (
    ClinicalCallLog,
    ClinicianPreference,
    DailySummary,
    DailyTriageScore,
    SourceReading,
    Patient,
    PatientDailyCheckIn,
    OutreachAttempt,
    get_db,
)
from queries import CLINIC_ACTIVITY_SQL, CLINIC_COHORT_ROLLUP_SQL
from source_readings import store_reading
from wearables_bridge import router as wearables_router, connection_status
from daily_scoring import score_clinic_day
from triage_engine import evaluate_rpm_codes_2026
from worklist_delivery import router as worklist_router
from bp_alerts import router as bp_alerts_router
from visit_prep import router as visit_prep_router
from patient_portal import router as portal_router
from workspace_auth import router as auth_router, auth_middleware, demo_mode, clinic_id as configured_clinic
from patient_access import router as patient_router
from mobile_pairing import router as mobile_router
from mobile_companion_ingest import mobile_companion_router
from monitoring_plans import router as plan_router
from spot_observations import router as spot_router
from morning_pipeline import router as pipeline_router, lifespan
from hipaa import audit_middleware
from clinic_admin import router as clinic_admin_router
from web_push import router as web_push_router
from calendar_feeds import router as calendar_router
from care_management import router as care_router
from assessments import router as assessments_router
from labs import router as labs_router
from dexcom import router as dexcom_router
from cohorts import router as cohorts_router
from staff import router as staff_router
from clinician_agent import router as agent_router
from data_import import router as import_router
from lab_feeds import router as lab_feeds_router
from forum import router as forum_router
from device_check import router as device_check_router

app = FastAPI(title="Herald Health Preventive Triage & Clinical Agent API", version="2.7.4", lifespan=lifespan)
app.middleware("http")(auth_middleware)
app.middleware("http")(audit_middleware)  # outermost, so rejected requests are logged too
app.include_router(auth_router)
app.include_router(patient_router)
app.include_router(mobile_router)
app.include_router(mobile_companion_router)
app.include_router(pipeline_router)
app.include_router(plan_router)
app.include_router(spot_router)
app.include_router(wearables_router)
app.include_router(worklist_router)
app.include_router(bp_alerts_router)
app.include_router(visit_prep_router)
app.include_router(portal_router)
app.include_router(clinic_admin_router)
app.include_router(web_push_router)
app.include_router(calendar_router)
app.include_router(care_router)
app.include_router(assessments_router)
app.include_router(labs_router)
app.include_router(dexcom_router)
app.include_router(cohorts_router)
app.include_router(staff_router)
app.include_router(agent_router)
app.include_router(import_router)
app.include_router(lab_feeds_router)
app.include_router(forum_router)
app.include_router(device_check_router)
WEB_ROOT = Path(__file__).resolve().parent / "web"
app.mount("/assets", StaticFiles(directory=WEB_ROOT), name="assets")


@app.get("/healthz", include_in_schema=False)
async def healthz(db: AsyncSession = Depends(get_db)):
    """Load balancer check: the API is up and can reach its database. No patient data."""
    from sqlalchemy import text
    await db.execute(text("SELECT 1"))
    return {"status": "ok", "version": app.version}


@app.get("/", include_in_schema=False)
async def clinician_workspace():
    return FileResponse(WEB_ROOT / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/operations", include_in_schema=False)
async def operations_page():
    return FileResponse(WEB_ROOT / "operations.html")


@app.get("/api/v1/workspace")
async def workspace_config(request: Request):
    return {
        "clinic_id": os.getenv("WINSLOW_CLINIC_ID", "clinic_sj_sports_med"),
        "clinic_name": os.getenv("WINSLOW_CLINIC_NAME", "South Jersey Sports Medicine"),
        "clinician_id": request.state.staff["clinician_id"],
        "clinician_name": request.state.staff["name"],
        "demo_date": (os.getenv("WINSLOW_DEMO_DATE", "2026-12-01") or None) if demo_mode() else None,
        "bedrock_configured": model_credentials_configured() and bool(os.getenv("BEDROCK_FILTER_MODEL_ID")),
        "export_columns": ALLOWED_EXPORT_COLUMNS,
        "clinical_agent": assistant_configuration(),
        "open_wearables": connection_status(),
        "source_setup_url": getattr(app.state, "source_setup_url", None),
    }


ALLOWED_EXPORT_COLUMNS = {
    "patient_id": "Patient ID",
    "full_name": "Patient Name",
    "age": "Age",
    "phone_e164": "Phone",
    "provider": "Wearable Source",
    "tier": "Triage Tier",
    "priority_score": "Priority Score (0-100)",
    "streak_days": "Consecutive Drift Days",
    "rhr_bpm": "RHR Today (bpm)",
    "rhr_mean": "RHR 21d Base (bpm)",
    "hrv_rmssd_ms": "HRV Today (ms)",
    "hrv_mean": "HRV 21d Base (ms)",
    "resp_rate_brpm": "Resp Rate Today (brpm)",
    "resp_mean": "Resp 21d Base (brpm)",
    "spo2_mean_pct": "SpO2 Mean (%)",
    "skin_temp_delta_c": "Skin Temp Delta (C)",
    "symptoms": "Logged Symptoms",
    "lifestyle_tags": "Lifestyle Tags",
    "checkin_note": "Patient Daily Note",
    "transmitted_days_30d": "RPM Tx Days (30d)",
    "device_supply_code": "Eligible Device CPT",
    "interactive_minutes_month": "RPM Call Mins (Month)",
    "care_mgmt_code": "Eligible Mgmt CPT",
    "call_status": "Outreach Status",
    "headline_summary": "Triage Headline",
}


# ---------- Pydantic Payloads ----------

class SourceMeta(BaseModel):
    provider: str
    device_id: Optional[str] = None
    last_sync_utc: datetime
    wear_time_hours: float = Field(ge=0.0, le=24.0)
    fda_cleared_device: bool = False


class OvernightPhysiology(BaseModel):
    rhr_bpm: Optional[float] = None
    hrv_rmssd_ms: Optional[float] = None
    resp_rate_brpm: Optional[float] = None
    spo2_mean_pct: Optional[float] = None
    spo2_min_pct: Optional[float] = None
    skin_temp_delta_c: Optional[float] = None


class SleepAndActivity(BaseModel):
    total_sleep_minutes: Optional[int] = None
    sleep_efficiency_pct: Optional[float] = None
    steps: Optional[int] = None
    active_strain_score: Optional[float] = None
    high_exertion_prev_day: bool = False


class DailyIngestPayload(BaseModel):
    schema_version: str = "1.0"
    patient_id: str
    clinic_id: str
    summary_date: date
    source: SourceMeta
    overnight_physiology: OvernightPhysiology
    sleep_and_activity: SleepAndActivity


class DailyCheckInPayload(BaseModel):
    patient_id: str
    clinic_id: str
    log_date: date
    energy_rating: Optional[int] = Field(default=None, ge=1, le=5)
    soreness_rating: Optional[int] = Field(default=None, ge=1, le=5)
    stress_rating: Optional[int] = Field(default=None, ge=1, le=5)
    lifestyle_tags: List[str] = Field(default_factory=list)
    symptoms: List[str] = Field(default_factory=list)
    free_text_note: Optional[str] = Field(default=None, max_length=500)


class CallLogPayload(BaseModel):
    patient_id: str
    clinician_id: str
    summary_date: date
    duration_seconds: int = Field(ge=1)
    clinical_notes: Optional[str] = Field(default=None, max_length=1000)


class OutreachAttemptPayload(BaseModel):
    attempt_id: UUID
    patient_id: str
    clinic_id: str
    clinician_id: str = Field(min_length=1, max_length=64)
    summary_date: date
    outcome: Literal["NO_ANSWER", "VOICEMAIL"]
    next_step: str = Field(min_length=1, max_length=500, pattern=r"\S")


class CohortSearchRequest(BaseModel):
    clinic_id: str
    clinician_id: Optional[str] = None
    target_date: date
    natural_language_query: Optional[str] = None
    filters: Optional[CohortFilterSpec] = None
    custom_columns: Optional[List[str]] = None
    patient_ids: Optional[List[str]] = None


class PreferenceUpdatePayload(BaseModel):
    clinic_id: str
    preferred_summary_style: Literal["soap", "bullets"] = "soap"
    export_columns: Optional[List[str]] = None
    saved_filters: Optional[Dict[str, dict]] = None


def outreach_status(tier, stored_status):
    if stored_status == "COMPLETED":
        return stored_status
    return "PENDING_OUTREACH" if tier in {"ACTION_REQUIRED", "WATCH_LIST"} else "NONE"


async def build_filtered_cohort(
    db: AsyncSession, clinic_id: str, target_date: date, spec: CohortFilterSpec
) -> List[Dict[str, Any]]:
    rollup_rows = (
        await db.execute(CLINIC_COHORT_ROLLUP_SQL, {"clinic_id": clinic_id, "target_date": target_date})
    ).all()

    triage_rows = (
        await db.execute(
            select(DailyTriageScore).where(
                DailyTriageScore.clinic_id == clinic_id,
                DailyTriageScore.summary_date == target_date,
            )
        )
    ).scalars().all()
    triage_by_pid = {t.patient_id: t for t in triage_rows}

    checkin_rows = (
        await db.execute(
            select(PatientDailyCheckIn).where(
                PatientDailyCheckIn.clinic_id == clinic_id,
                PatientDailyCheckIn.log_date == target_date,
            )
        )
    ).scalars().all()
    chk_by_pid = {c.patient_id: c for c in checkin_rows}

    results: List[Dict[str, Any]] = []
    for r in rollup_rows:
        t = triage_by_pid.get(r.patient_id)
        c = chk_by_pid.get(r.patient_id)

        tier = t.tier if t else ("MISSING_SYNC" if r.wear_time_hours is None else "UNSCORED")
        score = t.priority_score if t else 0
        streak = t.streak_days if t else 0
        call_status = outreach_status(tier, t.call_status if t else None)
        symptoms = c.symptoms if c else []
        lifestyle = c.lifestyle_tags if c else []

        rpm = evaluate_rpm_codes_2026(
            fda_cleared=bool(r.fda_cleared_device),
            tx_days_30d=r.transmitted_days_30d,
            care_minutes_month=r.interactive_minutes_month,
        )

        if spec.tiers and tier not in spec.tiers:
            continue
        if spec.min_priority_score is not None and score < spec.min_priority_score:
            continue
        if spec.min_streak_days is not None and streak < spec.min_streak_days:
            continue
        if spec.min_age is not None and r.age < spec.min_age:
            continue
        if spec.max_age is not None and r.age > spec.max_age:
            continue
        if spec.providers and (not r.provider or r.provider.lower() not in [p.lower() for p in spec.providers]):
            continue
        if spec.cohort_tag and not any(spec.cohort_tag.lower() in tag.lower() for tag in (r.tags or [])):
            continue
        if spec.call_status and call_status != spec.call_status:
            continue
        if spec.min_rhr_bpm is not None and (r.rhr_bpm is None or r.rhr_bpm < spec.min_rhr_bpm):
            continue
        if spec.max_hrv_rmssd_ms is not None and (r.hrv_rmssd_ms is None or r.hrv_rmssd_ms > spec.max_hrv_rmssd_ms):
            continue
        if spec.min_resp_rate_brpm is not None and (r.resp_rate_brpm is None or r.resp_rate_brpm < spec.min_resp_rate_brpm):
            continue
        if spec.max_spo2_pct is not None and (r.spo2_mean_pct is None or r.spo2_mean_pct > spec.max_spo2_pct):
            continue
        if spec.must_have_symptom and not any(spec.must_have_symptom.lower() in s.lower() for s in symptoms):
            continue
        if spec.exclude_lifestyle_tag and any(spec.exclude_lifestyle_tag.lower() in lt.lower() for lt in lifestyle):
            continue
        if spec.min_rpm_tx_days_30d is not None and r.transmitted_days_30d < spec.min_rpm_tx_days_30d:
            continue
        if spec.min_rpm_call_mins is not None and r.interactive_minutes_month < spec.min_rpm_call_mins:
            continue
        if spec.max_rpm_call_mins is not None and r.interactive_minutes_month > spec.max_rpm_call_mins:
            continue

        results.append({
            "patient_id": r.patient_id,
            "full_name": r.full_name,
            "age": r.age,
            "assigned_clinician_id": r.assigned_clinician_id,
            "phone_e164": r.phone_e164,
            "tags": r.tags or [],
            "provider": r.provider,
            "tier": tier,
            "priority_score": score,
            "streak_days": streak,
            "rhr_bpm": r.rhr_bpm,
            "rhr_spark_7d": r.rhr_spark_7d,
            "rhr_avg_7d": round(r.rhr_avg_7d, 1) if r.rhr_avg_7d is not None else None,
            "rhr_mean": round(r.rhr_mean, 1) if r.rhr_mean is not None else None,
            "hrv_rmssd_ms": r.hrv_rmssd_ms,
            "hrv_spark_7d": r.hrv_spark_7d,
            "hrv_avg_7d": round(r.hrv_avg_7d, 1) if r.hrv_avg_7d is not None else None,
            "hrv_mean": round(r.hrv_mean, 1) if r.hrv_mean is not None else None,
            "resp_rate_brpm": r.resp_rate_brpm,
            "resp_mean": round(r.resp_mean, 1) if r.resp_mean is not None else None,
            "spo2_mean_pct": r.spo2_mean_pct,
            "spo2_spark_7d": r.spo2_spark_7d,
            "spo2_mean": round(r.spo2_mean, 1) if r.spo2_mean is not None else None,
            "skin_temp_delta_c": r.skin_temp_delta_c,
            "symptoms": symptoms,
            "lifestyle_tags": lifestyle,
            "checkin_received": c is not None,
            "checkin_note": c.free_text_note if c else None,
            "transmitted_days_30d": r.transmitted_days_30d,
            "device_supply_code": rpm["device_supply_code_eligible"],
            "interactive_minutes_month": r.interactive_minutes_month,
            "care_mgmt_code": rpm["care_mgmt_code_eligible"],
            "call_status": call_status,
            "latest_attempt": r.latest_attempt,
            "headline_summary": t.headline_summary if t else "No triage score today.",
        })

    results.sort(key=lambda item: (
        item[spec.sort_by] is None,
        (-1 if spec.sort_desc else 1) * (item[spec.sort_by] or 0),
        item["patient_id"],
    ))
    return results


# ---------- Core Ingestion, Check-In, Call Log & Triage Endpoints ----------

async def require_patient(db: AsyncSession, patient_id: str, clinic_id: Optional[str] = None):
    statement = select(Patient.id).where(Patient.id == patient_id)
    if not demo_mode():
        statement = statement.where(Patient.clinic_id == configured_clinic())
    if clinic_id is not None:
        statement = statement.where(Patient.clinic_id == clinic_id)
    if await db.scalar(statement) is None:
        raise HTTPException(status_code=404, detail="Patient not found.")


@app.post("/api/v1/daily-ingest")
async def ingest_daily_summary(payload: DailyIngestPayload, db: AsyncSession = Depends(get_db)):
    await require_patient(db, payload.patient_id, payload.clinic_id)
    values = {
        "patient_id": payload.patient_id,
        "clinic_id": payload.clinic_id,
        "summary_date": payload.summary_date,
        "provider": payload.source.provider,
        "device_id": payload.source.device_id,
        "fda_cleared_device": payload.source.fda_cleared_device,
        "wear_time_hours": payload.source.wear_time_hours,
        "last_sync_utc": payload.source.last_sync_utc,
        "rhr_bpm": payload.overnight_physiology.rhr_bpm,
        "hrv_rmssd_ms": payload.overnight_physiology.hrv_rmssd_ms,
        "resp_rate_brpm": payload.overnight_physiology.resp_rate_brpm,
        "spo2_mean_pct": payload.overnight_physiology.spo2_mean_pct,
        "spo2_min_pct": payload.overnight_physiology.spo2_min_pct,
        "skin_temp_delta_c": payload.overnight_physiology.skin_temp_delta_c,
        "total_sleep_minutes": payload.sleep_and_activity.total_sleep_minutes,
        "sleep_efficiency_pct": payload.sleep_and_activity.sleep_efficiency_pct,
        "steps": payload.sleep_and_activity.steps,
        "active_strain_score": payload.sleep_and_activity.active_strain_score,
        "high_exertion_prev_day": payload.sleep_and_activity.high_exertion_prev_day,
    }
    selected = await store_reading(db, values)
    return {"status": "upserted", "selected_for_rounds": selected, "patient_id": payload.patient_id, "summary_date": payload.summary_date}


@app.post("/api/v1/patient/daily-checkin")
async def upsert_patient_daily_checkin(payload: DailyCheckInPayload, db: AsyncSession = Depends(get_db)):
    await require_patient(db, payload.patient_id, payload.clinic_id)
    values = {
        "patient_id": payload.patient_id,
        "clinic_id": payload.clinic_id,
        "log_date": payload.log_date,
        "energy_rating": payload.energy_rating,
        "soreness_rating": payload.soreness_rating,
        "stress_rating": payload.stress_rating,
        "lifestyle_tags": payload.lifestyle_tags,
        "symptoms": payload.symptoms,
        "free_text_note": payload.free_text_note,
        "logged_at_utc": datetime.now(timezone.utc),
    }
    stmt = pg_insert(PatientDailyCheckIn).values(**values)
    stmt = stmt.on_conflict_do_update(
        constraint="uq_patient_checkin_date",
        set_={k: stmt.excluded[k] for k in values if k not in ("patient_id", "log_date")},
    )
    await db.execute(stmt)
    return {"status": "logged", "patient_id": payload.patient_id, "log_date": payload.log_date}


@app.post("/api/v1/outreach/attempts")
async def record_outreach_attempt(payload: OutreachAttemptPayload, db: AsyncSession = Depends(get_db)):
    await require_patient(db, payload.patient_id, payload.clinic_id)
    values = payload.model_dump(exclude={"clinic_id", "attempt_id"})
    values["next_step"] = values["next_step"].strip()
    attempt_id = str(payload.attempt_id)
    stmt = pg_insert(OutreachAttempt).values(id=attempt_id, **values)
    await db.execute(stmt.on_conflict_do_nothing(index_elements=["id"]))
    attempt = await db.get(OutreachAttempt, attempt_id)
    if any(getattr(attempt, key) != value for key, value in values.items()):
        raise HTTPException(status_code=409, detail="This attempt identifier is already in use.")
    return {"status": "attempt_recorded", "attempt_id": attempt.id}


@app.post("/api/v1/calls/log")
async def log_clinician_call(payload: CallLogPayload, db: AsyncSession = Depends(get_db)):
    await require_patient(db, payload.patient_id)
    db.add(
        ClinicalCallLog(
            patient_id=payload.patient_id,
            clinician_id=payload.clinician_id,
            duration_seconds=payload.duration_seconds,
            clinical_notes=payload.clinical_notes,
            called_at_utc=datetime.now(timezone.utc),
        )
    )
    triage_row = (
        await db.execute(
            select(DailyTriageScore).where(
                DailyTriageScore.patient_id == payload.patient_id,
                DailyTriageScore.summary_date == payload.summary_date,
            )
        )
    ).scalar_one_or_none()
    if triage_row:
        triage_row.call_status = "COMPLETED"
    await db.flush()
    return {"status": "call_logged", "duration_seconds": payload.duration_seconds}


@app.post("/api/v1/jobs/run-daily-triage")
async def run_daily_triage_job(
    clinic_id: str = Query(...),
    target_date: date = Query(...),
    db: AsyncSession = Depends(get_db),
):
    return await score_clinic_day(db, clinic_id, target_date)


@app.get("/api/v1/doctor/morning-digest")
async def get_morning_digest(
    clinic_id: str = Query(...),
    target_date: date = Query(...),
    include_watch_list: bool = Query(False),
    db: AsyncSession = Depends(get_db),
):
    cohort_rows = (
        await db.execute(CLINIC_COHORT_ROLLUP_SQL, {"clinic_id": clinic_id, "target_date": target_date})
    ).all()
    cohort_by_pid = {r.patient_id: r for r in cohort_rows}

    triage_rows = (
        await db.execute(
            select(DailyTriageScore)
            .where(DailyTriageScore.clinic_id == clinic_id, DailyTriageScore.summary_date == target_date)
            .order_by(DailyTriageScore.priority_score.desc(), DailyTriageScore.patient_id)
        )
    ).scalars().all()
    triage_by_pid = {t.patient_id: t for t in triage_rows}

    checkins = (
        await db.execute(
            select(PatientDailyCheckIn).where(
                PatientDailyCheckIn.clinic_id == clinic_id,
                PatientDailyCheckIn.log_date == target_date,
            )
        )
    ).scalars().all()
    chk_by_pid = {c.patient_id: c for c in checkins}

    counts = {
        "total_monitored": len(cohort_rows),
        "action_required": 0,
        "watch_list": 0,
        "stable_suppressed": 0,
        "missing_sync": 0,
        "insufficient_data": 0,
        "unscored": 0,
    }

    visible_tiers = {"ACTION_REQUIRED", "WATCH_LIST"} if include_watch_list else {"ACTION_REQUIRED"}
    call_queue = []

    for t in triage_rows:
        if t.patient_id not in cohort_by_pid:
            continue
        if t.tier == "ACTION_REQUIRED":
            counts["action_required"] += 1
        elif t.tier == "WATCH_LIST":
            counts["watch_list"] += 1
        elif t.tier == "STABLE":
            counts["stable_suppressed"] += 1
        elif t.tier == "INSUFFICIENT_DATA":
            counts["insufficient_data"] += 1
        else:
            counts["unscored"] += 1

        if t.tier not in visible_tiers:
            continue

        r = cohort_by_pid.get(t.patient_id)
        c = chk_by_pid.get(t.patient_id)
        if not r:
            continue

        call_queue.append({
            "rank": len(call_queue) + 1,
            "patient": {
                "patient_id": r.patient_id,
                "full_name": r.full_name,
                "age": r.age,
                "phone_e164": r.phone_e164,
                "assigned_clinician_id": r.assigned_clinician_id,
                "tags": r.tags,
            },
            "triage": {
                "priority_score": t.priority_score,
                "tier": t.tier,
                "consecutive_strain_days": t.streak_days,
                "headline_summary": t.headline_summary,
                "triggered_reasons": t.triggered_reasons,
            },
            "patient_daily_inputs": None if not c else {
                "energy_rating": c.energy_rating,
                "soreness_rating": c.soreness_rating,
                "stress_rating": c.stress_rating,
                "symptoms": c.symptoms,
                "lifestyle_tags": c.lifestyle_tags,
                "note": c.free_text_note,
            },
            "biometric_breakdown": {
                "rhr_bpm": {
                    "today": r.rhr_bpm,
                    "avg_7d": round(r.rhr_avg_7d, 1) if r.rhr_avg_7d is not None else None,
                    "baseline_21d_mean": round(r.rhr_mean, 1) if r.rhr_mean is not None else None,
                    "baseline_21d_std": round(r.rhr_std, 2) if r.rhr_std is not None else None,
                    "strain_z": t.metric_z_scores.get("rhr_bpm"),
                    "sparkline_7d": [round(x, 1) if x is not None else None for x in r.rhr_spark_7d],
                },
                "hrv_rmssd_ms": {
                    "today": r.hrv_rmssd_ms,
                    "avg_7d": round(r.hrv_avg_7d, 1) if r.hrv_avg_7d is not None else None,
                    "baseline_21d_mean": round(r.hrv_mean, 1) if r.hrv_mean is not None else None,
                    "baseline_21d_std": round(r.hrv_std, 2) if r.hrv_std is not None else None,
                    "strain_z": t.metric_z_scores.get("hrv_rmssd_ms"),
                    "sparkline_7d": [round(x, 1) if x is not None else None for x in r.hrv_spark_7d],
                },
                "resp_rate_brpm": {
                    "today": r.resp_rate_brpm,
                    "avg_7d": round(r.resp_avg_7d, 1) if r.resp_avg_7d is not None else None,
                    "baseline_21d_mean": round(r.resp_mean, 1) if r.resp_mean is not None else None,
                    "baseline_21d_std": round(r.resp_std, 2) if r.resp_std is not None else None,
                    "strain_z": t.metric_z_scores.get("resp_rate_brpm"),
                    "sparkline_7d": [round(x, 1) if x is not None else None for x in r.resp_spark_7d],
                },
                "spo2_mean_pct": {
                    "today": r.spo2_mean_pct,
                    "baseline_21d_mean": round(r.spo2_mean, 1) if r.spo2_mean is not None else None,
                },
            },
            "call_workflow": {
                "call_status": outreach_status(t.tier, t.call_status),
                "last_contacted_utc": r.last_contacted_utc,
            },
            "rpm_billing_tracker_2026": evaluate_rpm_codes_2026(
                fda_cleared=bool(r.fda_cleared_device),
                tx_days_30d=r.transmitted_days_30d,
                care_minutes_month=r.interactive_minutes_month,
            ),
        })

    for pid, row in cohort_by_pid.items():
        if pid not in triage_by_pid:
            category = "missing_sync" if row.wear_time_hours is None else "unscored"
            counts[category] += 1

    activity = await db.execute(CLINIC_ACTIVITY_SQL, {"clinic_id": clinic_id, "target_date": target_date})
    return {
        "weekly_activity": [dict(row) for row in activity.mappings()],
        "digest_id": f"dig_{target_date.strftime('%Y%m%d')}_{clinic_id}",
        "clinic_id": clinic_id,
        "generated_at_utc": datetime.now(timezone.utc),
        "cohort_counts": counts,
        "prioritized_call_queue": call_queue,
    }


@app.get("/api/v1/doctor/patients/{patient_id}/daily-ledger")
async def get_patient_daily_ledger(
    patient_id: str,
    days: int = Query(30, ge=7, le=365),
    end_date: date = Query(default_factory=date.today),
    db: AsyncSession = Depends(get_db),
):
    start_date = date.fromordinal(end_date.toordinal() - (days - 1))
    await require_patient(db, patient_id)
    patient = await db.get(Patient, patient_id)
    sources_by_day = {}
    readings = await db.scalars(select(SourceReading).where(
        SourceReading.patient_id == patient_id, SourceReading.summary_date.between(start_date, end_date))
        .order_by(SourceReading.summary_date, SourceReading.provider, SourceReading.device_key))
    for reading in readings:
        sources_by_day.setdefault(reading.summary_date, []).append(reading)

    summaries = (
        await db.execute(
            select(DailySummary).where(
                DailySummary.patient_id == patient_id,
                DailySummary.summary_date.between(start_date, end_date),
            )
        )
    ).scalars().all()

    scores = (
        await db.execute(
            select(DailyTriageScore).where(
                DailyTriageScore.patient_id == patient_id,
                DailyTriageScore.summary_date.between(start_date, end_date),
            )
        )
    ).scalars().all()

    checkins = (
        await db.execute(
            select(PatientDailyCheckIn).where(
                PatientDailyCheckIn.patient_id == patient_id,
                PatientDailyCheckIn.log_date.between(start_date, end_date),
            )
        )
    ).scalars().all()

    sum_by_d = {s.summary_date: s for s in summaries}
    score_by_d = {t.summary_date: t for t in scores}
    chk_by_d = {c.log_date: c for c in checkins}

    daily_rows = []
    for d in sorted(set(sum_by_d) | set(score_by_d) | set(chk_by_d), reverse=True):
        s = sum_by_d.get(d)
        t = score_by_d.get(d)
        c = chk_by_d.get(d)
        daily_rows.append({
            "date": d.isoformat(),
            "triage": {
                "priority_score": t.priority_score if t and t.tier not in DATA_GAP_TIERS else None,
                "tier": t.tier if t else ("UNSCORED" if s else "MISSING_SYNC"),
                "headline": t.headline_summary if t else None,
            },
            "source_readings": [{
                "provider": reading.provider,
                "selected_for_rounds": bool(s and s.provider == reading.provider and (s.device_id or "") == reading.device_key),
                "observed_at": reading.observed_at, "measurements": reading.measured,
            } for reading in sources_by_day.get(d, [])],
            "wearable_inputs": None if not s else {
                "provider": s.provider,
                "wear_time_hours": s.wear_time_hours,
                "rhr_bpm": s.rhr_bpm,
                "hrv_rmssd_ms": s.hrv_rmssd_ms,
                "resp_rate_brpm": s.resp_rate_brpm,
                "spo2_mean_pct": s.spo2_mean_pct,
                "skin_temp_delta_c": s.skin_temp_delta_c,
                "sleep_minutes": s.total_sleep_minutes,
                "sleep_efficiency_pct": s.sleep_efficiency_pct,
                "steps": s.steps,
                "strain": s.active_strain_score,
            },
            "patient_subjective_inputs": None if not c else {
                "energy_rating": c.energy_rating,
                "soreness_rating": c.soreness_rating,
                "stress_rating": c.stress_rating,
                "lifestyle_tags": c.lifestyle_tags,
                "symptoms": c.symptoms,
                "note": c.free_text_note,
            },
        })

    return {
        "patient": {
            "id": patient.id,
            "full_name": patient.full_name,
            "age": patient.age,
            "phone_e164": patient.phone_e164,
            "tags": patient.tags,
        },
        "window_days": days,
        "total_logged_days": len(daily_rows),
        "daily_ledger": daily_rows,
    }


# ---------- AI Agent Cohort Search, File Export & Summary Endpoints ----------

@app.get("/api/v1/doctor/preferences/{clinician_id}")
async def get_clinician_preferences(
    clinician_id: str, clinic_id: str, db: AsyncSession = Depends(get_db),
):
    pref = await db.scalar(select(ClinicianPreference).where(
        ClinicianPreference.clinician_id == clinician_id,
        ClinicianPreference.clinic_id == clinic_id,
    ))
    return {
        "preferred_summary_style": pref.preferred_summary_style if pref else "soap",
        "export_columns": pref.export_columns if pref else None,
    }


@app.put("/api/v1/doctor/preferences/{clinician_id}")
async def upsert_clinician_preferences(
    clinician_id: str, payload: PreferenceUpdatePayload, db: AsyncSession = Depends(get_db)
):
    valid_cols = [c for c in (payload.export_columns or []) if c in ALLOWED_EXPORT_COLUMNS]
    values: Dict[str, Any] = {
        "clinician_id": clinician_id,
        "clinic_id": payload.clinic_id,
        "preferred_summary_style": payload.preferred_summary_style,
    }
    if valid_cols:
        values["export_columns"] = valid_cols
    if payload.saved_filters is not None:
        values["saved_filters"] = payload.saved_filters

    stmt = pg_insert(ClinicianPreference).values(**values)
    stmt = stmt.on_conflict_do_update(
        index_elements=["clinician_id"],
        set_={k: stmt.excluded[k] for k in values if k != "clinician_id"},
    )
    await db.execute(stmt)
    return {"status": "saved", "clinician_id": clinician_id, "preferences": values}


def format_export_cell(value: Any, *, csv_safe: bool = False) -> Any:
    if isinstance(value, list):
        value = ", ".join(value)
    if csv_safe and isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


@app.post("/api/v1/doctor/cohort-search")
async def search_or_export_cohort(
    req: CohortSearchRequest,
    export_format: Literal["json", "csv", "xlsx"] = Query("json"),
    db: AsyncSession = Depends(get_db),
):
    active_spec = req.filters or CohortFilterSpec()
    if req.natural_language_query and req.natural_language_query.strip():
        try:
            nl_spec = await parse_nl_cohort_query(req.natural_language_query, req.target_date)
            if (not nl_spec.model_dump(exclude_defaults=True)
                    and req.natural_language_query.strip().casefold() not in {"all", "all patients", "show all patients"}):
                raise HTTPException(status_code=422, detail="No supported filters were recognized. Try a priority tier, patient age, or drift duration.")
            merged = {
                **nl_spec.model_dump(exclude_none=True),
                **(req.filters.model_dump(exclude_none=True, exclude_unset=True) if req.filters else {}),
            }
            active_spec = CohortFilterSpec.model_validate(merged)
        except ValidationError as exc:
            raise HTTPException(
                status_code=422, detail="The search phrase produced a filter outside the supported range.",
            ) from exc

    rows = await build_filtered_cohort(db, req.clinic_id, req.target_date, active_spec)
    if req.patient_ids is not None:
        by_id = {row["patient_id"]: row for row in rows}
        rows = [by_id[pid] for pid in dict.fromkeys(req.patient_ids) if pid in by_id]

    selected_cols = [c for c in (req.custom_columns or []) if c in ALLOWED_EXPORT_COLUMNS]
    if not selected_cols and req.clinician_id:
        pref = (
            await db.execute(
                select(ClinicianPreference).where(ClinicianPreference.clinician_id == req.clinician_id, ClinicianPreference.clinic_id == req.clinic_id)
            )
        ).scalar_one_or_none()
        if pref and pref.export_columns:
            selected_cols = [c for c in pref.export_columns if c in ALLOWED_EXPORT_COLUMNS]
    if not selected_cols:
        selected_cols = list(ALLOWED_EXPORT_COLUMNS.keys())

    if export_format == "json":
        return {
            "target_date": req.target_date,
            "applied_filters": active_spec.model_dump(exclude_none=True),
            "matched_count": len(rows),
            "columns": selected_cols,
            "patients": rows,
        }

    # A placeholder zero stored for an unscorable day is not a measured priority.
    for row in rows:
        if row["tier"] in DATA_GAP_TIERS:
            row["priority_score"] = None

    filename_base = f"herald_health_cohort_{req.clinic_id}_{req.target_date.isoformat()}"

    if export_format == "csv":
        buffer = io.StringIO()
        buffer.write("\ufeff")
        writer = csv.writer(buffer)
        writer.writerow([ALLOWED_EXPORT_COLUMNS[c] for c in selected_cols])
        for row in rows:
            writer.writerow([
                format_export_cell(row.get(c), csv_safe=True)
                for c in selected_cols
            ])
        buffer.seek(0)
        return StreamingResponse(
            iter([buffer.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename_base}.csv"'},
        )

    wb = Workbook()
    ws = wb.active
    ws.title = f"Triage {req.target_date.isoformat()}"
    header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)

    headers = [ALLOWED_EXPORT_COLUMNS[c] for c in selected_cols]
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = header_fill
        cell.font = header_font
        ws.column_dimensions[cell.column_letter].width = 20

    for row in rows:
        ws.append([format_export_cell(row.get(c)) for c in selected_cols])
        for cell in ws[ws.max_row]:
            if isinstance(cell.value, str):
                cell.data_type = "s"

    xlsx_stream = io.BytesIO()
    wb.save(xlsx_stream)
    xlsx_stream.seek(0)
    return StreamingResponse(
        xlsx_stream,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename_base}.xlsx"'},
    )


class ClinicalAgentRequest(BaseModel):
    clinic_id: str = Field(min_length=1, max_length=64)
    target_date: date
    question: str = Field(min_length=1, max_length=2000)


DATA_GAP_TIERS = {"MISSING_SYNC", "UNSCORED", "INSUFFICIENT_DATA"}


def agent_patient_record(patient):
    record = {key: value for key, value in patient.items() if key != "phone_e164"}
    if patient["tier"] in DATA_GAP_TIERS:
        record["priority_score"] = None
    return record


async def execute_clinical_action(db, clinic_id, target_date, function, values):
    try:
        if function == "search_cohort":
            arguments = SearchArguments.model_validate(values)
            filters = json.loads(arguments.filters_json)
            if not isinstance(filters, dict) or set(filters) - CohortFilterSpec.model_fields.keys():
                return {"error": "Use supported cohort filter fields."}
            patients = await build_filtered_cohort(
                db, clinic_id, target_date, CohortFilterSpec.model_validate(filters),
            )
            if arguments.patient_name:
                name = arguments.patient_name.strip().casefold()
                patients = [
                    patient for patient in patients
                    if name in {patient["full_name"].casefold(), patient["patient_id"].casefold()}
                ]
            return {
                "report_date": target_date.isoformat(),
                "matched_count": len(patients),
                "patients": [agent_patient_record(patient) for patient in patients[:20]],
                "truncated": len(patients) > 20,
            }
        arguments = (HistoryArguments if function == "get_patient_history" else RecordArguments).model_validate(values)
        await require_patient(db, arguments.patient_id, clinic_id)
        if function == "get_patient_history":
            history = await get_patient_daily_ledger(
                arguments.patient_id, days=arguments.days, end_date=target_date, db=db,
            )
            for entry in history["daily_ledger"]:
                entry.pop("source_readings", None)
            history["patient"].pop("phone_e164", None)
            return history
        patients = await build_filtered_cohort(db, clinic_id, target_date, CohortFilterSpec())
        patient = next((row for row in patients if row["patient_id"] == arguments.patient_id), None)
        return {"report_date": target_date.isoformat(), "patient": agent_patient_record(patient)} if patient else {"error": "Active patient not found in this clinic."}
    except (ValidationError, ValueError, TypeError):
        return {"error": "Invalid tool arguments. Check the function's parameter schema."}
    except HTTPException:
        return {"error": "Patient not found in this clinic."}


async def local_agent_preview(db, clinic_id, target_date, question):
    patients = await build_filtered_cohort(db, clinic_id, target_date, CohortFilterSpec())
    normalized = question.casefold()
    matches = [
        row for row in patients
        if any(re.search(rf"(?<!\w){re.escape(value.casefold())}(?!\w)", normalized)
               for value in (row["full_name"], row["patient_id"]))
    ]
    if len(matches) > 1:
        return {"mode": "local", "actions_used": [], "answer": "Please specify one patient by their exact ID."}
    patient = matches[0] if matches else None
    if patient:
        answer = _offline_format_summary({"summary_date": target_date.isoformat(), "patient": patient}, "soap")
    else:
        spec = _offline_parse_nl_query(question)
        if not spec.model_dump(exclude_defaults=True):
            return {
                "mode": "local", "actions_used": [],
                "answer": "Local preview supports full patient names, action required, watch list, age over a number, and drift days. Connect Amazon Bedrock for broader questions.",
            }
        result = await build_filtered_cohort(db, clinic_id, target_date, spec)
        answer = f"{len(result)} matching patients for {target_date.isoformat()}.\n\n" + "\n".join(
            f"- {row['full_name']} ({row['patient_id']}): {row['tier']}, "
            + ("priority unavailable." if row["tier"] in DATA_GAP_TIERS else f"priority {row['priority_score']}/100.")
            for row in result[:20]
        )
    return {"answer": answer, "mode": "local", "actions_used": ["local_patient_lookup" if patient else "local_cohort_search"]}


@app.post("/api/v1/agent/chat")
async def clinical_agent_chat(payload: ClinicalAgentRequest, db: AsyncSession = Depends(get_db)):
    question = payload.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="Enter a question.")
    # This demo workspace uses a single configured clinic for the assistant.
    if payload.clinic_id != os.getenv("WINSLOW_CLINIC_ID", "clinic_sj_sports_med"):
        raise HTTPException(status_code=404, detail="Clinic not found in this workspace.")
    config = assistant_configuration()
    if not config["configured"]:
        return await local_agent_preview(db, payload.clinic_id, payload.target_date, question)

    async def execute(function, values):
        return await execute_clinical_action(db, payload.clinic_id, payload.target_date, function, values)

    try:
        if config["mode"] == DIRECT_MODE:
            return await run_bedrock_assistant(question, payload.target_date, execute, config)
        return await run_managed_agent(question, payload.clinic_id, payload.target_date, execute)
    except AgentUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@app.post("/api/v1/agent/summarize-patient/{patient_id}")
async def summarize_patient_for_doctor(
    patient_id: str,
    clinic_id: str = Query(...),
    target_date: date = Query(...),
    clinician_id: Optional[str] = Query(None),
    style_override: Optional[Literal["soap", "bullets"]] = Query(None),
    force_refresh: bool = Query(False),
    require_model: bool = False,
    db: AsyncSession = Depends(get_db),
):
    style = style_override
    if not style and clinician_id:
        pref = (
            await db.execute(
                select(ClinicianPreference).where(ClinicianPreference.clinician_id == clinician_id, ClinicianPreference.clinic_id == clinic_id)
            )
        ).scalar_one_or_none()
        if pref:
            style = pref.preferred_summary_style  # type: ignore[assignment]
    style = style or "soap"

    triage_row = (
        await db.execute(
            select(DailyTriageScore).where(
                DailyTriageScore.patient_id == patient_id,
                DailyTriageScore.clinic_id == clinic_id,
                DailyTriageScore.summary_date == target_date,
            )
        )
    ).scalar_one_or_none()

    cohort_matches = await build_filtered_cohort(db, clinic_id, target_date, CohortFilterSpec())
    patient_record = next((p for p in cohort_matches if p["patient_id"] == patient_id), None)
    if not patient_record:
        raise HTTPException(status_code=404, detail="Patient not found in clinic cohort.")

    patient_context = {
        "summary_date": target_date.isoformat(),
        "patient": agent_patient_record(patient_record),
        "triggered_reasons": triage_row.triggered_reasons if triage_row else [],
        "metric_z_scores": triage_row.metric_z_scores if triage_row else {},
    }

    context_hash = hashlib.sha256(
        json.dumps({"context": patient_context, "agent": agent_cache_identity(), "require_model": require_model}, sort_keys=True, default=str).encode()
    ).hexdigest()
    cache = dict(triage_row.cached_ai_summaries or {}) if triage_row else {}
    cached = cache.get(style)
    if not force_refresh and isinstance(cached, dict) and cached.get("context_hash") == context_hash:
        return {"patient_id": patient_id, "style": style, "cached": True, "summary_markdown": cached["summary_markdown"]}

    if agent_configuration()["configured"]:
        async def execute(function, values):
            return await execute_clinical_action(db, clinic_id, target_date, function, values)
        try:
            result = await run_managed_agent(
                f"Summarize patient {patient_id}. Format: {style}. Include today's values and their 21-day baselines.",
                clinic_id, target_date, execute,
            )
            summary_md = result["answer"]
        except AgentUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    else:
        try:
            summary_md = await generate_patient_clinical_summary(patient_context, style=style, require_model=require_model)
        except RuntimeError as error:
            raise HTTPException(503, "Bedrock summary generation failed; no AI summary was cached.") from error
    if triage_row:
        cache[style] = {"context_hash": context_hash, "summary_markdown": summary_md}
        triage_row.cached_ai_summaries = cache

    return {"patient_id": patient_id, "style": style, "cached": False, "summary_markdown": summary_md}

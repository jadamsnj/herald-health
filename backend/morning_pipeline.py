"""Retryable clinic-day orchestration and a local timezone-aware clock."""
import asyncio
import os
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from wearable_history import import_history
from source_monitoring import source_rows
from device_registry import connection_rows
from monitoring_readiness import readiness_rows
from daily_scoring import score_clinic_day
from delivery import dispatch, enabled as delivery_enabled, enqueue
from models import DailyTriageScore, DeliveryOutbox, PipelineRun, Patient, DeviceConnection, RoundsSourcePreference, WearableHistoryRequest, SessionLocal, WearableEnrollment, get_db
from wearables_bridge import Enrollment, reconcile
from worklist_delivery import notify_worklist_ready
from bp_alerts import evaluate_trends
from visit_prep import fhir_configured, pull_schedule
from workspace_auth import clinic_id, demo_mode, public_url, require_operator

router = APIRouter(tags=["Daily operations"])


class PipelineRequest(BaseModel):
    target_date: date | None = None
    phase: Literal["prepare", "digest", "catchup"] = "prepare"


def local_today():
    return datetime.now(ZoneInfo(os.getenv("WINSLOW_TIMEZONE", "America/New_York"))).date()


async def run_pipeline(db, target_date, phase):
    clinic = clinic_id()
    key = f"{clinic}:{target_date}:{phase}"
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 2))"), {"key": key})
    previous = await db.get(PipelineRun, key)
    if previous and previous.result.get("status") == "completed":
        return dict(previous.result, repeated=True)
    failures, synced = [], 0
    updated_days = {target_date}
    enrollments = (await db.execute(select(WearableEnrollment).where(WearableEnrollment.clinic_id == clinic, WearableEnrollment.revoked_at.is_(None), WearableEnrollment.user_id.is_not(None)))).scalars().all()
    for enrollment in enrollments:
        try:
            async with db.begin_nested():
                days = await reconcile(db, Enrollment(patient_id=enrollment.patient_id, clinic_id=clinic), enrollment.user_id, target_date - timedelta(days=1), target_date, rescore=False)
                updated_days.update(date.fromisoformat(d) for d in days)
            synced += int(bool(days))
        except HTTPException as error:
            failures.append({"patient_id": enrollment.patient_id, "stage": "wearables", "code": error.status_code})
    pending = (await db.scalars(select(WearableHistoryRequest).join(Patient).where(
        Patient.clinic_id == clinic, Patient.is_active.is_(True),
        WearableHistoryRequest.status == "pending").order_by(WearableHistoryRequest.through_day))).all()
    for record in pending:
        try:
            async with db.begin_nested():
                result = await import_history(db, record.patient_id, clinic, record.through_day)
            if result["status"] == "pending":
                failures.append({"patient_id": record.patient_id, "stage": "history", "code": 503})
        except HTTPException as error:
            failures.append({"patient_id": record.patient_id, "stage": "history", "code": error.status_code})
    for changed_day in sorted(updated_days):
        scored = await score_clinic_day(db, clinic, changed_day)
        if changed_day == target_date:
            scoring = scored
    bp_trends = await evaluate_trends(db, clinic, target_date) if phase == "prepare" else None
    rule_alerts = None
    if phase == "prepare":
        from care_management import evaluate_rules
        rule_alerts = await evaluate_rules(db, clinic, target_date)
    schedule = None
    if phase == "prepare" and fhir_configured():
        try:
            async with db.begin_nested():
                schedule = await pull_schedule(db, clinic, target_date, days=2)
        except Exception as error:  # EHR outages must not block the worklist
            failures.append({"stage": "schedule", "code": type(error).__name__})
    labs = None
    if phase == "prepare" and fhir_configured():
        try:
            from labs import pull_labs
            async with db.begin_nested():
                labs = await pull_labs(db, clinic, since_days=30)
        except Exception as error:  # EHR outages must not block the worklist
            failures.append({"stage": "labs", "code": type(error).__name__})
    agent = None
    if phase == "prepare":
        from clinician_agent import morning_run
        try:
            async with db.begin_nested():
                agent = await morning_run(db, clinic)
        except Exception as error:  # the agent must never block the worklist
            failures.append({"stage": "agent", "code": type(error).__name__})
    calendars = None
    if phase == "prepare":
        from calendar_feeds import sync_clinic_calendars
        calendars = await sync_clinic_calendars(db, clinic, target_date, days=2)
        failures.extend({"stage": "calendar", "calendar_id": f["calendar_id"]} for f in calendars["failed"])
    summaries = 0
    # Run after reconciliation, so summaries use current measurements and patient check-ins.
    if os.getenv("WINSLOW_PREGENERATE_SUMMARIES") == "true":
        from main import summarize_patient_for_doctor
        from bedrock_agent import model_credentials_configured
        from managed_agent import agent_configuration
        if not ((model_credentials_configured() and os.getenv("BEDROCK_SUMMARY_MODEL_ID")) or agent_configuration().get("configured")):
            failures.append({"stage": "summaries", "code": "MODEL_NOT_CONFIGURED"})
        else:
            ids = (await db.scalars(select(DailyTriageScore.patient_id).where(DailyTriageScore.clinic_id == clinic, DailyTriageScore.summary_date == target_date, DailyTriageScore.tier == "ACTION_REQUIRED"))).all()
            for patient_id in ids:
                try:
                    async with db.begin_nested():
                        await summarize_patient_for_doctor(patient_id=patient_id, clinic_id=clinic, target_date=target_date, clinician_id=os.getenv("WINSLOW_CLINICIAN_ID", "dr_patel_01"), style_override="soap", force_refresh=False, require_model=True, db=db)
                    summaries += 1
                except (HTTPException, RuntimeError):
                    failures.append({"patient_id": patient_id, "stage": "summaries", "code": "GENERATION_FAILED"})
    deliveries = 0
    notifications = 0
    if phase in {"digest", "catchup"}:
        sent = await notify_worklist_ready(db, clinic, target_date)
        notifications = sent["web"]
        deliveries = sent["email"] + sent["sms"]
        failures.extend(f for f in sent["failures"] if f.get("code") != "DISABLED")
        from care_management import notify_due_tasks
        await notify_due_tasks(db, clinic, target_date)
    result = {"status": "partial" if failures else "completed", "date": target_date.isoformat(), "phase": phase,
              "wearable_patients_synced": synced, "summaries_prepared": summaries, "deliveries_queued": deliveries, "notifications_created": notifications, "bp_trends": bp_trends, "rule_alerts": rule_alerts, "schedule": schedule, "calendars": calendars, "labs": labs, "agent": agent,
              "delivery_enabled": delivery_enabled(), "failures": failures, **scoring}
    # JSONB stores dates as strings, not native dates.
    result["summary_date"] = target_date.isoformat()
    stmt = insert(PipelineRun).values(id=key, clinic_id=clinic, target_date=target_date, phase=phase, result=result, finished_at=datetime.now(timezone.utc))
    await db.execute(stmt.on_conflict_do_update(index_elements=["id"], set_={"result": stmt.excluded.result, "finished_at": stmt.excluded.finished_at}))
    return result


@router.post("/api/v1/jobs/run-daily-pipeline")
async def job(payload: PipelineRequest, db: AsyncSession = Depends(get_db)):
    result = await run_pipeline(db, payload.target_date or local_today(), payload.phase)
    # Preserve partial progress and idempotency records while signaling upstream retry.
    from fastapi.responses import JSONResponse
    return JSONResponse(result, status_code=503 if result["status"] == "partial" else 200)


async def dispatch_all():
    """Email/text outbox plus browser push for new in-app notifications."""
    from web_push import dispatch_web_push
    result = await dispatch()
    return {**result, "web_push": await dispatch_web_push()}


@router.post("/api/v1/jobs/dispatch-deliveries")
async def dispatch_job():
    return await dispatch_all()


class PreferredProvider(BaseModel):
    patient_id: str
    provider: str


@router.post("/api/v1/operations/preferred-provider")
async def set_preferred_provider(payload: PreferredProvider, request: Request,
                                 db: AsyncSession = Depends(get_db, scope="function")):
    require_operator(request)
    source = await db.scalar(select(DeviceConnection).join(Patient)
        .join(WearableEnrollment, WearableEnrollment.patient_id == Patient.id)
        .where(Patient.clinic_id == clinic_id(), Patient.is_active.is_(True),
               WearableEnrollment.revoked_at.is_(None), DeviceConnection.patient_id == payload.patient_id,
               DeviceConnection.status == "active", DeviceConnection.provider == payload.provider))
    if not source:
        raise HTTPException(404, "This clinic has no verified active connection for that patient and provider.")
    start = local_today() + timedelta(days=1)
    stmt = insert(RoundsSourcePreference).values(patient_id=source.patient_id, from_day=start, provider="ow:" + source.provider)
    await db.execute(stmt.on_conflict_do_update(index_elements=["patient_id", "from_day"],
                     set_={"provider": stmt.excluded.provider}))
    return {"provider": source.provider, "effective": start}


@router.get("/api/v1/operations")
async def operations(request: Request, db: AsyncSession = Depends(get_db)):
    require_operator(request)
    runs = (await db.scalars(select(PipelineRun).where(PipelineRun.clinic_id == clinic_id()).order_by(PipelineRun.finished_at.desc()).limit(6))).all()
    outbox = (await db.execute(select(DeliveryOutbox.status, func.count()).group_by(DeliveryOutbox.status))).all()
    clinic = clinic_id()
    today = local_today()
    demo_day = os.getenv("WINSLOW_DEMO_DATE", "2026-12-01") if demo_mode() else ""
    report_day = date.fromisoformat(demo_day) if demo_day else today
    patients = (await db.scalars(select(Patient).where(
        Patient.clinic_id == clinic, Patient.is_active.is_(True)).order_by(Patient.full_name))).all()
    connections = await connection_rows(db, clinic, today)
    readiness = await readiness_rows(db, clinic, patients, connections, report_day, datetime.now(timezone.utc))
    return {"auth_mode": "demo" if demo_mode() else "cognito", "timezone": os.getenv("WINSLOW_TIMEZONE", "America/New_York"),
            "scheduler_enabled": os.getenv("WINSLOW_SCHEDULER_ENABLED") == "true", "delivery_enabled": delivery_enabled(),
            "wearable_api_configured": bool(os.getenv("OPEN_WEARABLES_URL") and os.getenv("OPEN_WEARABLES_API_KEY")),
            "connections": connections, "source_monitoring_date": today,
            "source_monitoring": await source_rows(db, clinic, today, connections), "readiness": readiness, "readiness_date": report_day,
            "enrolled_patients": await db.scalar(select(func.count()).select_from(WearableEnrollment).where(WearableEnrollment.clinic_id == clinic_id(), WearableEnrollment.revoked_at.is_(None))),
            "schedule": ["06:30 · Prepare", "07:00 · Morning digest", "08:30 · Catch-up"],
            "runs": [{"finished_at": r.finished_at, **r.result} for r in runs], "outbox": dict(outbox), "sms_configured": delivery_enabled() and bool(os.getenv("TELNYX_API_KEY") and os.getenv("TELNYX_FROM")),
            "patients": [{"id": p.id, "name": p.full_name} for p in patients]}


async def scheduled(phase):
    async with SessionLocal.begin() as db:
        await run_pipeline(db, local_today(), phase)
    await dispatch_all()


@asynccontextmanager
async def lifespan(app):
    if os.getenv("WINSLOW_AUTH_MODE", "demo") not in {"demo", "cognito"}:
        raise RuntimeError("WINSLOW_AUTH_MODE must be demo or cognito")
    if not demo_mode():
        required = ("COGNITO_ISSUER", "COGNITO_CLIENT_ID", "COGNITO_DOMAIN", "WINSLOW_SESSION_SECRET", "WINSLOW_CONSENT_FILE", "WINSLOW_PUBLIC_URL", "WINSLOW_CLINIC_ID")
        if any(not os.getenv(key) for key in required):
            raise RuntimeError("Production clinician access and consent configuration is incomplete")
        public_url()
    from hipaa import enforce_on_startup
    enforce_on_startup()
    scheduler = None
    if os.getenv("WINSLOW_SCHEDULER_ENABLED") == "true":
        scheduler = AsyncIOScheduler(timezone=ZoneInfo(os.getenv("WINSLOW_TIMEZONE", "America/New_York")))
        for phase, hour, minute in (("prepare", 6, 30), ("digest", 7, 0), ("catchup", 8, 30)):
            scheduler.add_job(scheduled, "cron", args=[phase], hour=hour, minute=minute, id=phase, coalesce=True, max_instances=1, misfire_grace_time=3600)
        scheduler.add_job(dispatch_all, "interval", seconds=30, id="outbox", coalesce=True, max_instances=1)
        from dexcom import configured as dexcom_configured, scheduled_sync as dexcom_sync
        if os.getenv("LAB_FEED_BUCKET"):
            from lab_feeds import scheduled_poll
            scheduler.add_job(scheduled_poll, "interval", minutes=15, id="lab-feeds", coalesce=True, max_instances=1)
        if dexcom_configured():
            scheduler.add_job(dexcom_sync, "interval", minutes=60, id="dexcom", coalesce=True, max_instances=1)
        scheduler.start()
    yield
    if scheduler:
        scheduler.shutdown(wait=False)

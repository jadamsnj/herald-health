"""Real-device test checks: for one test patient, each step of the path from invitation to the clinician's
worklist, with what Herald has actually received. Nothing here is inferred from a permission or a local
pairing alone: a step passes only when the server holds the record that proves it.

Staff: GET /api/v1/doctor/patients/{id}/device-check (the /device-test page polls it).
Phone: GET /api/v1/mobile/status with the Companion token, so the app can show "the clinic received it"."""
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from mobile_companion_ingest import require_mobile_device
from models import (DailySummary, DailyTriageScore, DeviceConnection, MobileDeviceToken, MobilePairing, Patient,
                    PatientInvitation, SpotObservation, WearableEnrollment, get_db)
from preventive_metrics import _zone, bp_goal_for, daily_series, preventive_summary
from workspace_auth import require_operator

router = APIRouter(tags=["Device test"])
SOURCES = {
    "apple": {"label": "Apple Watch (Apple Health on the iPhone)", "summary_providers": ("apple", "ow:apple", "apple_health", "healthkit")},
    "whoop": {"label": "WHOOP", "summary_providers": ("whoop", "ow:whoop")},
    "cuff": {"label": "Bluetooth blood pressure cuff", "summary_providers": ()},
}


def _iso(value) -> Optional[str]:
    return value.isoformat() if value else None


def _step(key, label, status, detail, at=None, fix=None):
    return {"key": key, "label": label, "status": status, "detail": detail, "at": _iso(at), "fix": fix}


async def check(db, patient: Patient, sources: List[str]) -> Dict[str, Any]:
    now, today = datetime.now(timezone.utc), datetime.now(_zone()).date()
    steps = []
    invite = await db.scalar(select(PatientInvitation).where(PatientInvitation.patient_id == patient.id)
                             .order_by(PatientInvitation.expires_at.desc()).limit(1))
    steps.append(_step("invite", "Invitation sent and opened",
                       "pass" if invite and invite.used_at else "waiting" if invite else "todo",
                       "Opened" if invite and invite.used_at else "Sent, not opened yet" if invite else "No invitation yet",
                       invite.used_at if invite else None,
                       None if invite else "On the patient's chart, send the invitation (text or copy the link)."))
    consent = await db.scalar(select(WearableEnrollment).where(WearableEnrollment.patient_id == patient.id))
    steps.append(_step("consent", "Consent to share accepted",
                       "pass" if consent and not consent.revoked_at else "fail" if consent else "todo",
                       f"Version {consent.consent_version}" if consent and not consent.revoked_at
                       else "Sharing was stopped" if consent else "Waiting for the patient to accept in the invitation",
                       consent.consented_at if consent else None))
    for source in sources:
        meta = SOURCES[source]
        if source == "apple":
            pairing = await db.scalar(select(MobilePairing).where(MobilePairing.patient_id == patient.id, MobilePairing.provider == "apple"))
            token = await db.scalar(select(MobileDeviceToken).where(MobileDeviceToken.patient_id == patient.id,
                                                                    MobileDeviceToken.provider == "apple",
                                                                    MobileDeviceToken.revoked_at.is_(None)).limit(1))
            steps.append(_step("apple_pair", "iPhone paired with the Companion app",
                               "pass" if token else "waiting" if pairing else "todo",
                               "Companion holds a device token" if token else "Pairing code issued, not used yet" if pairing
                               else "No pairing code yet",
                               fix=None if token else "In the invitation choose Connect Apple Health, then enter the code in the Companion app."))
        if source == "whoop":
            conn = await db.scalar(select(DeviceConnection).where(DeviceConnection.patient_id == patient.id, DeviceConnection.provider == "whoop"))
            steps.append(_step("whoop_connect", "WHOOP account connected",
                               "pass" if conn and conn.status == "active" else "waiting" if conn and conn.status == "pending"
                               else "fail" if conn else "todo",
                               f"Status: {conn.status}" if conn else "Not connected",
                               conn.checked_at if conn else None,
                               None if conn and conn.status == "active" else "In the invitation choose Connect WHOOP and sign in to WHOOP."))
        if meta["summary_providers"]:
            first, last, days = (await db.execute(select(func.min(DailySummary.last_sync_utc), func.max(DailySummary.last_sync_utc),
                                                         func.count()).where(
                DailySummary.patient_id == patient.id, DailySummary.provider.in_(meta["summary_providers"])))).one()
            steps.append(_step(f"{source}_data", f"{meta['label']}: first data received",
                               "pass" if days else "waiting",
                               f"{days} day{'s' if days != 1 else ''} received, latest sync {last.astimezone(_zone()):%b %-d %-I:%M %p}" if days
                               else "Nothing received yet. Wearable data can take up to an hour after the first sync.",
                               first, None if days else ("Open the WHOOP app so the band syncs, then press Check again." if source == "whoop"
                                                         else "Open Herald Companion once, keep the phone unlocked on Wi-Fi, then press Check again.")))
        if source == "cuff":
            obs = (await db.scalars(select(SpotObservation).where(
                SpotObservation.patient_id == patient.id, SpotObservation.origin == "companion",
                SpotObservation.observation["kind"].astext == "blood_pressure").order_by(SpotObservation.measured_at.desc()).limit(50))).all()
            cuff = [o for o in obs if (o.observation.get("source") or {}).get("provider") == "winslow_ble_cuff"]
            steps.append(_step("cuff_data", "Bluetooth cuff reading received",
                               "pass" if cuff else "waiting",
                               f"{len(cuff)} reading{'s' if len(cuff) != 1 else ''}, latest {cuff[0].observation.get('systolic')}/"
                               f"{cuff[0].observation.get('diastolic')}" if cuff else "No cuff reading yet",
                               cuff[0].measured_at if cuff else None,
                               None if cuff else "Take a reading, then tap Sync blood pressure cuff in the Companion app within a minute."))
    scored = await db.scalar(select(DailyTriageScore).where(DailyTriageScore.patient_id == patient.id)
                             .order_by(DailyTriageScore.summary_date.desc()).limit(1))
    steps.append(_step("scored", "Scored for the 7 AM worklist",
                       "pass" if scored and scored.summary_date >= today - timedelta(days=1) else "waiting",
                       f"{scored.tier.replace('_', ' ').title()} on {scored.summary_date:%b %-d}: {scored.headline_summary}" if scored
                       else "Not scored yet. Scoring runs at 6:30 AM, or press Run scoring now.",
                       scored.computed_at_utc if scored else None))
    series = (await daily_series(db, patient.clinic_id, [patient.id], today - timedelta(days=30), today)).get(patient.id, {})
    goal = (await bp_goal_for(db, patient.clinic_id, [patient]))[patient.id]
    summary = preventive_summary(series, today, target=goal)
    has_data = any(series.get(m) for m in ("systolic", "resting_hr", "hrv", "sleep_minutes", "steps"))
    steps.append(_step("roster", "Visible to the care team (Patients and chart)",
                       "pass" if has_data else "waiting",
                       (f"Next step shown: {summary['next_action']}" if summary.get("next_action") else "On the roster with no action needed today")
                       if has_data else "No readings in the last 30 days yet"))
    done = sum(1 for s in steps if s["status"] == "pass")
    return {"patient_id": patient.id, "name": patient.full_name, "checked_at": now.isoformat(), "sources": sources,
            "steps": steps, "passed": done, "total": len(steps), "all_passed": done == len(steps)}


@router.get("/api/v1/doctor/patients/{patient_id}/device-check")
async def device_check(patient_id: str, request: Request, sources: str = "apple,whoop,cuff", db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    chosen = [s for s in sources.split(",") if s in SOURCES]
    if not chosen:
        raise HTTPException(422, "Choose apple, whoop or cuff.")
    patient = await db.scalar(select(Patient).where(Patient.id == patient_id, Patient.clinic_id == staff["clinic_id"]))
    if not patient:
        raise HTTPException(404, "Patient not found in this clinic.")
    return await check(db, patient, chosen)


@router.post("/api/v1/doctor/patients/{patient_id}/device-check/score")
async def score_now(patient_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    """Runs today's scoring for the clinic now, so a tester doesn't wait for 6:30 AM."""
    staff = require_operator(request)
    from daily_scoring import score_clinic_day
    today = datetime.now(_zone()).date()
    await score_clinic_day(db, staff["clinic_id"], today, patient_id)
    return {"scored": today.isoformat()}


@router.get("/api/v1/mobile/status")
async def mobile_status(auth=Depends(require_mobile_device), db: AsyncSession = Depends(get_db)):
    """For the Companion app: what the clinic has received from this patient, so the phone can confirm delivery."""
    patient, _ = auth
    last_summary = await db.scalar(select(func.max(DailySummary.last_sync_utc)).where(DailySummary.patient_id == patient.id))
    last_bp = await db.scalar(select(func.max(SpotObservation.received_at)).where(
        SpotObservation.patient_id == patient.id, SpotObservation.observation["kind"].astext == "blood_pressure"))
    days = await db.scalar(select(func.count(func.distinct(DailySummary.summary_date))).where(
        DailySummary.patient_id == patient.id, DailySummary.summary_date >= datetime.now(_zone()).date() - timedelta(days=21)))
    return {"health_data_received_at": _iso(last_summary), "health_days_21": days or 0, "blood_pressure_received_at": _iso(last_bp)}

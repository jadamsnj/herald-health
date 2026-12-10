"""Clinic invitations, explicit sharing consent, and patient-scoped device/check-in access."""
import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from wearable_history import import_history
from source_monitoring import source_rows
from device_registry import ow_client, mobile_options, cloud_choices, connection_rows, verify_connections
from patient_language import lang_of, t
from models import MobileDeviceToken, MobilePairing, WearableHistoryRequest, DeviceConnection, Patient, PatientDailyCheckIn, PatientInvitation, PatientSession, WearableEnrollment, DailyTriageScore, DeliveryOutbox, get_db
from workspace_auth import check_origin, clinic_id, demo_mode, public_url, require_operator

router = APIRouter(tags=["Patient access"])
WEB = Path(__file__).parent / "web"

# Commit before telling the browser it can use the new session or saved check-in.
PatientDB = Annotated[AsyncSession, Depends(get_db, scope="function")]


def now():
    return datetime.now(timezone.utc)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def consent_document():
    path = os.getenv("WINSLOW_CONSENT_FILE")
    if path:
        try:
            content = Path(path).read_text()
            if not content.strip() or len(content) > 20000:
                raise ValueError("consent length")
            return content, token_hash(content)
        except (OSError, ValueError) as error:
            raise HTTPException(503, "The clinic's authorization document is unavailable.") from error
    if not demo_mode():
        raise HTTPException(503, "Your clinic must configure its reviewed patient authorization document.")
    content = "DEMONSTRATION ONLY — use synthetic information. I agree to share my wearable readings and daily check-ins with this clinic through Herald Health. This service is not monitored continuously and is not for emergencies. I can stop future sharing here. Stopping sharing does not erase records already received."
    return content, token_hash(content)


class InviteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    patient_id: str | None = Field(None, max_length=64)
    full_name: str | None = Field(None, min_length=1, max_length=160)
    phone_e164: str | None = Field(None, pattern=r"^\+[1-9]\d{7,14}$")
    age: int | None = Field(None, ge=18, le=120)
    send_sms: bool = False


@router.post("/api/v1/onboarding/invite")
async def invite(payload: InviteRequest, request: Request, db: PatientDB):
    staff = require_operator(request)
    if payload.patient_id:
        patient = await db.scalar(select(Patient).where(Patient.id == payload.patient_id, Patient.clinic_id == clinic_id(), Patient.is_active.is_(True)).with_for_update())
        if patient is None:
            raise HTTPException(404, "Patient not found in this clinic.")
    else:
        if not all((payload.full_name, payload.phone_e164, payload.age)):
            raise HTTPException(422, "New adult enrollment requires name, age and international-format phone number.")
        patient = Patient(id=str(uuid4()), clinic_id=clinic_id(), full_name=payload.full_name, age=payload.age,
                          phone_e164=payload.phone_e164, assigned_clinician_id=staff["clinician_id"])
        db.add(patient)
        await db.flush()
    # A new invitation supersedes older unused links without ending an active session.
    old_links = (await db.scalars(select(PatientInvitation.token_hash).where(PatientInvitation.patient_id == patient.id, PatientInvitation.used_at.is_(None)))).all()
    for old_hash in old_links:
        await db.execute(update(DeliveryOutbox).where(DeliveryOutbox.id == token_hash("invite:" + old_hash), DeliveryOutbox.status == "PENDING").values(status="CANCELLED"))
    await db.execute(delete(PatientInvitation).where(PatientInvitation.patient_id == patient.id, PatientInvitation.used_at.is_(None)))
    token = secrets.token_urlsafe(32)
    expiry = now() + timedelta(hours=24)
    db.add(PatientInvitation(token_hash=token_hash(token), patient_id=patient.id, expires_at=expiry))
    link = public_url() + "/connect#token=" + token
    if payload.send_sms:
        from delivery import enqueue
        await enqueue(db, "invite:" + token_hash(token), "sms", patient.phone_e164,
                      "Herald Health invitation", t(lang_of(patient), "sms.invite", link=link), expires_at=expiry)
    return {"patient_id": patient.id, "invite_url": link, "expires_at": expiry, "delivery": "queued" if payload.send_sms else "link_created"}


class Exchange(BaseModel):
    token: str = Field(min_length=32, max_length=200)


@router.post("/api/v1/onboarding/exchange")
async def exchange(payload: Exchange, request: Request, response: Response, db: PatientDB):
    check_origin(request)
    invitation = await db.scalar(select(PatientInvitation).where(PatientInvitation.token_hash == token_hash(payload.token)).with_for_update())
    if not invitation or invitation.used_at or invitation.expires_at <= now():
        raise HTTPException(401, "This invitation has expired or was already used. Ask your clinic for a new link.")
    patient = await db.get(Patient, invitation.patient_id)
    if not patient or not patient.is_active or patient.clinic_id != clinic_id():
        raise HTTPException(401, "This invitation is no longer active.")
    invitation.used_at = now()
    token = secrets.token_urlsafe(32)
    db.add(PatientSession(token_hash=token_hash(token), patient_id=patient.id, expires_at=now() + timedelta(days=7)))
    response.set_cookie("winslow_patient", token, max_age=7 * 86400, httponly=True, secure=public_url().startswith("https:"), samesite="lax", path="/api/v1/patient")
    return {"status": "session_created"}


async def patient_session(request: Request, db: PatientDB):
    check_origin(request)
    session = await db.get(PatientSession, token_hash(request.cookies.get("winslow_patient", "")))
    if not session or session.expires_at <= now():
        raise HTTPException(401, "Open your private clinic invitation to continue. If it has expired, request a new one.")
    patient = await db.get(Patient, session.patient_id)
    if not patient or not patient.is_active or patient.clinic_id != clinic_id():
        raise HTTPException(401, "Patient access is no longer active.")
    request.state.patient_id = patient.id  # for the access log
    return patient


async def enrolled(db, patient):
    row = await db.get(WearableEnrollment, patient.id)
    if not row or row.revoked_at:
        raise HTTPException(403, "Review and accept the clinic's authorization before sharing information.")
    return row


@router.get("/connect", include_in_schema=False)
@router.get("/check-in", include_in_schema=False)
async def patient_page():
    return FileResponse(WEB / "patient.html")


@router.get("/api/v1/patient/session")
async def session_info(db: PatientDB, patient=Depends(patient_session)):
    row = await db.get(WearableEnrollment, patient.id)
    document, version = consent_document()
    today = now().astimezone(ZoneInfo(os.getenv("WINSLOW_TIMEZONE", "America/New_York"))).date()
    checkin = await db.scalar(select(PatientDailyCheckIn).where(PatientDailyCheckIn.patient_id == patient.id, PatientDailyCheckIn.log_date == today))
    connections = await connection_rows(db, patient.clinic_id, today, patient.id)
    consented = bool(row and row.clinic_id == patient.clinic_id and not row.revoked_at)
    return {"first_name": patient.full_name.split()[0], "clinic": os.getenv("WINSLOW_CLINIC_NAME", "Your clinic"),
            "consent_text": document, "consent_version": version, "consented": consented,
            "connections": connections, "source_monitoring_date": today,
            "source_monitoring": await source_rows(db, patient.clinic_id, today, connections, patient.id) if consented else [],
            "checkin_received": bool(checkin), "date": today, "demo": demo_mode(),
            "wearable_api_configured": bool(os.getenv("OPEN_WEARABLES_URL") and os.getenv("OPEN_WEARABLES_API_KEY"))}


class Consent(BaseModel):
    accepted: Literal[True]
    version: str


@router.post("/api/v1/patient/consent")
async def consent(payload: Consent, db: PatientDB, patient=Depends(patient_session)):
    document, version = consent_document()
    if payload.version != version:
        raise HTTPException(409, "The authorization has changed. Reload and review it again.")
    stmt = insert(WearableEnrollment).values(patient_id=patient.id, clinic_id=patient.clinic_id,
                  consent_version=version, consent_text=document, consented_at=now())
    await db.execute(stmt.on_conflict_do_update(index_elements=["patient_id"], set_={"consent_version": version, "consent_text": document, "consented_at": now(), "revoked_at": None}))
    return {"status": "consent_recorded"}


@router.get("/api/v1/patient/providers")
async def providers(db: PatientDB, patient=Depends(patient_session)):
    await enrolled(db, patient)
    from clinic_admin import allowed_providers
    allowed = await allowed_providers(db)
    try:
        async with ow_client() as client:
            options = await cloud_choices(client) + await mobile_options(client)
            return [o for o in options if allowed is None or o["id"] in allowed]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        raise HTTPException(502, "Device choices are temporarily unavailable. Your check-in still works.") from error


async def ensure_wearable_user(db, client, enrollment, patient):
    if not enrollment.user_id:
        # Recover a user created before a timeout/rollback. Never match by patient name.
        external = "winslow:" + patient.clinic_id + ":" + patient.id
        result = await client.get("/api/v1/users", params={"external_user_id": external, "limit": 100})
        result.raise_for_status()
        users = result.json()["items"]
        if len(users) > 1:
            raise HTTPException(409, "Duplicate wearable identities need clinic review.")
        if users:
            ow_user = users[0]
        else:
            result = await client.post("/api/v1/users", json={"external_user_id": external})
            result.raise_for_status()
            ow_user = result.json()
        if ow_user.get("external_user_id") != external:
            raise ValueError("Upstream identity did not match the invitation")
        enrollment.user_id = str(UUID(ow_user["id"]))
        await db.flush()
    return enrollment.user_id


class Device(BaseModel):
    provider: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,36}$")


@router.post("/api/v1/patient/device-link")
async def device_link(payload: Device, db: PatientDB, patient=Depends(patient_session)):
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:clinic, 0))"), {"clinic": patient.clinic_id})
    enrollment = await enrolled(db, patient)
    from clinic_admin import allowed_providers
    allowed = await allowed_providers(db)
    if allowed is not None and payload.provider not in allowed:
        raise HTTPException(422, "This provider is unavailable for this clinic.")
    try:
        async with ow_client() as client:
            if payload.provider not in {item["id"] for item in await cloud_choices(client)}:
                raise HTTPException(422, "This provider is unavailable for this clinic.")
            await ensure_wearable_user(db, client, enrollment, patient)
            result = await client.get(f"/api/v1/oauth/{payload.provider}/authorize", params={"user_id": enrollment.user_id, "redirect_uri": public_url() + "/connect"})
            result.raise_for_status()
            auth_url = result.json()["authorization_url"]
            if not auth_url.startswith("https://"):
                raise ValueError("HTTPS required")
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as error:
        raise HTTPException(502, "Device authorization could not start. Try again or contact your clinic.") from error
    await db.execute(insert(DeviceConnection).values(patient_id=patient.id, provider=payload.provider,
                     status="pending").on_conflict_do_nothing())
    return {"authorization_url": auth_url}


@router.post("/api/v1/patient/refresh-connections")
async def refresh_connections(db: PatientDB, patient=Depends(patient_session)):
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:clinic, 0))"), {"clinic": patient.clinic_id})
    enrollment = await enrolled(db, patient)
    if enrollment.user_id:
        try:
            async with ow_client() as client:
                await verify_connections(db, client, enrollment)
        except (httpx.HTTPError, ValueError) as error:
            raise HTTPException(502, "Could not verify device access. Try again later.") from error
    today = now().astimezone(ZoneInfo(os.getenv("WINSLOW_TIMEZONE", "America/New_York"))).date()
    return await connection_rows(db, patient.clinic_id, today, patient.id)


@router.post("/api/v1/patient/import-history")
async def patient_history(db: PatientDB, patient=Depends(patient_session)):
    today = now().astimezone(ZoneInfo(os.getenv("WINSLOW_TIMEZONE", "America/New_York"))).date()
    return await import_history(db, patient.id, patient.clinic_id, today, request_new=True)


class Checkin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    energy_rating: int = Field(ge=1, le=5)
    soreness_rating: int = Field(ge=1, le=5)
    stress_rating: int = Field(ge=1, le=5)
    symptoms: list[Literal["CHILLS", "SORE_THROAT"]] = Field(default_factory=list, max_length=2)
    lifestyle_tags: list[Literal["ALCOHOL", "HARD_WORKOUT"]] = Field(default_factory=list, max_length=2)
    free_text_note: str | None = Field(None, max_length=500)


@router.post("/api/v1/patient/check-in")
async def check_in(payload: Checkin, db: PatientDB, patient=Depends(patient_session)):
    await enrolled(db, patient)
    today = now().astimezone(ZoneInfo(os.getenv("WINSLOW_TIMEZONE", "America/New_York"))).date()
    values = dict(payload.model_dump(), patient_id=patient.id, clinic_id=patient.clinic_id, log_date=today, logged_at_utc=now())
    stmt = insert(PatientDailyCheckIn).values(**values)
    await db.execute(stmt.on_conflict_do_update(constraint="uq_patient_checkin_date", set_={k: stmt.excluded[k] for k in values if k not in {"patient_id", "log_date"}}))
    await db.execute(update(DailyTriageScore).where(DailyTriageScore.patient_id == patient.id, DailyTriageScore.summary_date == today).values(cached_ai_summaries={}))
    return {"status": "logged", "date": today}


@router.post("/api/v1/patient/revoke")
async def revoke(response: Response, db: PatientDB, patient=Depends(patient_session)):
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:clinic, 0))"), {"clinic": patient.clinic_id})
    row = await db.get(WearableEnrollment, patient.id)
    if row:
        row.revoked_at = now()
    await db.execute(delete(WearableHistoryRequest).where(WearableHistoryRequest.patient_id == patient.id,
                                                         WearableHistoryRequest.status == "pending"))
    await db.execute(delete(MobilePairing).where(MobilePairing.patient_id == patient.id))
    await db.execute(update(MobileDeviceToken).where(MobileDeviceToken.patient_id == patient.id,
                                                     MobileDeviceToken.revoked_at.is_(None)).values(revoked_at=now()))
    await db.execute(delete(PatientSession).where(PatientSession.patient_id == patient.id))
    await db.execute(delete(PatientInvitation).where(PatientInvitation.patient_id == patient.id))
    response.delete_cookie("winslow_patient", path="/api/v1/patient")
    return {"status": "sharing_stopped", "detail": "Herald Health will stop importing new data. Remove provider access in your wearable account to stop its connection to Open Wearables. Records already received remain with the clinic."}

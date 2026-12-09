"""7 AM worklist delivery: in-app notifications for every subscribed clinician, plus email and text.

Messages carry counts and a sign-in link only. Patient names and readings stay inside the workspace."""
import hashlib
import os
from datetime import date, datetime, timezone
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from delivery import enabled as delivery_enabled, enqueue
from models import ClinicianNotification, DailyTriageScore, DigestSubscription, get_db
from workspace_auth import public_url, require_operator

router = APIRouter(prefix="/api/v1/doctor/me", tags=["Worklist delivery"])
Channel = Literal["web", "email", "sms"]


class DigestSettings(BaseModel):
    channels: List[Channel] = Field(default_factory=lambda: ["web"])
    email: Optional[EmailStr] = None
    phone_e164: Optional[str] = Field(None, pattern=r"^\+[1-9][0-9]{7,14}$")
    sms_only_when_action_required: bool = True
    role: Literal["clinician", "care_coordinator", "on_call"] = "clinician"


def _id(*parts) -> str:
    return hashlib.sha256(":".join(map(str, parts)).encode()).hexdigest()


async def _subscriptions(db, clinic):
    rows = list((await db.scalars(select(DigestSubscription).where(DigestSubscription.clinic_id == clinic))).all())
    # Keep the single-clinician environment settings working for existing installs.
    fallback = os.getenv("WINSLOW_CLINICIAN_ID", "dr_patel_01")
    if not any(r.clinician_id == fallback for r in rows):
        email, phone = os.getenv("WINSLOW_DOCTOR_EMAIL"), os.getenv("WINSLOW_DOCTOR_PHONE")
        rows.append(DigestSubscription(clinician_id=fallback, clinic_id=clinic,
                                       channels=["web"] + (["email"] if email else []) + (["sms"] if phone else []),
                                       email=email, phone_e164=phone, sms_only_when_action_required=True))
    return rows


async def tier_counts(db, clinic, target_date):
    rows = (await db.execute(select(DailyTriageScore.tier, func.count()).where(
        DailyTriageScore.clinic_id == clinic, DailyTriageScore.summary_date == target_date)
        .group_by(DailyTriageScore.tier))).all()
    return {tier: count for tier, count in rows}


async def notify_worklist_ready(db, clinic: str, target_date: date):
    """Idempotent per clinician, day and channel: the 8:30 catch-up only fills in what 7:00 missed."""
    counts = await tier_counts(db, clinic, target_date)
    action, watch = counts.get("ACTION_REQUIRED", 0), counts.get("WATCH_LIST", 0)
    gaps = counts.get("MISSING_SYNC", 0) + counts.get("INSUFFICIENT_DATA", 0)
    title = f"Worklist ready for {target_date:%b} {target_date.day}"
    body = f"{action} need action, {watch} on watch, {gaps} with data gaps."
    link = public_url() + "/#digest"
    result = {"web": 0, "email": 0, "sms": 0, "failures": []}
    now = datetime.now(timezone.utc)
    for sub in await _subscriptions(db, clinic):
        channels = set(sub.channels or [])
        if "web" in channels:
            inserted = await db.scalar(insert(ClinicianNotification).values(
                id=_id(clinic, target_date, "worklist", sub.clinician_id), clinic_id=clinic,
                clinician_id=sub.clinician_id, kind="worklist", title=title, body=body, link=link,
                created_at=now).on_conflict_do_nothing().returning(ClinicianNotification.id))
            result["web"] += int(inserted is not None)
        outbound = []
        if "email" in channels and sub.email:
            outbound.append(("email", sub.email))
        if "sms" in channels and sub.phone_e164 and (action > 0 or not sub.sms_only_when_action_required):
            outbound.append(("sms", sub.phone_e164))
        if outbound and not delivery_enabled():
            result["failures"].append({"stage": "delivery", "clinician_id": sub.clinician_id, "code": "DISABLED"})
            continue
        for channel, recipient in outbound:
            try:
                async with db.begin_nested():
                    await enqueue(db, f"{clinic}:{target_date}:worklist:{sub.clinician_id}:{channel}:{recipient}",
                                  channel, recipient, "Herald Health: " + title,
                                  f"{title}. {body} Sign in to review: {link}")
                result[channel] += 1
            except HTTPException as error:
                result["failures"].append({"stage": "delivery", "clinician_id": sub.clinician_id,
                                           "channel": channel, "code": error.status_code})
    return result


@router.get("/digest-settings")
async def get_settings(request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    row = await db.get(DigestSubscription, staff["clinician_id"])
    if not row or row.clinic_id != staff["clinic_id"]:
        return DigestSettings().model_dump()
    return DigestSettings(channels=row.channels, email=row.email, phone_e164=row.phone_e164,
                          sms_only_when_action_required=row.sms_only_when_action_required,
                          role=row.role or "clinician").model_dump()


@router.put("/digest-settings")
async def put_settings(payload: DigestSettings, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    if "email" in payload.channels and not payload.email:
        raise HTTPException(422, "Add an email address to receive the worklist by email.")
    if "sms" in payload.channels and not payload.phone_e164:
        raise HTTPException(422, "Add a mobile number to receive the worklist by text.")
    values = dict(payload.model_dump(), clinician_id=staff["clinician_id"], clinic_id=staff["clinic_id"],
                  channels=sorted(set(payload.channels)), updated_at=datetime.now(timezone.utc))
    stmt = insert(DigestSubscription).values(**values)
    await db.execute(stmt.on_conflict_do_update(index_elements=["clinician_id"],
                                                set_={k: stmt.excluded[k] for k in values if k != "clinician_id"}))
    return {"status": "saved", **payload.model_dump(), "channels": values["channels"]}


@router.get("/notifications")
async def list_notifications(request: Request, unread_only: bool = False, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    query = select(ClinicianNotification).where(ClinicianNotification.clinic_id == staff["clinic_id"],
                                                ClinicianNotification.clinician_id == staff["clinician_id"])
    if unread_only:
        query = query.where(ClinicianNotification.read_at.is_(None))
    rows = (await db.scalars(query.order_by(ClinicianNotification.created_at.desc()).limit(50))).all()
    return {"unread": sum(r.read_at is None for r in rows),
            "notifications": [{"id": r.id, "kind": r.kind, "title": r.title, "body": r.body, "link": r.link,
                               "created_at": r.created_at, "read_at": r.read_at} for r in rows]}


@router.post("/notifications/{notification_id}/read")
async def mark_read(notification_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    updated = await db.scalar(update(ClinicianNotification).where(
        ClinicianNotification.id == notification_id, ClinicianNotification.clinic_id == staff["clinic_id"],
        ClinicianNotification.clinician_id == staff["clinician_id"])
        .values(read_at=func.coalesce(ClinicianNotification.read_at, func.now()))
        .returning(ClinicianNotification.id))
    if not updated:
        raise HTTPException(404, "Notification not found.")
    return {"status": "read"}

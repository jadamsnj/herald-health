"""Browser push (Web Push with VAPID) for the clinician workspace.

Every in-app notification (7 AM worklist, very high BP, BP pattern, patient message) is also pushed to
each browser or installed web app the staff member enabled on the Settings page, so it reaches them
with the tab closed.

Push messages carry no patient names, readings or ids. They say what kind of thing happened and open
the matching page, which needs sign-in. The worklist push carries counts only, like the email and text.

Setup: run `python web_push.py --generate-keys` once per clinic network and set
WINSLOW_VAPID_PUBLIC_KEY, WINSLOW_VAPID_PRIVATE_KEY and WINSLOW_VAPID_SUBJECT (mailto: or https: contact)."""
import asyncio
import base64
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from models import ClinicianNotification, SessionLocal, WebPushSubscription, get_db
from workspace_auth import require_operator

try:  # Imported lazily so the API still starts where pywebpush is not installed.
    from pywebpush import WebPushException, webpush
except ImportError:  # pragma: no cover
    webpush, WebPushException = None, Exception

router = APIRouter(prefix="/api/v1/doctor/me/push", tags=["Browser push"])

# Notifications older than this when push first sees them are marked as handled without a push,
# so turning push on (or a long outage) never floods a phone with stale alerts.
MAX_AGE = timedelta(hours=6)
MAX_FAILURES = 5
# Push services run by the major browsers. Herald only ever posts to these hosts.
DEFAULT_PUSH_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "push.services.mozilla.com",
                      "web.push.apple.com", "notify.windows.com")

KIND_MESSAGES = {
    "bp_urgent": ("Very high blood pressure reading",
                  "A patient reported a reading at or above the clinic's very-high threshold. Sign in to review.",
                  "/alerts", "high"),
    "bp_trend": ("Blood pressure pattern to review",
                 "A patient's 14-day home readings need follow-up. Sign in to review.", "/alerts", "normal"),
    "bp_trend_reminder": ("Blood pressure pattern still open",
                          "A 14-day blood pressure pattern is still open. Sign in to review.", "/alerts", "normal"),
    "metric_rule": ("Patient signal to review",
                    "One of the clinic's alert rules flagged a patient this morning. Sign in to review.", "/alerts", "normal"),
    "assessment_urgent": ("Urgent questionnaire answer",
                          "A patient's questionnaire answer needs prompt follow-up today. Sign in to review.", "/tasks", "high"),
    "assessment_completed": ("Questionnaire completed", "A patient completed a questionnaire. Sign in to review.",
                             "/assessments", "normal"),
    "task_due": ("Care tasks due today", "You have follow-ups due today. Sign in to see them.", "/tasks", "normal"),
    "patient_message": ("New patient message", "A patient sent the clinic a message. Sign in to read it.",
                        "/inbox", "normal"),
}


def enabled() -> bool:
    return bool(webpush and os.getenv("WINSLOW_VAPID_PUBLIC_KEY") and os.getenv("WINSLOW_VAPID_PRIVATE_KEY"))


def push_hosts():
    extra = [h.strip().lower() for h in os.getenv("WINSLOW_PUSH_HOSTS", "").split(",") if h.strip()]
    return tuple(DEFAULT_PUSH_HOSTS) + tuple(extra)


def allowed_endpoint(endpoint: str) -> bool:
    parsed = urlparse(endpoint)
    host = (parsed.hostname or "").lower()
    return parsed.scheme == "https" and any(host == h or host.endswith("." + h) for h in push_hosts())


def payload_for(note: ClinicianNotification) -> dict:
    """PHI-free push content. The worklist title and body are counts only by design."""
    if note.kind == "worklist":
        title, body, url, urgency = note.title, note.body, "/", "normal"
    else:
        title, body, url, urgency = KIND_MESSAGES.get(
            note.kind, ("Herald Health update", "Sign in to Herald Health to review.", "/", "normal"))
    return {"title": title, "body": body, "url": url, "tag": note.id[:32], "urgency": urgency,
            "require_interaction": note.kind in ("bp_urgent", "assessment_urgent")}


def _send(sub: WebPushSubscription, message: dict) -> int:
    response = webpush(
        subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
        data=json.dumps(message),
        vapid_private_key=os.environ["WINSLOW_VAPID_PRIVATE_KEY"],
        vapid_claims={"sub": os.getenv("WINSLOW_VAPID_SUBJECT", "mailto:security@heraldhealth.example")},
        ttl=12 * 3600 if message.get("urgency") != "high" else 3600,
        headers={"Urgency": message.get("urgency", "normal")},
        timeout=10,
    )
    return getattr(response, "status_code", 201)


async def _deliver(db, subs, message, counts):
    for sub in subs:
        try:
            await asyncio.to_thread(_send, sub, message)
            sub.last_success_at, sub.failures = datetime.now(timezone.utc), 0
            counts["sent"] += 1
        except WebPushException as error:
            status = getattr(getattr(error, "response", None), "status_code", None)
            if status in (404, 410):  # the browser unsubscribed or the subscription expired
                await db.delete(sub)
                counts["expired"] += 1
            else:
                sub.failures = (sub.failures or 0) + 1
                if sub.failures >= MAX_FAILURES:
                    await db.delete(sub)
                counts["failed"] += 1
        except Exception:  # network errors: count and keep the subscription
            sub.failures = (sub.failures or 0) + 1
            counts["failed"] += 1


async def dispatch_web_push(limit: int = 200):
    """Push every notification not yet pushed. Safe to run from several workers at once."""
    if not enabled():
        return {"status": "disabled"}
    counts = {"sent": 0, "failed": 0, "expired": 0, "skipped_stale": 0, "no_device": 0}
    now = datetime.now(timezone.utc)
    async with SessionLocal.begin() as db:
        notes = (await db.scalars(select(ClinicianNotification).where(ClinicianNotification.pushed_at.is_(None))
                                  .order_by(ClinicianNotification.created_at).limit(limit)
                                  .with_for_update(skip_locked=True))).all()
        for note in notes:
            note.pushed_at = now
            if note.created_at and note.created_at < now - MAX_AGE:
                counts["skipped_stale"] += 1
                continue
            subs = (await db.scalars(select(WebPushSubscription).where(
                WebPushSubscription.clinic_id == note.clinic_id,
                WebPushSubscription.clinician_id == note.clinician_id))).all()
            if not subs:
                counts["no_device"] += 1
                continue
            await _deliver(db, subs, payload_for(note), counts)
    return counts


# ---------- staff endpoints ----------

class SubscriptionKeys(BaseModel):
    p256dh: str = Field(min_length=20, max_length=200)
    auth: str = Field(min_length=8, max_length=64)


class SubscriptionIn(BaseModel):
    endpoint: str = Field(max_length=1024)
    keys: SubscriptionKeys


class Unsubscribe(BaseModel):
    endpoint: str = Field(max_length=1024)


def _sub_id(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode()).hexdigest()


@router.get("")
async def push_status(request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    devices = await db.scalar(select(func.count()).select_from(WebPushSubscription).where(
        WebPushSubscription.clinic_id == staff["clinic_id"],
        WebPushSubscription.clinician_id == staff["clinician_id"]))
    return {"enabled": enabled(), "public_key": os.getenv("WINSLOW_VAPID_PUBLIC_KEY") if enabled() else None,
            "devices": devices or 0}


@router.post("/subscriptions")
async def subscribe(payload: SubscriptionIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    if not enabled():
        raise HTTPException(503, "Browser notifications are not set up for this clinic yet.")
    if not allowed_endpoint(payload.endpoint):
        raise HTTPException(422, "This browser's push service is not supported.")
    values = {"id": _sub_id(payload.endpoint), "clinic_id": staff["clinic_id"], "clinician_id": staff["clinician_id"],
              "endpoint": payload.endpoint, "p256dh": payload.keys.p256dh, "auth": payload.keys.auth,
              "user_agent": (request.headers.get("user-agent") or "")[:200], "created_at": datetime.now(timezone.utc),
              "failures": 0}
    stmt = insert(WebPushSubscription).values(**values)
    # A browser endpoint belongs to whoever signed in on it last.
    await db.execute(stmt.on_conflict_do_update(index_elements=["id"],
                                                set_={k: stmt.excluded[k] for k in values if k != "id"}))
    return {"status": "subscribed"}


@router.post("/unsubscribe")
async def unsubscribe(payload: Unsubscribe, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    await db.execute(delete(WebPushSubscription).where(
        WebPushSubscription.id == _sub_id(payload.endpoint),
        WebPushSubscription.clinician_id == staff["clinician_id"]))
    return {"status": "unsubscribed"}


@router.post("/test")
async def send_test(request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    if not enabled():
        raise HTTPException(503, "Browser notifications are not set up for this clinic yet.")
    subs = (await db.scalars(select(WebPushSubscription).where(
        WebPushSubscription.clinic_id == staff["clinic_id"],
        WebPushSubscription.clinician_id == staff["clinician_id"]))).all()
    if not subs:
        raise HTTPException(409, "Turn on notifications in this browser first.")
    counts = {"sent": 0, "failed": 0, "expired": 0}
    await _deliver(db, subs, {"title": "Herald Health notifications are on",
                              "body": "You'll get the 7 AM worklist, blood pressure alerts and patient messages here.",
                              "url": "/settings", "tag": "test", "urgency": "normal"}, counts)
    return counts


def generate_keys():
    """Prints a VAPID key pair in the formats browsers and pywebpush expect (base64url, no padding)."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    b64 = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    private = b64(key.private_numbers().private_value.to_bytes(32, "big"))
    public = b64(key.public_key().public_bytes(serialization.Encoding.X962,
                                               serialization.PublicFormat.UncompressedPoint))
    return public, private


if __name__ == "__main__":
    if "--generate-keys" in sys.argv:
        public, private = generate_keys()
        print(f"WINSLOW_VAPID_PUBLIC_KEY={public}\nWINSLOW_VAPID_PRIVATE_KEY={private}\n"
              "WINSLOW_VAPID_SUBJECT=mailto:<clinic security contact>")
    else:
        print("Usage: python web_push.py --generate-keys")

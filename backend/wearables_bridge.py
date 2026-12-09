"""Open Wearables Svix events trigger authenticated daily-summary reconciliation."""
import hashlib
import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AwareDatetime, BaseModel, Field, ValidationError
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from svix.webhooks import Webhook, WebhookVerificationError

from device_registry import ow_client, verify_connections
from wearable_observations import fetch_observations
from source_readings import store_reading
from spot_observations import import_blood_pressure, import_weights
from daily_scoring import score_clinic_day
from models import DeviceConnection, Patient, WearableEnrollment, WearableReceipt, get_db

router = APIRouter(prefix="/api/v1/webhooks", tags=["Open Wearables"])


class Enrollment(BaseModel):
    patient_id: str
    clinic_id: str


class EnrollmentIdentity(BaseModel):
    patient_id: str
    user_id: str


class EventData(BaseModel):
    user_id: UUID
    start_time: AwareDatetime
    end_time: AwareDatetime


class WeightEvent(EventData):
    provider: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,36}$")
    series_type: Literal["weight"]


class BloodPressureEvent(EventData):
    provider: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,36}$")
    series_type: Literal["blood_pressure_systolic", "blood_pressure_diastolic"] | None = None


class ConnectionEvent(BaseModel):
    user_id: UUID
    provider: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,36}$")
    connection_id: UUID


class ConnectionCreated(ConnectionEvent):
    connected_at: AwareDatetime


class ConnectionRevoked(ConnectionEvent):
    revoked_at: AwareDatetime
    reason: str


class Event(BaseModel):
    type: str
    data: dict[str, Any]


MEASUREMENT_EVENTS = {
    "sleep.created", "heart_rate.created", "heart_rate_variability.created",
    "spo2.created", "respiratory_rate.created",
    # Open Wearables can deliver a granular subscription without its group event.
    "series.resting_heart_rate.created", "series.heart_rate_variability_rmssd.created",
    "series.heart_rate_variability_sdnn.created", "series.oxygen_saturation.created",
    "series.respiratory_rate.created",
}


def connection_status():
    return {
        "configured": all(os.getenv(k) for k in (
            "OPEN_WEARABLES_URL", "OPEN_WEARABLES_API_KEY",
            "OPEN_WEARABLES_WEBHOOK_SECRET",
        )),
        "wear_time": "unverified",
    }


async def load_enrollment(db, user_id):
    entry = await db.scalar(select(WearableEnrollment).where(WearableEnrollment.user_id == str(user_id)))
    if entry:
        if entry.revoked_at:
            raise HTTPException(410, "Patient has stopped sharing. Do not retry.")
        return Enrollment(patient_id=entry.patient_id, clinic_id=entry.clinic_id)
    if not os.getenv("OPEN_WEARABLES_ENROLLMENTS_FILE"):
        raise HTTPException(409, "Open Wearables user has no consented Herald Health enrollment.")
    try:
        entries = json.loads(Path(os.environ["OPEN_WEARABLES_ENROLLMENTS_FILE"]).read_text())
        raw = entries.get(str(user_id))
        if raw is None:
            raise HTTPException(409, "Open Wearables user has no Herald Health enrollment.")
        enrollment = Enrollment.model_validate(raw)
        consent = await db.get(WearableEnrollment, enrollment.patient_id)
        if consent is None or consent.clinic_id != enrollment.clinic_id or (consent.user_id and consent.user_id != str(user_id)):
            raise HTTPException(409, "Mapping requires matching recorded patient consent.")
        if consent.revoked_at:
            raise HTTPException(410, "Patient has stopped sharing. Do not retry.")
        return enrollment
    except (KeyError, OSError, ValueError, AttributeError) as error:
        raise HTTPException(503, "Open Wearables enrollment configuration is unavailable.") from error


def source_key(source):
    if not any(source.identity()[1:]):
        return None
    return hashlib.sha256(json.dumps(source.identity()).encode()).hexdigest()


def normalize_day(patient, row):
    values = dict(patient_id=patient.id, clinic_id=patient.clinic_id, summary_date=row.date,
                  provider="ow:" + row.source.provider, device_id=source_key(row.source),
                  wear_time_hours=0, fda_cleared_device=False, last_sync_utc=datetime.now(timezone.utc),
                  rhr_bpm=row.resting_heart_rate_bpm, hrv_rmssd_ms=row.avg_hrv_rmssd_ms,
                  spo2_mean_pct=row.avg_spo2_percent, resp_rate_brpm=row.avg_respiratory_rate,
                  total_sleep_minutes=row.duration_minutes, sleep_efficiency_pct=row.efficiency_percent)
    metadata = {"source": row.source.model_dump(exclude_none=True),
                "hrv_method": "rmssd" if row.avg_hrv_rmssd_ms is not None else "sdnn" if row.avg_hrv_sdnn_ms is not None else None,
                "hrv_sdnn_ms": row.avg_hrv_sdnn_ms, "wear_time_hours": None,
                "sampling_window": "source_scoped_observations", "metric_methods": row.methods}
    return values, metadata


async def authorized_patient(db, enrollment, user_id):
    # Consent changes, refreshes and imports share the same clinic transaction lock.
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:clinic, 0))"),
                     {"clinic": enrollment.clinic_id})
    consent = await db.get(WearableEnrollment, enrollment.patient_id, populate_existing=True)
    if consent is None or consent.clinic_id != enrollment.clinic_id:
        raise HTTPException(409, "Enrollment no longer has matching patient consent.")
    if consent.revoked_at:
        raise HTTPException(410, "Patient has stopped sharing. Do not retry.")
    if consent.user_id != str(user_id):
        if consent.user_id or await load_enrollment(db, user_id) != enrollment:
            raise HTTPException(409, "Enrollment identity has changed.")
    patient = await db.scalar(select(Patient).where(
        Patient.id == enrollment.patient_id, Patient.clinic_id == enrollment.clinic_id,
        Patient.is_active.is_(True),
    ))
    if patient is None:
        raise HTTPException(409, "Enrollment must reference an active patient in its clinic.")
    return patient


async def sync_connection_event(db, enrollment, event):
    patient = await authorized_patient(db, enrollment, event.user_id)
    identity = EnrollmentIdentity(patient_id=patient.id, user_id=str(event.user_id))
    try:
        async with ow_client() as client:
            active = await verify_connections(db, client, identity)
    except (httpx.HTTPError, ValueError) as error:
        raise HTTPException(502, "Device access could not be verified. Retry delivery.") from error
    created = isinstance(event, ConnectionCreated)
    reported_at = event.connected_at if created else event.revoked_at
    # Allow a recently committed change to become visible on the upstream read replica.
    # For older events, the current authenticated snapshot takes precedence.
    age = datetime.now(timezone.utc) - reported_at
    if abs(age) < timedelta(minutes=2) and (event.provider in active) != created:
        raise HTTPException(503, "Device access is still being verified. Retry delivery.")
    return {"status": "connections_verified"}


async def reconcile(db, enrollment, user_id, start, end, *, rescore=True):
    patient = await authorized_patient(db, enrollment, user_id)
    identity = EnrollmentIdentity(patient_id=patient.id, user_id=str(user_id))
    try:
        async with ow_client() as client:
            active = await verify_connections(db, client, identity)
            if not active:
                return []
            rows = await fetch_observations(client, user_id, active, start, end)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        raise HTTPException(502, "Open Wearables observations could not be retrieved or validated. Retry delivery.") from error
    if not rows:
        raise HTTPException(503, "Source-specific readings are not available yet. Retry delivery.")
    imported = set()
    for row in rows:
        values, metadata = normalize_day(patient, row)
        await store_reading(db, values, metadata)
        await db.execute(update(DeviceConnection).where(
            DeviceConnection.patient_id == patient.id, DeviceConnection.provider == row.source.provider
        ).values(latest_day=func.greatest(DeviceConnection.latest_day, row.date)))
        imported.add(row.date)
    if rescore:
        for day in sorted(imported):
            await score_clinic_day(db, patient.clinic_id, day, patient_id=patient.id)
    return [day.isoformat() for day in sorted(imported)]


@router.post("/open-wearables")
async def receive_event(request: Request, db: AsyncSession = Depends(get_db, scope="function")):
    if not connection_status()["configured"]:
        raise HTTPException(503, "Open Wearables connection requires its URL, API key, signing secret.")
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 2_000_000:
            raise HTTPException(413, "Webhook payload exceeds two megabytes.")
    raw = bytes(raw)
    try:
        verifier = Webhook(os.environ["OPEN_WEARABLES_WEBHOOK_SECRET"])
    except (ValueError, TypeError) as error:
        raise HTTPException(503, "Open Wearables signing configuration is invalid.") from error
    try:
        decoded = verifier.verify(raw, dict(request.headers))
    except WebhookVerificationError as error:
        raise HTTPException(401, "Invalid or expired webhook signature.") from error
    except (ValueError, TypeError) as error:
        raise HTTPException(422, "Signed webhook body is not valid JSON.") from error
    try:
        event = Event.model_validate(decoded)
        if event.type == "connection.created":
            data = ConnectionCreated.model_validate(event.data)
        elif event.type == "connection.revoked":
            data = ConnectionRevoked.model_validate(event.data)
        elif event.type == "series.weight.created":
            data = WeightEvent.model_validate(event.data)
        elif event.type in {
            "blood_pressure.created",
            "series.blood_pressure_systolic.created",
            "series.blood_pressure_diastolic.created",
        }:
            data = BloodPressureEvent.model_validate(event.data)
        elif event.type in MEASUREMENT_EVENTS:
            data = EventData.model_validate(event.data)
        else:
            return {"status": "ignored_event_type"}
    except ValidationError as error:
        raise HTTPException(422, "Webhook event structure is invalid.") from error
    enrollment = await load_enrollment(db, data.user_id)
    message_id = request.headers["svix-id"]
    if len(message_id) > 255:
        raise HTTPException(422, "Invalid webhook message ID.")
    digest = hashlib.sha256(raw).hexdigest()
    inserted = await db.scalar(insert(WearableReceipt).values(id=message_id, body_hash=digest)
                               .on_conflict_do_nothing().returning(WearableReceipt.id))
    if inserted is None:
        receipt = await db.get(WearableReceipt, message_id)
        if receipt.body_hash != digest:
            raise HTTPException(409, "Message ID was already used for a different payload.")
        return {"status": "already_processed"}
    if isinstance(data, WeightEvent):
        patient = await authorized_patient(db, enrollment, data.user_id)
        identity = EnrollmentIdentity(patient_id=patient.id, user_id=str(data.user_id))
        try:
            async with ow_client() as client:
                active = await verify_connections(db, client, identity)
                if data.provider not in active:
                    return {"status": "no_eligible_readings"}
                return await import_weights(db, client, patient, data)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            raise HTTPException(502, "Raw weight observations could not be retrieved or validated.") from error
    if isinstance(data, BloodPressureEvent):
        patient = await authorized_patient(db, enrollment, data.user_id)
        identity = EnrollmentIdentity(patient_id=patient.id, user_id=str(data.user_id))
        try:
            async with ow_client() as client:
                active = await verify_connections(db, client, identity)
                if data.provider not in active:
                    return {"status": "no_eligible_readings"}
                return await import_blood_pressure(db, client, patient, data)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            raise HTTPException(502, "Raw blood pressure observations could not be retrieved or validated.") from error
    if isinstance(data, ConnectionEvent):
        return await sync_connection_event(db, enrollment, data)
    start = data.start_time.astimezone(timezone.utc).date() - timedelta(days=1)
    end = data.end_time.astimezone(timezone.utc).date() + timedelta(days=1)
    if data.end_time < data.start_time or (end - start).days > 34:
        raise HTTPException(422, "Event window must be ordered and at most 32 days. Import longer history in smaller windows.")
    days = await reconcile(db, enrollment, data.user_id, start, end)
    return {"status": "summaries_synced" if days else "no_eligible_readings", "dates": days, "wear_time": "unverified"}

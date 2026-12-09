"""Authenticated mobile Companion intake for HealthKit, Health Connect, and Winslow BLE Band."""
from datetime import date, datetime, timezone
import hashlib

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from daily_scoring import score_clinic_day
from models import DeviceConnection, MobileDeviceToken, Patient, WearableEnrollment, get_db
from source_readings import store_reading
from spot_observations import Observation, record as record_spot_observation
from workspace_auth import clinic_id

mobile_companion_router = APIRouter(prefix="/api/v1/mobile", tags=["Companion & BLE Band Intake"])


async def require_mobile_device(
    request: Request,
    authorization: str = Header(...),
    db: AsyncSession = Depends(get_db),
) -> tuple[Patient, MobileDeviceToken]:
    if not authorization.startswith("Bearer "):
        raise HTTPException(401, "Missing Companion bearer token.")
    token_hash = hashlib.sha256(authorization.removeprefix("Bearer ").strip().encode()).hexdigest()

    dev = await db.scalar(
        select(MobileDeviceToken).where(
            MobileDeviceToken.token_hash == token_hash,
            MobileDeviceToken.revoked_at.is_(None),
        )
    )
    if not dev or dev.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(401, "Companion pairing token expired or revoked.")

    consent = await db.scalar(
        select(WearableEnrollment)
        .where(WearableEnrollment.patient_id == dev.patient_id, WearableEnrollment.revoked_at.is_(None))
        .with_for_update()
    )
    if not consent:
        raise HTTPException(410, "Patient sharing consent has been stopped.")

    patient = await db.scalar(
        select(Patient).where(Patient.id == dev.patient_id, Patient.is_active.is_(True),
                              Patient.clinic_id == clinic_id())
    )
    if not patient:
        raise HTTPException(404, "Patient record inactive.")
    request.state.patient_id = patient.id  # for the access log
    return patient, dev


@mobile_companion_router.post("/spot-observations")
async def ingest_companion_spot_observation(
    item: Observation,
    auth: tuple[Patient, MobileDeviceToken] = Depends(require_mobile_device),
    db: AsyncSession = Depends(get_db),
):
    patient, dev = auth
    status = await record_spot_observation(db, patient, origin="companion", item=item)
    return {"status": status, "provider": dev.provider}


class WinslowBandDailyPayload(BaseModel):
    summary_date: date
    hardware_serial: str = Field(min_length=4, max_length=64)
    firmware_version: str = Field(min_length=1, max_length=32)
    verified_skin_contact_hours: float = Field(ge=0.0, le=24.0)
    battery_pct: int | None = Field(default=None, ge=0, le=100)
    rhr_bpm: float | None = Field(default=None, gt=25, lt=220)
    hrv_rmssd_ms: float | None = Field(default=None, gt=1, lt=300)
    resp_rate_brpm: float | None = Field(default=None, gt=4, lt=60)
    spo2_mean_pct: float | None = Field(default=None, ge=50, le=100)
    spo2_min_pct: float | None = Field(default=None, ge=50, le=100)
    skin_temp_delta_c: float | None = Field(default=None, ge=-5.0, le=5.0)
    total_sleep_minutes: int | None = Field(default=None, ge=0, le=1440)
    sleep_efficiency_pct: float | None = Field(default=None, ge=0, le=100)
    steps: int | None = Field(default=None, ge=0)
    active_strain_score: float | None = Field(default=None, ge=0, le=21)


@mobile_companion_router.post("/band/daily-summary")
async def ingest_winslow_band_summary(
    payload: WinslowBandDailyPayload,
    auth: tuple[Patient, MobileDeviceToken] = Depends(require_mobile_device),
    db: AsyncSession = Depends(get_db),
):
    patient, _ = auth
    now = datetime.now(timezone.utc)
    values = {
        "patient_id": patient.id,
        "clinic_id": patient.clinic_id,
        "summary_date": payload.summary_date,
        "provider": "winslow_band_v1",
        "device_id": payload.hardware_serial,
        "fda_cleared_device": False,
        "wear_time_hours": round(payload.verified_skin_contact_hours, 2),
        "last_sync_utc": now,
        "rhr_bpm": payload.rhr_bpm,
        "hrv_rmssd_ms": payload.hrv_rmssd_ms,
        "resp_rate_brpm": payload.resp_rate_brpm,
        "spo2_mean_pct": payload.spo2_mean_pct,
        "spo2_min_pct": payload.spo2_min_pct,
        "skin_temp_delta_c": payload.skin_temp_delta_c,
        "total_sleep_minutes": payload.total_sleep_minutes,
        "sleep_efficiency_pct": payload.sleep_efficiency_pct,
        "steps": payload.steps,
        "active_strain_score": payload.active_strain_score,
        "high_exertion_prev_day": float(payload.active_strain_score or 0.0) >= 16.5,
    }
    # Go through the source-attributed path: the band reading is archived per device and
    # only becomes the day's rounds row when no other source owns that day (or staff prefer the band).
    selected = await store_reading(db, values, {
        "hrv_method": "rmssd" if payload.hrv_rmssd_ms is not None else None,
        "wear_time_basis": "sensor_skin_contact",
        "firmware_version": payload.firmware_version,
        "battery_pct": payload.battery_pct,
    })

    conn_stmt = pg_insert(DeviceConnection).values(
        patient_id=patient.id,
        provider="winslow_band_v1",
        status="active",
        checked_at=now,
        latest_day=payload.summary_date,
        provider_last_synced_at=now,
    )
    conn_stmt = conn_stmt.on_conflict_do_update(
        index_elements=["patient_id", "provider"],
        set_={
            "status": "active",
            "checked_at": now,
            "latest_day": payload.summary_date,
            "provider_last_synced_at": now,
        },
    )
    await db.execute(conn_stmt)
    await score_clinic_day(db, patient.clinic_id, payload.summary_date, patient_id=patient.id)
    return {"status": "band_summary_ingested", "summary_date": payload.summary_date, "selected_for_rounds": selected}

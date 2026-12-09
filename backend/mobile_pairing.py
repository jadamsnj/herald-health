"""Issue expiring pairing codes and redeem each once for the enrolled user's SDK credentials."""
import os
import secrets
from datetime import timedelta
from typing import Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert

from device_registry import configured_providers, mobile_options
from models import DeviceConnection, MobileDeviceToken, MobilePairing, Patient
from patient_access import PatientDB, enrolled, ensure_wearable_user, now, ow_client, patient_session, token_hash
from workspace_auth import check_origin, clinic_id

router = APIRouter(tags=["Mobile companion"])
class MobileDevice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["apple", "health_connect"]


class Redeem(MobileDevice):
    code: str = Field(pattern=r"^[A-F0-9]{24}$")
    current_user: UUID | None = None
    include_companion_token: bool = False


class SDKCredentials(BaseModel):
    access_token: str = Field(min_length=1)
    refresh_token: str = Field(min_length=1)
    token_type: Literal["bearer"]


@router.post("/api/v1/patient/mobile-pairing")
async def issue_code(payload: MobileDevice, db: PatientDB, patient=Depends(patient_session)):
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:clinic, 0))"), {"clinic": patient.clinic_id})
    enrollment = await enrolled(db, patient)
    from clinic_admin import allowed_providers
    allowed = await allowed_providers(db)
    if payload.provider not in configured_providers() or (allowed is not None and payload.provider not in allowed):
        raise HTTPException(409, "Mobile pairing is unavailable for this clinic.")
    try:
        async with ow_client() as client:
            if payload.provider not in {option["id"] for option in await mobile_options(client)}:
                raise HTTPException(409, "The clinic has not enabled this mobile provider.")
            await ensure_wearable_user(db, client, enrollment, patient)
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as error:
        raise HTTPException(502, "Unable to start mobile pairing. Try again later.") from error
    code = secrets.token_hex(12).upper()
    expiry = now() + timedelta(minutes=10)
    stmt = insert(MobilePairing).values(patient_id=patient.id, provider=payload.provider,
                                         code_hash=token_hash(code), expires_at=expiry)
    await db.execute(stmt.on_conflict_do_update(index_elements=["patient_id", "provider"],
                     set_={"code_hash": stmt.excluded.code_hash, "expires_at": stmt.excluded.expires_at}))
    return {"code": code, "expires_at": expiry}


@router.post("/api/v1/mobile/exchange")
async def exchange_code(payload: Redeem, request: Request, db: PatientDB):
    if request.headers.get("origin") is not None:
        check_origin(request)
    if payload.provider not in configured_providers():
        raise HTTPException(409, "Mobile pairing is unavailable for this clinic.")
    # Match consent revocation's lock before reading enrollment or consuming a pairing.
    # Reject random codes without taking the clinic lock.
    key = token_hash(payload.code)
    query = select(MobilePairing).where(MobilePairing.code_hash == key, MobilePairing.provider == payload.provider)
    invalid = HTTPException(401, "Request a new pairing code from your clinic invitation.")
    if not await db.scalar(select(MobilePairing.patient_id).where(MobilePairing.code_hash == key)):
        raise invalid
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:clinic, 0))"), {"clinic": clinic_id()})
    pair = await db.scalar(query.with_for_update())
    if not pair or pair.expires_at <= now():
        raise invalid
    patient = await db.get(Patient, pair.patient_id)
    if not patient or not patient.is_active or patient.clinic_id != clinic_id():
        raise invalid
    enrollment = await enrolled(db, patient)
    if not enrollment.user_id:
        raise invalid
    if payload.current_user and str(payload.current_user) != enrollment.user_id:
        raise HTTPException(409, "Disconnect the existing account on this phone before pairing another.")
    origin = os.environ["OPEN_WEARABLES_URL"].rstrip("/")
    try:
        async with ow_client() as client:
            if payload.provider not in {p["id"] for p in await mobile_options(client)}:
                raise HTTPException(409, "The clinic has disabled this mobile provider.")
        async with httpx.AsyncClient(base_url=origin, timeout=15, follow_redirects=False) as client:
            response = await client.post(f"/api/v1/users/{enrollment.user_id}/token", json={
                "app_id": os.environ["OPEN_WEARABLES_SDK_APP_ID"],
                "app_secret": os.environ["OPEN_WEARABLES_SDK_APP_SECRET"]})
            response.raise_for_status()
            credentials = SDKCredentials.model_validate(response.json())
    except (httpx.HTTPError, ValueError) as error:
        raise HTTPException(502, "The wearable service could not issue phone credentials. Try again.") from error
    await db.execute(delete(MobilePairing).where(MobilePairing.code_hash == key))
    await db.execute(insert(DeviceConnection).values(patient_id=patient.id, provider=payload.provider,
                     status="pending").on_conflict_do_nothing())
    result = {"userId": enrollment.user_id, "accessToken": credentials.access_token,
              "refreshToken": credentials.refresh_token, "provider": pair.provider, "origin": origin}
    if payload.include_companion_token:
        raw_companion_token = secrets.token_urlsafe(32)
        db.add(MobileDeviceToken(
            token_hash=token_hash(raw_companion_token),
            patient_id=patient.id,
            provider=pair.provider,
            expires_at=now() + timedelta(days=90),
        ))
        result["companionToken"] = raw_companion_token
    return result

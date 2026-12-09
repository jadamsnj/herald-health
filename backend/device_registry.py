"""Discover configured cloud adapters and verify link state using the patient's upstream identity."""
import os
from urllib.parse import urlsplit
from workspace_auth import public_url
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

import httpx
from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from models import DeviceConnection, Patient, WearableEnrollment, RoundsSourcePreference


class Provider(BaseModel):
    provider: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,36}$")
    name: str
    is_enabled: bool
    has_cloud_api: bool
    credentials_configured: bool


class RemoteConnection(BaseModel):
    provider: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,36}$")
    user_id: UUID
    status: Literal["active", "expired", "revoked"]
    last_synced_at: AwareDatetime | None = None


def ow_client():
    origin = os.getenv("OPEN_WEARABLES_URL", "")
    key = os.getenv("OPEN_WEARABLES_API_KEY", "")
    if not origin or not key:
        raise HTTPException(503, "Your clinic has not connected its wearable service yet. You can still complete a check-in.")
    return httpx.AsyncClient(base_url=origin.rstrip("/"), headers={"X-Open-Wearables-API-Key": key}, timeout=20, follow_redirects=False)


async def cloud_choices(client):
    response = await client.get("/api/v1/oauth/providers", params={"enabled_only": "true", "cloud_only": "true"})
    response.raise_for_status()
    return [{"id": p.provider, "name": p.name, "lane": "cloud_oauth"}
            for p in TypeAdapter(list[Provider]).validate_python(response.json())
            if p.is_enabled and p.has_cloud_api and p.credentials_configured]


async def verify_connections(db, client, enrollment):
    response = await client.get(f"/api/v1/users/{enrollment.user_id}/connections")
    response.raise_for_status()
    remote = TypeAdapter(list[RemoteConnection]).validate_python(response.json())
    statuses = {}
    remote_sync = {}
    for item in remote:
        if str(item.user_id) != str(enrollment.user_id) or item.provider in statuses:
            raise ValueError("Ambiguous upstream connection")
        statuses[item.provider] = item.status
        remote_sync[item.provider] = item.last_synced_at
    existing = (await db.scalars(select(DeviceConnection).where(
        DeviceConnection.patient_id == enrollment.patient_id))).all()
    for row in existing:
        if row.provider not in statuses:
            statuses[row.provider] = "pending" if row.status == "pending" else "revoked"
    for provider, status in statuses.items():
        stmt = insert(DeviceConnection).values(patient_id=enrollment.patient_id, provider=provider,
                                               status=status, checked_at=datetime.now(timezone.utc),
                                               provider_last_synced_at=remote_sync.get(provider))
        await db.execute(stmt.on_conflict_do_update(
            index_elements=["patient_id", "provider"],
            set_={"status": stmt.excluded.status, "checked_at": stmt.excluded.checked_at,
                  "provider_last_synced_at": stmt.excluded.provider_last_synced_at}))
    return {p for p, s in statuses.items() if s == "active"}


def display_state(status, latest_day, today, stopped):
    if stopped:
        return "Sharing stopped"
    if status == "expired":
        return "Reconnect required"
    if status == "revoked":
        return "Disconnected"
    if status == "pending":
        return "Sign-in started"
    if latest_day is None:
        return "Linked · waiting for first reading"
    if latest_day > today:
        return "Future-dated reading"
    if (today - latest_day).days > 1:
        return "Reading delayed"
    return "Readings received"


async def connection_rows(db, clinic_id: str, today: date, patient_id=None):
    query = (select(DeviceConnection, Patient.full_name, WearableEnrollment.revoked_at)
             .join(Patient, Patient.id == DeviceConnection.patient_id)
             .outerjoin(WearableEnrollment, WearableEnrollment.patient_id == Patient.id)
             .where(Patient.clinic_id == clinic_id, Patient.is_active.is_(True))
             .order_by(Patient.full_name, DeviceConnection.provider))
    if patient_id is not None:
        query = query.where(Patient.id == patient_id)
    rows = (await db.execute(query)).all()
    next_prefs = {}
    if patient_id is None and rows:
        prefs = (select(RoundsSourcePreference)
                 .join(Patient, Patient.id == RoundsSourcePreference.patient_id)
                 .where(Patient.clinic_id == clinic_id, RoundsSourcePreference.from_day <= today + timedelta(days=1))
                 .order_by(RoundsSourcePreference.from_day))
        next_prefs = {pref.patient_id: pref.provider for pref in await db.scalars(prefs)}
    return [{"patient_id": row.patient_id, "patient": name, "provider": row.provider,
             "status": display_state(row.status, row.latest_day, today, revoked),
             "can_import": not revoked and row.status == "active",
             "preferred_tomorrow": next_prefs.get(row.patient_id) == "ow:" + row.provider,
             "latest_day": row.latest_day, "checked_at": row.checked_at,
             "connection_status": "sharing_stopped" if revoked else row.status,
             "provider_last_synced_at": row.provider_last_synced_at}
            for row, name, revoked in rows]


MOBILE = {"apple": "Apple Health", "health_connect": "Health Connect"}


def configured_providers():
    origin = urlsplit(os.getenv("OPEN_WEARABLES_URL", ""))
    if not all(os.getenv(key, "").strip() for key in (
        "OPEN_WEARABLES_SDK_APP_ID", "OPEN_WEARABLES_SDK_APP_SECRET",
        "OPEN_WEARABLES_API_KEY", "OPEN_WEARABLES_WEBHOOK_SECRET"
    )):
        return set()
    if (origin.scheme != "https" or not origin.hostname or origin.username or origin.password
            or origin.path not in {"", "/"} or origin.query or origin.fragment or not public_url().startswith("https://")):
        return set()
    return MOBILE.keys() & {p.strip() for p in os.getenv("WINSLOW_MOBILE_PROVIDERS", "").split(",")}


async def mobile_options(client):
    enabled = configured_providers()
    if not enabled:
        return []
    result = await client.get("/api/v1/oauth/providers", params={"enabled_only": "true"})
    result.raise_for_status()
    return [{"id": p.provider, "name": MOBILE[p.provider], "lane": "mobile_hub"}
            for p in TypeAdapter(list[Provider]).validate_python(result.json())
            if p.provider in enabled and p.is_enabled]

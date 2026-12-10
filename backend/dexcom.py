"""Dexcom continuous glucose monitors (G6, G7, Stelo), through the Dexcom API v3.

The patient connects their own Dexcom account from the portal (OAuth 2.0, scope offline_access). Herald
stores the tokens encrypted, pulls estimated glucose values (EGVs) every hour, and keeps one summary per
local day using the international consensus CGM metrics: mean, SD and CV, time in range 70-180 mg/dL,
time below 70 and 54, time above 180, and GMI over 14 days. Raw readings are not stored.

Dexcom refresh tokens are single use: each refresh returns a new one, saved in the same transaction.

Setup: register an app at developer.dexcom.com, then set DEXCOM_CLIENT_ID, DEXCOM_CLIENT_SECRET,
DEXCOM_REDIRECT_URI (https://<clinic host>/api/v1/dexcom/callback) and DEXCOM_ENV (sandbox | production)."""
import json
import os
import secrets
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import mean, pstdev
from typing import Dict, List
from urllib.parse import urlencode

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from models import DexcomConnection, GlucoseDaily, Patient, SessionLocal, get_db
from patient_access import PatientDB, patient_session
from patient_portal import _zone
from workspace_auth import clinic_id, public_url, require_operator

router = APIRouter(tags=["Dexcom"])
BASES = {"sandbox": "https://sandbox-api.dexcom.com", "production": "https://api.dexcom.com"}
WINDOW = timedelta(days=7)
FIRST_PULL = timedelta(days=14)


def configured() -> bool:
    return all(os.getenv(k) for k in ("DEXCOM_CLIENT_ID", "DEXCOM_CLIENT_SECRET", "DEXCOM_REDIRECT_URI"))


def base_url() -> str:
    return BASES.get(os.getenv("DEXCOM_ENV", "sandbox"), BASES["sandbox"])


def _cipher():
    key = os.getenv("WINSLOW_TOKEN_KEY") or os.getenv("WINSLOW_DELIVERY_KEY")
    try:
        return Fernet(key.encode())
    except (AttributeError, ValueError) as error:
        raise HTTPException(503, "Configure WINSLOW_TOKEN_KEY before connecting Dexcom.") from error


def _state_signer():
    secret = os.getenv("WINSLOW_SESSION_SECRET", "")
    if len(secret) < 32:
        raise HTTPException(503, "Configure the session signing secret.")
    return URLSafeTimedSerializer(secret, salt="dexcom-oauth")


def _now():
    return datetime.now(timezone.utc)


def _save_tokens(conn: DexcomConnection, tokens: dict):
    conn.encrypted_tokens = _cipher().encrypt(json.dumps(
        {"access_token": tokens["access_token"], "refresh_token": tokens["refresh_token"]}).encode()).decode()
    conn.access_expires_at = _now() + timedelta(seconds=int(tokens.get("expires_in", 7200)) - 60)


async def _token_request(client: httpx.AsyncClient, **form):
    reply = await client.post(base_url() + "/v3/oauth2/token", data={
        "client_id": os.environ["DEXCOM_CLIENT_ID"], "client_secret": os.environ["DEXCOM_CLIENT_SECRET"], **form},
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    reply.raise_for_status()
    body = reply.json()
    if not body.get("access_token") or not body.get("refresh_token"):
        raise ValueError("Dexcom did not return tokens")
    return body


# ---------- daily summaries ----------

def summarize(records: List[dict], zone) -> Dict[date, dict]:
    days: Dict[date, List[float]] = defaultdict(list)
    for r in records:
        value, unit = r.get("value"), (r.get("unit") or "mg/dL")
        when = r.get("systemTime")
        if value is None or not when:
            continue
        value = float(value) * (18.0 if unit == "mmol/L" else 1.0)
        stamp = datetime.fromisoformat(when.replace("Z", "+00:00"))
        if stamp.tzinfo is None:  # receiver records carry no offset; systemTime is UTC
            stamp = stamp.replace(tzinfo=timezone.utc)
        days[stamp.astimezone(zone).date()].append(value)
    out = {}
    for day, values in days.items():
        n = len(values)
        pct = lambda test: round(100 * sum(1 for v in values if test(v)) / n, 1)
        out[day] = {"readings": n, "mean_mg_dl": round(mean(values), 1), "sd_mg_dl": round(pstdev(values), 1) if n > 1 else 0.0,
                    "time_in_range_pct": pct(lambda v: 70 <= v <= 180), "time_below_pct": pct(lambda v: v < 70),
                    "time_very_low_pct": pct(lambda v: v < 54), "time_above_pct": pct(lambda v: v > 180),
                    "min_mg_dl": min(values), "max_mg_dl": max(values)}
    return out


def gmi(mean_mg_dl: float) -> float:
    """Glucose management indicator (%), Bergenstal 2018."""
    return round(3.31 + 0.02392 * mean_mg_dl, 1)


async def ensure_access(db, conn: DexcomConnection, client: httpx.AsyncClient):
    """Returns usable tokens, refreshing first if needed. Run in its own transaction: Dexcom refresh tokens
    are single use, so the new one must be committed even if the data pull that follows fails."""
    try:
        tokens = json.loads(_cipher().decrypt(conn.encrypted_tokens.encode()))
    except InvalidToken:
        conn.status, conn.last_error = "needs_reconnect", "Tokens can't be decrypted"
        return None
    if conn.access_expires_at > _now():
        return tokens
    try:
        fresh = await _token_request(client, grant_type="refresh_token", refresh_token=tokens["refresh_token"])
    except httpx.HTTPStatusError as error:
        if error.response.status_code in (400, 401):
            conn.status, conn.last_error = "needs_reconnect", "Dexcom sign-in expired"
            return None
        raise
    _save_tokens(conn, fresh)
    return fresh


async def sync_connection(db, conn: DexcomConnection, client: httpx.AsyncClient, tokens: dict):
    end = _now()
    start = conn.synced_through or (end - FIRST_PULL)
    records = []
    cursor = start
    while cursor < end:
        stop = min(cursor + WINDOW, end)
        reply = await client.get(base_url() + "/v3/users/self/egvs", headers={"Authorization": "Bearer " + tokens["access_token"]},
                                 params={"startDate": cursor.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
                                         "endDate": stop.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")})
        if reply.status_code == 401:
            conn.status, conn.last_error = "needs_reconnect", "Dexcom sign-in expired"
            return 0
        reply.raise_for_status()
        records.extend(reply.json().get("records") or [])
        cursor = stop
    zone = _zone()
    # Recompute whole days: re-read from the start of the first touched local day.
    touched = summarize(records, zone)
    if touched and conn.synced_through:
        first_day = min(touched)
        day_start = datetime.combine(first_day, datetime.min.time(), zone)
        if day_start < start:
            again = await client.get(base_url() + "/v3/users/self/egvs", headers={"Authorization": "Bearer " + tokens["access_token"]},
                                     params={"startDate": day_start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S"),
                                             "endDate": start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")})
            if again.status_code == 200:
                touched = summarize(records + (again.json().get("records") or []), zone)
    for day, stats in touched.items():
        values = {"clinic_id": conn.clinic_id, "patient_id": conn.patient_id, "day": day, "source": "dexcom",
                  "updated_at": _now(), **stats}
        stmt = insert(GlucoseDaily).values(**values)
        await db.execute(stmt.on_conflict_do_update(constraint="uq_glucose_patient_day",
                                                    set_={k: stmt.excluded[k] for k in values if k not in ("patient_id", "day")}))
    conn.synced_through, conn.status, conn.last_error = end, "active", None
    return len(touched)


async def sync_all(clinic: str):
    if not configured():
        return {"status": "not_configured"}
    result = {"status": "synced", "connections": 0, "days": 0, "failed": 0}
    async with httpx.AsyncClient(timeout=30) as client:
        async with SessionLocal() as db:
            ids = (await db.scalars(select(DexcomConnection.patient_id).where(
                DexcomConnection.clinic_id == clinic, DexcomConnection.status == "active"))).all()
        for pid in ids:
            result["connections"] += 1
            try:
                async with SessionLocal.begin() as db:
                    conn = await db.scalar(select(DexcomConnection).where(DexcomConnection.patient_id == pid)
                                           .with_for_update(skip_locked=True))
                    tokens = await ensure_access(db, conn, client) if conn else None
                if not tokens:
                    continue
                async with SessionLocal.begin() as db:
                    conn = await db.scalar(select(DexcomConnection).where(DexcomConnection.patient_id == pid)
                                           .with_for_update(skip_locked=True))
                    if conn:
                        result["days"] += await sync_connection(db, conn, client, tokens)
            except (httpx.HTTPError, ValueError, KeyError):
                result["failed"] += 1
    return result


async def scheduled_sync():
    await sync_all(clinic_id())


# ---------- patient connect / disconnect ----------

@router.get("/api/v1/patient/dexcom")
async def dexcom_status(db: PatientDB, patient=Depends(patient_session)):
    conn = await db.get(DexcomConnection, patient.id)
    latest = await db.scalar(select(GlucoseDaily).where(GlucoseDaily.patient_id == patient.id)
                             .order_by(GlucoseDaily.day.desc()).limit(1))
    return {"available": configured(), "status": conn.status if conn else "not_connected",
            "synced_through": conn.synced_through.isoformat() if conn and conn.synced_through else None,
            "latest_day": None if not latest else {"day": latest.day.isoformat(), "time_in_range_pct": latest.time_in_range_pct,
                                                   "mean_mg_dl": latest.mean_mg_dl}}


@router.post("/api/v1/patient/dexcom/connect")
async def start_connect(patient=Depends(patient_session)):
    if not configured():
        raise HTTPException(503, "Dexcom isn't set up for this clinic yet.")
    state = _state_signer().dumps({"p": patient.id, "n": secrets.token_urlsafe(8)})
    query = urlencode({"client_id": os.environ["DEXCOM_CLIENT_ID"], "redirect_uri": os.environ["DEXCOM_REDIRECT_URI"],
                       "response_type": "code", "scope": "offline_access", "state": state})
    return {"authorize_url": f"{base_url()}/v3/oauth2/login?{query}"}


@router.get("/api/v1/dexcom/callback", include_in_schema=False)
async def callback(request: Request, code: str = "", state: str = "", error: str = "", db: AsyncSession = Depends(get_db)):
    done = public_url() + "/portal?dexcom="
    if error or not code:
        return RedirectResponse(done + "cancelled", status_code=303)
    try:
        data = _state_signer().loads(state, max_age=900)
    except (BadSignature, SignatureExpired):
        return RedirectResponse(done + "expired", status_code=303)
    patient = await db.get(Patient, data.get("p"))
    if not patient or not patient.is_active or patient.clinic_id != clinic_id():
        return RedirectResponse(done + "expired", status_code=303)
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            tokens = await _token_request(client, grant_type="authorization_code", code=code,
                                          redirect_uri=os.environ["DEXCOM_REDIRECT_URI"])
    except (httpx.HTTPError, ValueError):
        return RedirectResponse(done + "failed", status_code=303)
    conn = await db.get(DexcomConnection, patient.id)
    if not conn:
        conn = DexcomConnection(patient_id=patient.id, clinic_id=patient.clinic_id, connected_at=_now(), status="active",
                                encrypted_tokens="", access_expires_at=_now())
        db.add(conn)
    conn.status, conn.connected_at, conn.synced_through, conn.last_error = "active", _now(), None, None
    _save_tokens(conn, tokens)
    request.state.patient_id = patient.id  # access log
    return RedirectResponse(done + "connected", status_code=303)


@router.post("/api/v1/patient/dexcom/disconnect")
async def disconnect(db: PatientDB, patient=Depends(patient_session)):
    conn = await db.get(DexcomConnection, patient.id)
    if conn:
        await db.delete(conn)  # readings already summarized stay in the record
    return {"status": "disconnected"}


# ---------- staff ----------

@router.get("/api/v1/doctor/patients/{patient_id}/glucose")
async def patient_glucose(patient_id: str, request: Request, days: int = 14, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    if not 1 <= days <= 90:
        raise HTTPException(422, "Choose between 1 and 90 days.")
    patient = await db.scalar(select(Patient).where(Patient.id == patient_id, Patient.clinic_id == staff["clinic_id"]))
    if not patient:
        raise HTTPException(404, "Patient not found in this clinic.")
    since = datetime.now(_zone()).date() - timedelta(days=days - 1)
    rows = (await db.scalars(select(GlucoseDaily).where(GlucoseDaily.patient_id == patient_id, GlucoseDaily.day >= since)
                             .order_by(GlucoseDaily.day))).all()
    conn = await db.get(DexcomConnection, patient_id)
    summary = None
    if rows:
        total = sum(r.readings for r in rows)
        weighted = lambda attr: round(sum(getattr(r, attr) * r.readings for r in rows) / total, 1)
        avg = weighted("mean_mg_dl")
        summary = {"days_with_data": len(rows), "mean_mg_dl": avg, "gmi_pct": gmi(avg),
                   "time_in_range_pct": weighted("time_in_range_pct"), "time_below_pct": weighted("time_below_pct"),
                   "time_very_low_pct": weighted("time_very_low_pct"), "time_above_pct": weighted("time_above_pct"),
                   "cv_pct": round(100 * mean(r.sd_mg_dl for r in rows) / avg, 1) if avg else None,
                   "wear_pct": round(100 * total / (len(rows) * 288), 1)}
    return {"connection": None if not conn else {"status": conn.status, "connected_at": conn.connected_at.isoformat(),
                                                 "synced_through": conn.synced_through.isoformat() if conn.synced_through else None,
                                                 "last_error": conn.last_error},
            "summary": summary,
            "targets": {"time_in_range_pct": 70, "time_below_pct": 4, "time_very_low_pct": 1, "cv_pct": 36},
            "days": [{"day": r.day.isoformat(), "mean_mg_dl": r.mean_mg_dl, "time_in_range_pct": r.time_in_range_pct,
                      "time_below_pct": r.time_below_pct, "time_above_pct": r.time_above_pct, "readings": r.readings} for r in rows]}


@router.post("/api/v1/jobs/sync-dexcom")
async def sync_job():
    return await sync_all(clinic_id())

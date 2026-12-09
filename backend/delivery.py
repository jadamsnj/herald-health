"""Encrypted transactional outbox; provider acceptance is not confirmed delivery."""
import asyncio
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone

import boto3
import httpx
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import async_sessionmaker

from models import DeliveryOutbox, SessionLocal
from workspace_auth import demo_mode

MAX_RATE_LIMIT_ATTEMPTS = 3
STALE_IN_FLIGHT_SECONDS = 120
SES_THROTTLE_CODES = {
    "Throttling",
    "ThrottlingException",
    "TooManyRequestsException",
    "LimitExceededException",
}


def enabled():
    return os.getenv("WINSLOW_DELIVERY_ENABLED") == "true" and not demo_mode()


def cipher():
    try:
        return Fernet(os.environ["WINSLOW_DELIVERY_KEY"].encode())
    except (KeyError, ValueError) as error:
        raise HTTPException(503, "Configure the delivery encryption key before enabling messages.") from error


async def enqueue(db, key, channel, recipient, subject, message, expires_at=None):
    if not enabled():
        raise HTTPException(503, "External messaging is disabled. Copy the private invitation instead.")
    if channel == "sms" and not all(os.getenv(k) for k in ("TELNYX_API_KEY", "TELNYX_FROM")):
        raise HTTPException(503, "SMS delivery is not configured.")
    if channel == "email" and not os.getenv("SES_FROM_EMAIL"):
        raise HTTPException(503, "Email delivery is not configured.")
    payload = cipher().encrypt(json.dumps({
        "recipient": recipient,
        "subject": subject,
        "message": message,
        "expires_at": (expires_at or datetime.now(timezone.utc) + timedelta(hours=24)).isoformat(),
    }).encode()).decode()
    delivery_id = hashlib.sha256(key.encode()).hexdigest()
    await db.execute(insert(DeliveryOutbox).values(id=delivery_id, channel=channel, encrypted_payload=payload)
                     .on_conflict_do_nothing())
    return delivery_id


def send_email(payload):
    client = boto3.client("sesv2", region_name=os.getenv("AWS_REGION", "us-east-2"),
                          config=Config(connect_timeout=10, read_timeout=20, retries={"max_attempts": 0}))
    try:
        result = client.send_email(
            FromEmailAddress=os.environ["SES_FROM_EMAIL"],
            Destination={"ToAddresses": [payload["recipient"]]},
            Content={"Simple": {"Subject": {"Data": payload["subject"]}, "Body": {"Text": {"Data": payload["message"]}}}},
        )
        return result["MessageId"]
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            close()


def _is_rate_limited(exc: Exception) -> bool:
    if isinstance(exc, httpx.HTTPStatusError) and exc.response is not None:
        return exc.response.status_code == 429
    if isinstance(exc, ClientError):
        code = exc.response.get("Error", {}).get("Code", "")
        return code in SES_THROTTLE_CODES
    return False


async def _transmit(row_id: str, channel: str, encrypted_payload: str, attempts: int):
    try:
        payload = json.loads(cipher().decrypt(encrypted_payload.encode()))
        if datetime.fromisoformat(payload["expires_at"]) <= datetime.now(timezone.utc):
            return "EXPIRED", None, None, "expired"
        if channel == "email":
            provider_id = await asyncio.to_thread(send_email, payload)
        else:
            async with httpx.AsyncClient(timeout=20) as client:
                response = await client.post(
                    "https://api.telnyx.com/v2/messages",
                    headers={"Authorization": "Bearer " + os.environ["TELNYX_API_KEY"], "Idempotency-Key": row_id},
                    json={"from": os.environ["TELNYX_FROM"], "to": payload["recipient"], "text": payload["message"]},
                )
                response.raise_for_status()
                provider_id = response.json()["data"]["id"]
        return "ACCEPTED", provider_id, None, "accepted"
    except (httpx.TimeoutException, httpx.NetworkError, BotoCoreError):
        return "UNKNOWN", None, "TRANSPORT_OUTCOME_UNKNOWN", "unknown"
    except (httpx.HTTPStatusError, ClientError, InvalidToken, ValueError, KeyError, HTTPException) as exc:
        if _is_rate_limited(exc) and attempts < MAX_RATE_LIMIT_ATTEMPTS:
            return "PENDING", None, "RATE_LIMITED_RETRY_PENDING", None
        return "FAILED", None, "PROVIDER_OR_CONFIGURATION_ERROR", "failed"


async def _recover_stale_in_flight():
    now_ts = int(datetime.now(timezone.utc).timestamp())
    async with SessionLocal.begin() as db:
        stale_rows = (await db.scalars(
            select(DeliveryOutbox).where(DeliveryOutbox.status == "DISPATCHING").with_for_update(skip_locked=True)
        )).all()
        for row in stale_rows:
            marker = row.error_code or ""
            if marker.startswith("IN_FLIGHT:"):
                try:
                    started_ts = int(marker.split(":", 1)[1])
                except ValueError:
                    started_ts = 0
                if now_ts - started_ts < STALE_IN_FLIGHT_SECONDS:
                    continue
            row.status = "UNKNOWN"
            row.error_code = "TRANSPORT_OUTCOME_UNKNOWN"


async def dispatch(limit=25):
    if not enabled():
        return {"status": "disabled"}

    counts = {"accepted": 0, "failed": 0, "unknown": 0, "expired": 0}
    attempted_ids: set[str] = set()
    two_phase_db = isinstance(SessionLocal, async_sessionmaker)

    if two_phase_db:
        await _recover_stale_in_flight()

    for _ in range(limit):
        if two_phase_db:
            async with SessionLocal.begin() as db:
                stmt = select(DeliveryOutbox).where(DeliveryOutbox.status == "PENDING")
                if attempted_ids:
                    stmt = stmt.where(DeliveryOutbox.id.notin_(attempted_ids))
                row = await db.scalar(stmt.order_by(DeliveryOutbox.created_at).with_for_update(skip_locked=True).limit(1))
                if row is None:
                    break
                row.attempts += 1
                row.status = "DISPATCHING"
                row.error_code = f"IN_FLIGHT:{int(datetime.now(timezone.utc).timestamp())}"
                row_id, channel, enc_payload, attempts = row.id, row.channel, row.encrypted_payload, row.attempts
                attempted_ids.add(row_id)

            new_status, provider_id, error_code, bucket = await _transmit(row_id, channel, enc_payload, attempts)

            async with SessionLocal.begin() as db:
                target = await db.get(DeliveryOutbox, row_id)
                if target is not None:
                    target.status = new_status
                    target.provider_id = provider_id
                    target.error_code = error_code
            if bucket:
                counts[bucket] += 1
        else:
            async with SessionLocal.begin() as db:
                stmt = select(DeliveryOutbox).where(DeliveryOutbox.status == "PENDING")
                if attempted_ids:
                    stmt = stmt.where(DeliveryOutbox.id.notin_(attempted_ids))
                row = await db.scalar(stmt.order_by(DeliveryOutbox.created_at).with_for_update(skip_locked=True).limit(1))
                if row is None or row.id in attempted_ids:
                    break
                attempted_ids.add(row.id)
                row.attempts += 1
                new_status, provider_id, error_code, bucket = await _transmit(
                    row.id, row.channel, row.encrypted_payload, row.attempts
                )
                row.status = new_status
                if provider_id is not None:
                    row.provider_id = provider_id
                if error_code is not None:
                    row.error_code = error_code
                if bucket:
                    counts[bucket] += 1

    return counts

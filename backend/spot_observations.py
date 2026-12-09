"""Immutable, attributed spot measurements for clinician review."""
import hashlib
import json
import os
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from models import Patient, SessionLocal, SpotObservation, WearableEnrollment, WebhookRetryWindow, get_db
from wearable_observations import pages
from workspace_auth import check_origin, require_operator


router = APIRouter(prefix="/api/v1/doctor/patients", tags=["Spot observations"])
Text = Annotated[str, Field(min_length=1, max_length=160)]
Measurement = Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)]

_MAX_AGGREGATE_ONLY_ATTEMPTS = 3


def _window_digest(key: tuple[str, str, str, str, str]) -> str:
    return hashlib.sha256(json.dumps(list(key)).encode()).hexdigest()


async def _track_aggregate_only_attempt(key: tuple[str, str, str, str, str]) -> int:
    """Count this attempt in its own committed transaction: the caller's transaction is
    usually rolled back by the 503 that asks Svix to retry, which would lose the count."""
    stmt = insert(WebhookRetryWindow).values(window_key=_window_digest(key), attempts=1,
                                             updated_at=datetime.now(timezone.utc))
    stmt = stmt.on_conflict_do_update(
        index_elements=["window_key"],
        set_={"attempts": WebhookRetryWindow.attempts + 1, "updated_at": stmt.excluded.updated_at})
    async with SessionLocal.begin() as counter:
        return await counter.scalar(stmt.returning(WebhookRetryWindow.attempts))


async def _clear_attempts(db, key: tuple[str, str, str, str, str]) -> None:
    await db.execute(delete(WebhookRetryWindow).where(WebhookRetryWindow.window_key == _window_digest(key)))


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    provider: Text
    writer: Text | None = None
    device_model: Text | None = None
    device_id: Text | None = None
    device_type: Text | None = None


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    event_id: Text
    kind: Literal["blood_pressure", "weight"]
    measured_at: AwareDatetime
    source: Source
    unit: Literal["mmHg", "kg", "lb"]
    quality: Text | None = None
    systolic: Measurement | None = None
    diastolic: Measurement | None = None
    weight: Measurement | None = None

    @field_validator("measured_at", mode="before")
    @classmethod
    def explicit_instant(cls, value):
        if isinstance(value, datetime):
            return value
        if not isinstance(value, str) or not re.fullmatch(
            r"\d{4}-\d{2}-\d{2}[Tt ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?(?:[Zz]|[+-]\d{2}:\d{2})",
            value,
        ):
            raise ValueError("Provide an ISO timestamp with an explicit UTC offset and up to six fractional digits.")
        return value

    @model_validator(mode="after")
    def validate_measurement(self):
        if self.kind == "blood_pressure":
            if self.unit != "mmHg" or self.systolic is None or self.diastolic is None or self.weight is not None:
                raise ValueError("Provide one paired systolic and diastolic observation in mmHg.")
            if self.systolic <= self.diastolic:
                raise ValueError("Systolic pressure must exceed diastolic pressure.")
        elif self.unit == "mmHg" or self.weight is None or self.systolic is not None or self.diastolic is not None:
            raise ValueError("Provide one weight in kg or lb.")
        return self


async def record(db, patient, origin, item):
    payload = item.model_dump(mode="json")
    identity = [patient.clinic_id, patient.id, origin, payload["source"], item.event_id]
    key = hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    result = await db.scalar(insert(SpotObservation).values(
        id=key, patient_id=patient.id, clinic_id=patient.clinic_id, origin=origin,
        measured_at=item.measured_at, observation=payload
    ).on_conflict_do_nothing(index_elements=["id"]).returning(SpotObservation.id))
    if result:
        if item.kind == "blood_pressure":
            from bp_alerts import on_blood_pressure
            await on_blood_pressure(db, patient, key, payload)
        return "recorded"
    previous = await db.get(SpotObservation, key)
    if previous is None or previous.observation != payload:
        raise HTTPException(409, "Conflicting values for an existing source event.")
    return "already_recorded"


def chart_record(row):
    payload = dict(row.observation)
    payload.pop("event_id")
    source = dict(payload["source"])
    device_id = source.pop("device_id", None)
    source["device_key"] = hashlib.sha256(json.dumps(
        [row.patient_id, row.origin, source["provider"], device_id]).encode()).hexdigest()[:16] if device_id else None
    return {**payload, "source": source, "id": row.id, "origin": row.origin, "received_at": row.received_at}


async def clinic_patient(db, patient_id, clinic_id):
    patient = await db.scalar(select(Patient).where(
        Patient.id == patient_id, Patient.clinic_id == clinic_id, Patient.is_active.is_(True)))
    if not patient:
        raise HTTPException(404, "Patient not found in this clinic.")
    return patient


@router.post("/{patient_id}/spot-observations")
async def submit(patient_id: str, item: Observation, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    check_origin(request)
    patient = await clinic_patient(db, patient_id, staff["clinic_id"])
    consent = await db.scalar(select(WearableEnrollment).where(
        WearableEnrollment.patient_id == patient.id, WearableEnrollment.clinic_id == patient.clinic_id
    ).with_for_update())
    if consent is None or consent.revoked_at:
        raise HTTPException(403, "Active patient sharing consent is required.")
    return {"status": await record(db, patient, "direct", item)}


@router.get("/{patient_id}/spot-observations")
async def read(patient_id: str, as_of: date, request: Request, since: date | None = None,
               limit: int = Query(25, ge=1, le=100), offset: int = Query(0, ge=0), db: AsyncSession = Depends(get_db)):
    patient = await clinic_patient(db, patient_id, require_operator(request)["clinic_id"])
    if (since and since > as_of) or as_of == date.max:
        raise HTTPException(422, "Choose an ordered and representable date range.")
    zone = ZoneInfo(os.getenv("WINSLOW_TIMEZONE", "America/New_York"))
    query = select(SpotObservation).where(
        SpotObservation.patient_id == patient.id, SpotObservation.clinic_id == patient.clinic_id,
        SpotObservation.measured_at < datetime.combine(as_of + timedelta(days=1), time.min, zone))
    if since:
        query = query.where(SpotObservation.measured_at >= datetime.combine(since, time.min, zone))
    rows = (await db.scalars(query.order_by(SpotObservation.measured_at.desc(), SpotObservation.id.desc())
                             .offset(offset).limit(limit + 1))).all()
    return {"observations": [chart_record(row) for row in rows[:limit]], "has_more": len(rows) > limit}


class RawWeightSource(BaseModel):
    provider: Text
    source: Text | None = None
    device: Text | None = None
    device_type: Text | None = None
    device_id: Text | None = None


class RawWeight(BaseModel):
    type: Literal["weight"]
    unit: Literal["kg", "lb"]
    timestamp: AwareDatetime
    zone_offset: str | None = Field(None, pattern=r"^(Z|[+-][0-9]{2}:[0-5][0-9])$")
    source: RawWeightSource
    value: Measurement
    is_daily_total: bool | None = None
    window_seconds: int | None = None
    period_end: AwareDatetime | None = None
    computed_by: str | None = None
    stats: dict | None = None


async def import_weights(db, client, patient, event):
    start, end = event.start_time, event.end_time
    if end < start or end - start > timedelta(days=32) or end.year == 9999:
        raise HTTPException(422, "Invalid weight notification time range.")
    params = {"provider": event.provider, "source_selection": "all", "resolution": "raw",
              "types": "weight", "start_time": start.isoformat(),
              "end_time": (end + timedelta(microseconds=1)).isoformat(), "limit": 100}
    recorded, matched, skipped_aggregates = 0, 0, 0
    window_key = (patient.clinic_id, patient.id, event.provider, start.isoformat(), end.isoformat())

    async for raw in pages(client, f"/api/v1/users/{event.user_id}/timeseries", params):
        row = RawWeight.model_validate(raw)
        if row.source.provider != event.provider or not start <= row.timestamp <= end:
            raise ValueError("Provider or timestamp outside the requested raw weight series.")
        if row.is_daily_total or any(v is not None for v in (row.window_seconds, row.period_end, row.stats, row.computed_by)):
            skipped_aggregates += 1
            continue
        when = row.timestamp
        if row.zone_offset is not None:
            zone = datetime.fromisoformat("2000-01-01T00:00:00" + row.zone_offset).tzinfo
            when = when.astimezone(zone)
        source = Source(provider=row.source.provider, writer=row.source.source, device_model=row.source.device,
                        device_type=row.source.device_type, device_id=row.source.device_id)
        item = Observation(kind="weight", event_id=when.astimezone(timezone.utc).isoformat(), measured_at=when,
                           source=source, unit=row.unit, weight=row.value)
        matched += 1
        recorded += (await record(db, patient, "open_wearables", item)) == "recorded"

    if matched:
        await _clear_attempts(db, window_key)
        return {"status": "spot_observations_synced", "recorded": recorded, "matched": matched}

    if skipped_aggregates > 0 and await _track_aggregate_only_attempt(window_key) >= _MAX_AGGREGATE_ONLY_ATTEMPTS:
        await _clear_attempts(db, window_key)
        return {"status": "spot_observations_synced", "recorded": 0, "matched": 0}

    raise HTTPException(503, "No eligible raw weight is available yet. Retry delivery.")


class RawBloodPressure(BaseModel):
    type: Literal["blood_pressure_systolic", "blood_pressure_diastolic"]
    unit: Literal["mmHg"]
    timestamp: AwareDatetime
    zone_offset: str | None = Field(None, pattern=r"^(Z|[+-][0-9]{2}:[0-5][0-9])$")
    source: RawWeightSource
    value: Measurement
    is_daily_total: bool | None = None
    window_seconds: int | None = None
    period_end: AwareDatetime | None = None
    computed_by: str | None = None
    stats: dict | None = None


async def import_blood_pressure(db, client, patient, event):
    """Deterministically pairs Open Wearables systolic + diastolic cuff samples by exact source + instant."""
    start, end = event.start_time, event.end_time
    if end < start or end - start > timedelta(days=32) or end.year == 9999:
        raise HTTPException(422, "Invalid blood pressure notification time range.")

    params = {
        "provider": event.provider,
        "source_selection": "all",
        "resolution": "raw",
        "types": "blood_pressure_systolic,blood_pressure_diastolic",
        "start_time": start.isoformat(),
        "end_time": (end + timedelta(microseconds=1)).isoformat(),
        "limit": 100,
    }

    buckets: dict[tuple, dict[str, set[float] | object]] = {}
    skipped_aggregates = 0
    window_key = (patient.clinic_id, patient.id, f"bp:{event.provider}", start.isoformat(), end.isoformat())

    async for raw in pages(client, f"/api/v1/users/{event.user_id}/timeseries", params):
        row = RawBloodPressure.model_validate(raw)
        if row.source.provider != event.provider or not start <= row.timestamp <= end:
            raise ValueError("Provider or timestamp outside the requested raw blood pressure series.")
        if row.is_daily_total or any(v is not None for v in (row.window_seconds, row.period_end, row.stats, row.computed_by)):
            skipped_aggregates += 1
            continue

        utc_instant = row.timestamp.astimezone(timezone.utc)
        pair_key = (
            row.source.provider,
            row.source.source,
            row.source.device,
            row.source.device_type,
            row.source.device_id,
            utc_instant,
        )
        bucket = buckets.setdefault(pair_key, {"sys": set(), "dia": set(), "row": row})
        if row.type == "blood_pressure_systolic":
            bucket["sys"].add(row.value)  # type: ignore[union-attr]
        else:
            bucket["dia"].add(row.value)  # type: ignore[union-attr]

    recorded, matched, incomplete_or_ambiguous = 0, 0, 0

    for (_, _, _, _, _, utc_instant), bucket in sorted(buckets.items(), key=lambda item: item[0][5]):
        sys_vals: set[float] = bucket["sys"]  # type: ignore[assignment]
        dia_vals: set[float] = bucket["dia"]  # type: ignore[assignment]
        sample: RawBloodPressure = bucket["row"]  # type: ignore[assignment]

        if len(sys_vals) != 1 or len(dia_vals) != 1:
            incomplete_or_ambiguous += 1
            continue

        systolic = next(iter(sys_vals))
        diastolic = next(iter(dia_vals))
        if systolic <= diastolic:
            incomplete_or_ambiguous += 1
            continue

        when = sample.timestamp
        if sample.zone_offset is not None:
            zone = datetime.fromisoformat("2000-01-01T00:00:00" + sample.zone_offset).tzinfo
            when = when.astimezone(zone)

        source = Source(
            provider=sample.source.provider,
            writer=sample.source.source,
            device_model=sample.source.device,
            device_type=sample.source.device_type,
            device_id=sample.source.device_id,
        )
        item = Observation(
            kind="blood_pressure",
            event_id=f"bp:{utc_instant.isoformat()}",
            measured_at=when,
            source=source,
            unit="mmHg",
            systolic=systolic,
            diastolic=diastolic,
        )
        matched += 1
        recorded += (await record(db, patient, "open_wearables", item)) == "recorded"

    # One durable count per delivery that is still waiting on aggregates or the other half of a pair.
    waiting = incomplete_or_ambiguous > 0 or (skipped_aggregates > 0 and not matched)
    attempts = await _track_aggregate_only_attempt(window_key) if waiting else 0
    if incomplete_or_ambiguous > 0 and attempts < _MAX_AGGREGATE_ONLY_ATTEMPTS:
        raise HTTPException(503, "Awaiting companion systolic/diastolic sample for cuff event. Retry delivery.")

    if matched:
        await _clear_attempts(db, window_key)
        return {"status": "spot_observations_synced", "recorded": recorded, "matched": matched}

    if waiting and attempts >= _MAX_AGGREGATE_ONLY_ATTEMPTS:
        await _clear_attempts(db, window_key)
        return {"status": "spot_observations_synced", "recorded": 0, "matched": 0}

    raise HTTPException(503, "No eligible raw blood pressure pair is available yet. Retry delivery.")

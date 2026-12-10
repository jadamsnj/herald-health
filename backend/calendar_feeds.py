"""Google and Outlook calendars as a schedule source for the visit prep brief.

Clinics that book visits in Google Calendar or Outlook (rather than an EHR) connect each clinician's
calendar once, by pasting its private iCalendar address:
- Google Calendar: Settings > the calendar > Integrate calendar > "Secret address in iCal format".
- Outlook / Microsoft 365: Settings > Calendar > Shared calendars > Publish a calendar > ICS link.

Herald reads that address on every schedule sync (06:30 prepare run and /api/v1/jobs/sync-schedule) and
on demand. The address works like a password, so it is stored encrypted and never shown again.

Matching rule, same as every other source: an event becomes a visit only when it carries the patient's
MRN (for example "BP follow-up MRN 448812") and that MRN is linked to a Herald patient. Events without
an MRN are skipped, never matched by name. Visits that disappear from the calendar are marked cancelled."""
import hashlib
import os
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional
from urllib.parse import urlparse

import httpx
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from models import CalendarFeed, ClinicAppointment, get_db
from visit_prep import ParsedVisit, _zone, store_visit
from workspace_auth import require_operator

router = APIRouter(prefix="/api/v1/doctor/me/calendar-feeds", tags=["Clinic schedule & visit prep"])

PROVIDER_HOSTS = {
    "calendar.google.com": "google",
    "outlook.office365.com": "outlook",
    "outlook.office.com": "outlook",
    "outlook.live.com": "outlook",
}
MAX_BYTES = 5 * 1024 * 1024
DEFAULT_MRN_PATTERN = r"\bMRN[\s:#-]*([A-Za-z0-9][A-Za-z0-9-]{2,31})\b"


def _cipher() -> Fernet:
    key = os.getenv("WINSLOW_CALENDAR_KEY") or os.getenv("WINSLOW_DELIVERY_KEY")
    try:
        return Fernet(key.encode())
    except (AttributeError, ValueError) as error:
        raise HTTPException(503, "Configure WINSLOW_CALENDAR_KEY before connecting calendars.") from error


def _provider_for(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    extra = {h.strip().lower() for h in os.getenv("WINSLOW_CALENDAR_HOSTS", "").split(",") if h.strip()}
    if parsed.scheme != "https" or parsed.username or parsed.port not in (None, 443):
        raise HTTPException(422, "Paste the calendar's https iCalendar (ICS) address.")
    if host in PROVIDER_HOSTS:
        return PROVIDER_HOSTS[host]
    if host in extra:
        return "ics"
    raise HTTPException(422, "Use the private iCal address from Google Calendar or Outlook.")


def _mrn_pattern():
    return re.compile(os.getenv("WINSLOW_CALENDAR_MRN_PATTERN", DEFAULT_MRN_PATTERN), re.IGNORECASE)


async def fetch_ics(url: str) -> bytes:
    _provider_for(url)  # re-check on every fetch: env allowlists can change
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
        async with client.stream("GET", url, headers={"Accept": "text/calendar"}) as response:
            if response.status_code != 200:
                raise HTTPException(502, f"The calendar answered HTTP {response.status_code}. Check the address.")
            body = b""
            async for chunk in response.aiter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise HTTPException(502, "The calendar is too large to read.")
    if b"BEGIN:VCALENDAR" not in body[:2048]:
        raise HTTPException(502, "That address did not return a calendar.")
    return body


def parse_events(ics: bytes, first_day: date, days: int, zone, feed_id: str):
    """Yields (ParsedVisit or None, reason) for every timed event occurrence in the window."""
    import icalendar
    import recurring_ical_events

    try:
        calendar = icalendar.Calendar.from_ical(ics)
    except ValueError as error:
        raise HTTPException(502, "The calendar could not be read.") from error
    start = datetime.combine(first_day, time.min, zone)
    end = datetime.combine(first_day + timedelta(days=days), time.min, zone)
    pattern = _mrn_pattern()
    for event in recurring_ical_events.of(calendar).between(start, end):
        begin = event.get("DTSTART").dt if event.get("DTSTART") else None
        if not isinstance(begin, datetime):
            yield None, "all_day"
            continue
        if begin.tzinfo is None:
            begin = begin.replace(tzinfo=zone)
        finish = event.get("DTEND").dt if event.get("DTEND") else None
        if isinstance(finish, datetime) and finish.tzinfo is None:
            finish = finish.replace(tzinfo=zone)
        minutes = int((finish - begin).total_seconds() // 60) if isinstance(finish, datetime) else 20
        summary, description = str(event.get("SUMMARY") or ""), str(event.get("DESCRIPTION") or "")
        match = pattern.search(summary) or pattern.search(description)
        if not match:
            yield None, "no_mrn"
            continue
        uid = str(event.get("UID") or summary)
        occurrence = hashlib.sha256(f"{feed_id}|{uid}|{begin.astimezone(timezone.utc).isoformat()}".encode()).hexdigest()[:40]
        visit_type = re.sub(r"\s+", " ", pattern.sub("", summary)).strip(" -–·,|") or "Calendar visit"
        status = "cancelled" if str(event.get("STATUS") or "").upper() == "CANCELLED" else "booked"
        yield ParsedVisit(appointment_id=occurrence, patient_ref=match.group(1), start=begin,
                          duration_minutes=max(5, min(minutes, 240)), visit_type=visit_type[:120], status=status,
                          room_label=(str(event.get("LOCATION") or "")[:40] or None)), "event"


async def sync_feed(db, feed: CalendarFeed, first_day: date, days: int = 2):
    try:
        url = _cipher().decrypt(feed.encrypted_url.encode()).decode()
    except InvalidToken as error:
        raise HTTPException(503, "The calendar address can't be decrypted. Connect the calendar again.") from error
    zone = _zone()
    source = f"cal:{feed.id}"
    result = {"events": 0, "scheduled": 0, "cancelled": 0, "unmatched_mrns": [], "skipped_no_mrn": 0,
              "skipped_all_day": 0}
    seen = []
    for visit, reason in parse_events(await fetch_ics(url), first_day, days, zone, feed.id):
        result["events"] += 1
        if visit is None:
            result["skipped_no_mrn" if reason == "no_mrn" else "skipped_all_day"] += 1
            continue
        stored = await store_visit(db, feed.clinic_id, "mrn", visit, source,
                                   clinician=(feed.clinician_id, feed.clinician_name))
        if stored["status"] == "scheduled":
            seen.append(stored["appointment_id"])
            result["cancelled" if visit.status == "cancelled" else "scheduled"] += 1
        else:
            result["unmatched_mrns"].append(visit.patient_ref)
    # Events deleted from the calendar: cancel the visits this feed created in the same window.
    window_start = datetime.combine(first_day, time.min, zone).astimezone(timezone.utc)
    window_end = datetime.combine(first_day + timedelta(days=days), time.min, zone).astimezone(timezone.utc)
    removed = await db.execute(update(ClinicAppointment).where(
        ClinicAppointment.clinic_id == feed.clinic_id, ClinicAppointment.external_source == source,
        ClinicAppointment.scheduled_start_utc >= window_start, ClinicAppointment.scheduled_start_utc < window_end,
        ClinicAppointment.id.notin_(seen or [""]), ClinicAppointment.fhir_status != "cancelled")
        .values(fhir_status="cancelled"))
    result["cancelled"] += removed.rowcount or 0
    result["unmatched_mrns"] = sorted(set(result["unmatched_mrns"]))
    feed.last_synced_at = datetime.now(timezone.utc)
    feed.last_result = {"status": "synced", **result}
    return result


async def sync_clinic_calendars(db, clinic: str, first_day: date, days: int = 2):
    feeds = (await db.scalars(select(CalendarFeed).where(CalendarFeed.clinic_id == clinic))).all()
    summary = {"calendars": len(feeds), "scheduled": 0, "failed": []}
    for feed in feeds:
        try:
            async with db.begin_nested():
                summary["scheduled"] += (await sync_feed(db, feed, first_day, days))["scheduled"]
        except (HTTPException, httpx.HTTPError) as error:
            detail = error.detail if isinstance(error, HTTPException) else "The calendar could not be reached."
            feed.last_result = {"status": "failed", "detail": detail}
            feed.last_synced_at = datetime.now(timezone.utc)
            summary["failed"].append({"calendar_id": feed.id, "detail": detail})
    return summary


# ---------- staff endpoints ----------

class FeedIn(BaseModel):
    url: str = Field(min_length=12, max_length=2000)
    label: Optional[str] = Field(None, max_length=80)


def _public(feed: CalendarFeed):
    return {"id": feed.id, "provider": feed.provider, "label": feed.label, "address": feed.url_hint,
            "created_at": feed.created_at, "last_synced_at": feed.last_synced_at, "last_result": feed.last_result or {}}


async def _mine(db, request, feed_id) -> CalendarFeed:
    staff = require_operator(request)
    feed = await db.get(CalendarFeed, feed_id)
    if not feed or feed.clinic_id != staff["clinic_id"] or feed.clinician_id != staff["clinician_id"]:
        raise HTTPException(404, "Calendar not found.")
    return feed


@router.get("")
async def list_feeds(request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    feeds = (await db.scalars(select(CalendarFeed).where(
        CalendarFeed.clinic_id == staff["clinic_id"], CalendarFeed.clinician_id == staff["clinician_id"])
        .order_by(CalendarFeed.created_at))).all()
    return {"calendars": [_public(f) for f in feeds], "mrn_hint": "Write the patient's MRN in the event, e.g. \"MRN 448812\"."}


@router.post("")
async def add_feed(payload: FeedIn, request: Request, db: AsyncSession = Depends(get_db)):
    staff = require_operator(request)
    url = payload.url.strip().replace("webcal://", "https://", 1)
    provider = _provider_for(url)
    parsed = urlparse(url)
    feed = CalendarFeed(id=str(uuid.uuid4()), clinic_id=staff["clinic_id"], clinician_id=staff["clinician_id"],
                        clinician_name=staff.get("name") or staff["clinician_id"], provider=provider,
                        label=payload.label or {"google": "Google Calendar", "outlook": "Outlook"}.get(provider, "Calendar"),
                        encrypted_url=_cipher().encrypt(url.encode()).decode(),
                        url_hint=f"{parsed.hostname}/…{url[-4:]}", created_at=datetime.now(timezone.utc), last_result={})
    db.add(feed)
    await db.flush()
    try:
        async with db.begin_nested():
            result = await sync_feed(db, feed, datetime.now(_zone()).date(), days=2)
    except httpx.HTTPError as error:
        raise HTTPException(502, "The calendar could not be reached. Check the address.") from error
    return {**_public(feed), "sync": result}


@router.post("/{feed_id}/sync")
async def sync_one(feed_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    feed = await _mine(db, request, feed_id)
    try:
        result = await sync_feed(db, feed, datetime.now(_zone()).date(), days=2)
    except httpx.HTTPError as error:
        raise HTTPException(502, "The calendar could not be reached. Try again later.") from error
    return {**_public(feed), "sync": result}


@router.delete("/{feed_id}")
async def remove_feed(feed_id: str, request: Request, db: AsyncSession = Depends(get_db)):
    feed = await _mine(db, request, feed_id)
    await db.delete(feed)
    return {"status": "removed"}

"""Browser push for clinician notifications, and Google/Outlook calendars as a visit prep schedule source.

Push: subscribe -> notification -> dispatcher -> pywebpush (mocked). Push content carries no patient details.
Calendars: private ICS address -> events with an MRN become visits in the prep brief; events without one
are skipped; deleted events cancel their visits; the address is never returned."""
import json
import os
import unittest
from datetime import datetime, time, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from cryptography.fernet import Fernet
from sqlalchemy import delete, select

import web_push
from main import app
from models import (Base, CalendarFeed, ClinicAppointment, ClinicianNotification, Patient, PatientExternalId,
                    SessionLocal, WebPushSubscription, engine)

CLINIC = "clinic_push_cal_validation"
ORIGIN = "https://clinic.example"
ZONE = ZoneInfo("America/New_York")
FCM = "https://fcm.googleapis.com/fcm/send/abc123"
GOOGLE_ICS = "https://calendar.google.com/calendar/ical/dr.a%40clinic.example/private-0123456789abcdef/basic.ics"


def ics(events):
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//test//EN"]
    for e in events:
        lines += ["BEGIN:VEVENT", f"UID:{e['uid']}", f"DTSTAMP:20261201T000000Z",
                  f"DTSTART;TZID=America/New_York:{e['start']:%Y%m%dT%H%M%S}",
                  f"DTEND;TZID=America/New_York:{e['start'] + timedelta(minutes=e.get('minutes', 30)):%Y%m%dT%H%M%S}",
                  f"SUMMARY:{e['summary']}"]
        lines += [f"{k}:{v}" for k, v in e.get("extra", {}).items()]
        lines += ["END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines).encode()


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class PushAndCalendarTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.patient = str(uuid4())
        async with SessionLocal.begin() as db:
            db.add(Patient(id=self.patient, clinic_id=CLINIC, full_name="Private Calendar Name", age=61,
                           phone_e164="+15555550701", assigned_clinician_id="dr_other"))
        public, private = web_push.generate_keys()
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_a",
            "WINSLOW_CLINICIAN_NAME": "Dr. A", "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_TIMEZONE": "America/New_York",
            "WINSLOW_VAPID_PUBLIC_KEY": public, "WINSLOW_VAPID_PRIVATE_KEY": private,
            "WINSLOW_CALENDAR_KEY": Fernet.generate_key().decode(), "WINSLOW_JOB_TOKEN": "j" * 40}))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (ClinicianNotification, WebPushSubscription, CalendarFeed, ClinicAppointment, PatientExternalId):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    async def notify(self, kind, title, age=timedelta(0)):
        async with SessionLocal.begin() as db:
            note_id = uuid4().hex
            db.add(ClinicianNotification(id=note_id, clinic_id=CLINIC, clinician_id="dr_a", kind=kind, title=title,
                                         body=f"{title} 192/124 mmHg", link=f"{ORIGIN}/#patients/{self.patient}",
                                         created_at=datetime.now(timezone.utc) - age))
        return note_id

    # ---------- browser push ----------

    async def test_push_subscribe_dispatch_and_cleanup(self):
        status = (await self.client.get("/api/v1/doctor/me/push")).json()
        self.assertTrue(status["enabled"])
        self.assertEqual(status["devices"], 0)
        self.assertTrue(status["public_key"])
        keys = {"p256dh": "B" * 87, "auth": "A" * 22}
        bad = await self.client.post("/api/v1/doctor/me/push/subscriptions",
                                     json={"endpoint": "https://attacker.example/push", "keys": keys})
        self.assertEqual(bad.status_code, 422)
        ok = await self.client.post("/api/v1/doctor/me/push/subscriptions", json={"endpoint": FCM, "keys": keys})
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual((await self.client.get("/api/v1/doctor/me/push")).json()["devices"], 1)

        urgent = await self.notify("bp_urgent", "Very high BP reading: Private Calendar Name")
        stale = await self.notify("patient_message", "Message from Private Calendar Name", age=timedelta(hours=8))
        sent = []

        def fake_webpush(**kwargs):
            sent.append(kwargs)
            return httpx.Response(201)

        with patch.object(web_push, "webpush", side_effect=fake_webpush):
            first = await web_push.dispatch_web_push()
            again = await web_push.dispatch_web_push()
        self.assertEqual((first["sent"], first["skipped_stale"]), (1, 1))
        self.assertEqual(again["sent"], 0)
        payload = json.loads(sent[0]["data"])
        self.assertEqual(sent[0]["subscription_info"]["endpoint"], FCM)
        self.assertEqual((payload["url"], payload["urgency"], payload["require_interaction"]), ("/alerts", "high", True))
        flat = json.dumps(payload)
        for secret in ("Private Calendar Name", "192", self.patient):
            self.assertNotIn(secret, flat)
        async with SessionLocal.begin() as db:
            pushed = (await db.scalars(select(ClinicianNotification.pushed_at).where(
                ClinicianNotification.id.in_([urgent, stale])))).all()
        self.assertTrue(all(pushed))

        # The browser unsubscribed: the push service answers 410 and the subscription is removed.
        await self.notify("worklist", "Worklist ready for Dec 9")

        def gone(**kwargs):
            raise web_push.WebPushException("gone", response=httpx.Response(410))

        with patch.object(web_push, "webpush", side_effect=gone):
            result = await web_push.dispatch_web_push()
        self.assertEqual(result["expired"], 1)
        self.assertEqual((await self.client.get("/api/v1/doctor/me/push")).json()["devices"], 0)

    async def test_push_disabled_without_keys(self):
        with patch.dict(os.environ, {"WINSLOW_VAPID_PUBLIC_KEY": "", "WINSLOW_VAPID_PRIVATE_KEY": ""}):
            self.assertEqual((await self.client.get("/api/v1/doctor/me/push")).json()["enabled"], False)
            self.assertEqual(await web_push.dispatch_web_push(), {"status": "disabled"})
            reply = await self.client.post("/api/v1/doctor/me/push/subscriptions",
                                           json={"endpoint": FCM, "keys": {"p256dh": "B" * 87, "auth": "A" * 22}})
            self.assertEqual(reply.status_code, 503)

    # ---------- Google / Outlook calendars ----------

    async def test_google_calendar_feeds_prep_schedule(self):
        reply = await self.client.put(f"/api/v1/doctor/patients/{self.patient}/external-ids",
                                      json={"system": "mrn", "value": "448812"})
        self.assertEqual(reply.status_code, 200, reply.text)
        today = datetime.now(ZONE).date()
        at = lambda hour, day=0: datetime.combine(today + timedelta(days=day), time(hour))
        events = [
            {"uid": "visit-1", "start": at(9), "summary": "BP follow-up MRN 448812", "extra": {"LOCATION": "Exam 2"}},
            {"uid": "lunch", "start": at(12), "summary": "Lunch with Private Calendar Name"},
            {"uid": "visit-2", "start": at(14), "summary": "Recheck", "extra": {"DESCRIPTION": "MRN: 999999"}},
            {"uid": "visit-3", "start": at(10, day=1), "summary": "Weekly BP check MRN 448812",
             "extra": {"RRULE": "FREQ=DAILY;COUNT=3"}},
        ]
        feed_body = {"value": ics(events)}
        fetched = []

        def calendar(request: httpx.Request):
            fetched.append(str(request.url))
            return httpx.Response(200, content=feed_body["value"], headers={"Content-Type": "text/calendar"})

        real = httpx.AsyncClient
        with patch("calendar_feeds.httpx.AsyncClient",
                   side_effect=lambda *a, **kw: real(*a, **kw, transport=httpx.MockTransport(calendar))):
            bad = await self.client.post("/api/v1/doctor/me/calendar-feeds", json={"url": "https://intranet.local/cal.ics"})
            self.assertEqual(bad.status_code, 422)
            added = await self.client.post("/api/v1/doctor/me/calendar-feeds",
                                           json={"url": GOOGLE_ICS.replace("https://", "webcal://")})
            self.assertEqual(added.status_code, 200, added.text)
            body = added.json()
            self.assertEqual(body["provider"], "google")
            self.assertNotIn("private-0123456789abcdef", json.dumps(body))
            # Today's 9:00 visit, tomorrow's first recurrence; the MRN-less lunch is skipped, not matched by name.
            self.assertEqual(body["sync"]["scheduled"], 2)
            self.assertEqual(body["sync"]["skipped_no_mrn"], 1)
            self.assertEqual(body["sync"]["unmatched_mrns"], ["999999"])
            self.assertEqual(fetched, [GOOGLE_ICS])

            day = (await self.client.get(f"/api/v1/doctor/schedule/day?visit_date={today}")).json()["visits"]
            self.assertEqual(len(day), 1)
            self.assertEqual((day[0]["visit_type"], day[0]["room_label"], day[0]["clinician_id"]),
                             ("BP follow-up", "Exam 2", "dr_a"))
            self.assertEqual(day[0]["prep"]["patient"]["patient_id"], self.patient)

            listed = (await self.client.get("/api/v1/doctor/me/calendar-feeds")).json()["calendars"]
            self.assertEqual(len(listed), 1)
            self.assertNotIn("private-0123456789abcdef", json.dumps(listed))

            # The 9:00 visit is deleted from the calendar; the nightly job cancels it.
            feed_body["value"] = ics(events[1:])
            job = await self.client.post("/api/v1/jobs/sync-schedule", headers={"Authorization": "Bearer " + "j" * 40})
            self.assertEqual(job.status_code, 200, job.text)
            self.assertEqual(job.json()["calendars"]["calendars"], 1)
            day = (await self.client.get(f"/api/v1/doctor/schedule/day?visit_date={today}")).json()["visits"]
            self.assertEqual(day, [])

            removed = await self.client.delete(f"/api/v1/doctor/me/calendar-feeds/{listed[0]['id']}")
            self.assertEqual(removed.status_code, 200)
            self.assertEqual((await self.client.get("/api/v1/doctor/me/calendar-feeds")).json()["calendars"], [])

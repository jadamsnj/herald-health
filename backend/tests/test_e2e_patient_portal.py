"""Patient portal end to end: the patient sees their own readings, reads shared clinic notes, messages the
clinic; on-duty staff are notified, get an AI (offline) draft, and a person sends the reply.
Also checks that one patient cannot see another's data and that the assistant gives safety guidance."""
import os
import unittest
from datetime import datetime, time, timedelta
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, select

from main import app
from models import (Base, ClinicianNotification, ClinicNote, DigestSubscription, Patient, PortalMessage, RateLimitBucket,
                    SessionLocal, engine)
from spot_observations import Observation, Source, record

CLINIC = "clinic_portal_validation"
ORIGIN = "https://clinic.example"
ZONE = ZoneInfo("America/New_York")


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class PatientPortalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.alice, self.bob = str(uuid4()), str(uuid4())
        async with SessionLocal.begin() as db:
            db.add(Patient(id=self.alice, clinic_id=CLINIC, full_name="Synthetic Alice", age=58,
                           phone_e164="+15555550701", assigned_clinician_id="dr_a"))
            db.add(Patient(id=self.bob, clinic_id=CLINIC, full_name="Synthetic Bob", age=71,
                           phone_e164="+15555550702", assigned_clinician_id="dr_a"))
            db.add(DigestSubscription(clinician_id="nurse_on_call", clinic_id=CLINIC, channels=["web"], role="on_call",
                                      updated_at=datetime.now(ZONE)))
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "nurse_on_call",
            "WINSLOW_CLINICIAN_NAME": "Nurse Kim", "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_TIMEZONE": "America/New_York",
            "BEDROCK_PORTAL_MODEL_ID": ""}))
        transport = httpx.ASGITransport(app=app)
        self.staff = await self.enterAsyncContext(httpx.AsyncClient(base_url=ORIGIN, transport=transport,
                                                                    headers={"Origin": ORIGIN}))
        self.patient = await self.enterAsyncContext(httpx.AsyncClient(base_url=ORIGIN, transport=transport,
                                                                      headers={"Origin": ORIGIN}))
        self.other = await self.enterAsyncContext(httpx.AsyncClient(base_url=ORIGIN, transport=transport,
                                                                    headers={"Origin": ORIGIN}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (ClinicianNotification, DigestSubscription, PortalMessage, ClinicNote):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
            await db.execute(delete(RateLimitBucket))
        await engine.dispose()

    async def sign_in(self, browser, patient_id):
        invite = (await self.staff.post("/api/v1/onboarding/invite", json={"patient_id": patient_id})).json()
        reply = await browser.post("/api/v1/onboarding/exchange", json={"token": invite["invite_url"].split("#token=")[1]})
        self.assertEqual(reply.status_code, 200, reply.text)
        info = (await browser.get("/api/v1/patient/session")).json()
        await browser.post("/api/v1/patient/consent", json={"accepted": True, "version": info["consent_version"]})

    async def test_portal_journey(self):
        self.assertEqual((await self.patient.get("/api/v1/patient/my-data")).status_code, 401)
        await self.sign_in(self.patient, self.alice)
        await self.sign_in(self.other, self.bob)
        today = datetime.now(ZONE).date()
        async with SessionLocal.begin() as db:
            alice = await db.get(Patient, self.alice)
            for i in range(5):
                await record(db, alice, "companion", Observation(
                    event_id=f"p{i}", kind="blood_pressure", unit="mmHg", source=Source(provider="apple"),
                    measured_at=datetime.combine(today - timedelta(days=i), time(7), ZONE), systolic=136, diastolic=84))

        mine = (await self.patient.get("/api/v1/patient/my-data")).json()
        self.assertEqual(len(mine["blood_pressure"]), 5)
        self.assertEqual(mine["summary"]["bp_average_14d"], {"systolic": 136, "diastolic": 84, "readings": 5})
        self.assertEqual((await self.other.get("/api/v1/patient/my-data")).json()["blood_pressure"], [])

        answer = (await self.patient.post("/api/v1/patient/assistant", json={"question": "Is my blood pressure ok?"})).json()
        self.assertEqual(answer["source"], "offline")
        self.assertIn("136/84", answer["answer"])
        self.assertIn("not medical advice", answer["disclaimer"])

        await self.staff.post(f"/api/v1/doctor/patients/{self.alice}/notes",
                              json={"title": "Private", "body": "Staff only", "shared_with_patient": False})
        shared = await self.staff.post(f"/api/v1/doctor/patients/{self.alice}/notes",
                                       json={"title": "Visit summary", "body": "Keep checking BP each morning.",
                                             "shared_with_patient": True})
        self.assertEqual(shared.status_code, 201, shared.text)
        notes = (await self.patient.get("/api/v1/patient/notes")).json()["notes"]
        self.assertEqual([n["title"] for n in notes], ["Visit summary"])
        self.assertEqual((await self.other.get("/api/v1/patient/notes")).json()["notes"], [])
        self.assertEqual(len((await self.staff.get(f"/api/v1/doctor/patients/{self.alice}/notes")).json()["notes"]), 2)

        sent = await self.patient.post("/api/v1/patient/messages", json={"body": "My readings went up this week."})
        self.assertEqual(sent.status_code, 201, sent.text)
        async with SessionLocal() as db:
            pinged = set(await db.scalars(select(ClinicianNotification.clinician_id).where(
                ClinicianNotification.clinic_id == CLINIC, ClinicianNotification.kind == "patient_message")))
        self.assertEqual(pinged, {"nurse_on_call", "dr_a"})
        inbox = (await self.staff.get("/api/v1/doctor/inbox")).json()["threads"]
        self.assertEqual([(t["patient_id"], t["unread"]) for t in inbox], [(self.alice, 1)])

        draft = (await self.staff.post(f"/api/v1/doctor/patients/{self.alice}/messages/draft")).json()
        self.assertEqual(draft["source"], "offline")
        self.assertIn("care team will review", draft["draft"])
        # Nothing is sent until a person sends it.
        self.assertEqual(len((await self.patient.get("/api/v1/patient/messages")).json()["messages"]), 1)

        thread = (await self.staff.get(f"/api/v1/doctor/patients/{self.alice}/messages")).json()["messages"]
        self.assertEqual(len(thread), 1)
        self.assertEqual((await self.staff.get("/api/v1/doctor/inbox")).json()["threads"][0]["unread"], 0)
        reply = await self.staff.post(f"/api/v1/doctor/patients/{self.alice}/messages",
                                      json={"body": draft["draft"], "ai_drafted": True})
        self.assertEqual(reply.json()["author_name"], "Nurse Kim")
        convo = (await self.patient.get("/api/v1/patient/messages")).json()["messages"]
        self.assertEqual([m["author_type"] for m in convo], ["patient", "staff"])
        self.assertEqual((await self.other.get("/api/v1/patient/messages")).json()["messages"], [])

        # A different clinic's patient id is not reachable by staff.
        self.assertEqual((await self.staff.get(f"/api/v1/doctor/patients/{uuid4()}/messages")).status_code, 404)

    async def test_very_high_reading_gets_safety_guidance(self):
        await self.sign_in(self.patient, self.alice)
        async with SessionLocal.begin() as db:
            alice = await db.get(Patient, self.alice)
            await record(db, alice, "companion", Observation(
                event_id="hi", kind="blood_pressure", unit="mmHg", source=Source(provider="apple"),
                measured_at=datetime.now(ZONE), systolic=190, diastolic=110))
        answer = (await self.patient.post("/api/v1/patient/assistant", json={"question": "what does this mean"})).json()
        self.assertIn("call 911", answer["answer"])

    async def test_sign_in_link_does_not_reveal_patients(self):
        known = await self.patient.post("/api/v1/portal/sign-in-link", json={"phone_e164": "+15555550701"})
        unknown = await self.patient.post("/api/v1/portal/sign-in-link", json={"phone_e164": "+15555559999"})
        self.assertEqual(known.json(), unknown.json())

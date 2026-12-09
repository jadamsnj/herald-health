"""Visit prep end to end: EHR schedule via FHIR R4 push, CSV and SMART Backend Services pull, then a
prep brief that leads with home blood pressure and shows missing data as missing."""
import json
import os
import tempfile
import unittest
from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import patch
from urllib.parse import parse_qs
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from sqlalchemy import delete

from main import app
from models import (Base, BPAlert, ClinicAppointment, Patient, PatientExternalId, SessionLocal, StaffExternalId, engine)
from spot_observations import Observation, Source, record

CLINIC = "clinic_prep_validation"
ORIGIN = "https://clinic.example"
FHIR = "https://ehr.example/fhir/R4"
ZONE = ZoneInfo("America/New_York")
VISIT = date(2026, 12, 10)


def appointment(appt_id, patient_ref, hour=9, status="booked"):
    start = datetime.combine(VISIT, time(hour), ZONE)
    return {"resourceType": "Appointment", "id": appt_id, "status": status,
            "start": start.isoformat(), "end": (start + timedelta(minutes=30)).isoformat(),
            "appointmentType": {"text": "Hypertension follow-up"},
            "participant": [{"actor": {"reference": f"Patient/{patient_ref}", "display": "ignored"}},
                            {"actor": {"reference": "Practitioner/pr-9", "display": "Dr. Rivera"}},
                            {"actor": {"reference": "Location/l1", "display": "Exam 3"}}]}


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class VisitPrepTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.with_bp, self.without = str(uuid4()), str(uuid4())
        async with SessionLocal.begin() as db:
            for pid, name in ((self.with_bp, "Synthetic With BP"), (self.without, "Synthetic No Data")):
                db.add(Patient(id=pid, clinic_id=CLINIC, full_name=name, age=66, phone_e164="+15555550601",
                               assigned_clinician_id="dr_a"))
            db.add(StaffExternalId(clinic_id=CLINIC, system=FHIR, value="pr-9", clinician_id="dr_rivera"))
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.key_file = tempfile.NamedTemporaryFile(suffix=".pem", delete=False)
        self.key_file.write(self.key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                   serialization.NoEncryption()))
        self.key_file.close()
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_a",
            "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_TIMEZONE": "America/New_York", "FHIR_BASE_URL": FHIR,
            "WINSLOW_JOB_TOKEN": "j" * 40}))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))

    async def asyncTearDown(self):
        os.unlink(self.key_file.name)
        async with SessionLocal.begin() as db:
            for table in (ClinicAppointment, PatientExternalId, StaffExternalId):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    async def link(self, pid, system, value):
        reply = await self.client.put(f"/api/v1/doctor/patients/{pid}/external-ids", json={"system": system, "value": value})
        self.assertEqual(reply.status_code, 200, reply.text)

    async def test_fhir_push_csv_and_prep_brief(self):
        await self.link(self.with_bp, FHIR, "ehr-1")
        bundle = {"resourceType": "Bundle", "type": "searchset", "entry": [
            {"resource": appointment("a1", "ehr-1")}, {"resource": appointment("a2", "ehr-unknown")},
            {"resource": {"resourceType": "Appointment", "id": "bad"}}]}
        pushed = (await self.client.post("/api/v1/doctor/schedule/fhir", content=json.dumps(bundle),
                                         headers={"Content-Type": "application/fhir+json"})).json()
        self.assertEqual([r["status"] for r in pushed["results"]], ["scheduled", "unmatched_patient", "invalid"])

        await self.link(self.without, "mrn", "MRN-77")
        csv_text = ("appointment_id,mrn,scheduled_start,duration_minutes,visit_type,status\n"
                    f"c1,MRN-77,{datetime.combine(VISIT, time(11), ZONE).isoformat()},20,BP check,booked\n"
                    "c2,MRN-77,not-a-date,20,BP check,booked\n")
        imported = (await self.client.post("/api/v1/doctor/schedule/import-csv",
                                           files={"file": ("day.csv", csv_text, "text/csv")})).json()
        self.assertEqual([r["status"] for r in imported["results"]], ["scheduled", "invalid"])

        async with SessionLocal.begin() as db:
            patient = await db.get(Patient, self.with_bp)
            for i in range(8):
                when = datetime.combine(VISIT - timedelta(days=i + 1), time(8), ZONE)
                await record(db, patient, "companion", Observation(
                    event_id=f"r{i}", kind="blood_pressure", measured_at=when, unit="mmHg",
                    source=Source(provider="apple"), systolic=140 + i, diastolic=88))

        day = (await self.client.get("/api/v1/doctor/schedule/day", params={"visit_date": VISIT.isoformat()})).json()
        self.assertEqual([v["appointment_id"] for v in day["visits"]], ["fhir_r4:a1", "csv:c1"])
        first, second = day["visits"]
        self.assertEqual((first["clinician_id"], first["room_label"], first["duration_minutes"]), ("dr_rivera", "Exam 3", 30))
        self.assertEqual(first["prep"]["blood_pressure"]["average_14d"], {"systolic": 144, "diastolic": 88})
        self.assertEqual(first["prep"]["blood_pressure"]["latest"]["systolic"], 140)
        self.assertEqual(first["prep"]["blood_pressure"]["days_with_readings_14d"], 8)
        # Missing data is shown as missing, never as stable.
        self.assertIsNone(second["prep"]["triage"])
        self.assertIsNone(second["prep"]["blood_pressure"]["average_14d"])
        self.assertIn("No home blood pressure readings in the last 14 days.", second["prep"]["talking_points"])
        self.assertIn("No wearable data synced in the last 21 days.", second["prep"]["talking_points"])

        cancelled = await self.client.post("/api/v1/doctor/schedule/fhir",
                                           json=appointment("a1", "ehr-1", status="cancelled"))
        self.assertEqual(cancelled.json()["scheduled"], 1)
        day = (await self.client.get("/api/v1/doctor/schedule/day", params={"visit_date": VISIT.isoformat()})).json()
        self.assertEqual([v["appointment_id"] for v in day["visits"]], ["csv:c1"])

    async def test_smart_backend_pull(self):
        await self.link(self.with_bp, FHIR, "ehr-1")
        public = self.key.public_key()
        seen = {}

        def ehr(request):
            if request.url.path.endswith("/token"):
                form = parse_qs(request.content.decode())
                claims = jwt.decode(form["client_assertion"][0], public, algorithms=["RS384"],
                                    audience="https://ehr.example/oauth2/token")
                seen["assertion"] = claims
                seen["scope"] = form["scope"][0]
                return httpx.Response(200, json={"access_token": "tok", "token_type": "bearer", "expires_in": 300})
            self.assertEqual(request.headers["Authorization"], "Bearer tok")
            if "page=2" in str(request.url):
                return httpx.Response(200, json={"resourceType": "Bundle", "entry": [{"resource": appointment("p2", "ehr-1", 14)}]})
            seen["dates"] = request.url.params.get_list("date")
            return httpx.Response(200, json={"resourceType": "Bundle", "entry": [{"resource": appointment("p1", "ehr-1")}],
                                              "link": [{"relation": "next", "url": FHIR + "/Appointment?page=2"}]})

        real = httpx.AsyncClient
        with patch.dict(os.environ, {"FHIR_TOKEN_URL": "https://ehr.example/oauth2/token", "FHIR_CLIENT_ID": "herald-client",
                                     "FHIR_PRIVATE_KEY_PATH": self.key_file.name}), \
             patch("httpx.AsyncClient", side_effect=lambda *a, **kw: real(*a, **kw, transport=httpx.MockTransport(ehr))):
            self.assertEqual((await self.client.post("/api/v1/jobs/sync-schedule")).status_code, 401)
            async with SessionLocal.begin() as db:
                from visit_prep import pull_schedule
                result = await pull_schedule(db, CLINIC, VISIT, days=1)
        self.assertEqual((result["appointments"], result["scheduled"]), (2, 2))
        self.assertEqual((seen["assertion"]["iss"], seen["assertion"]["sub"]), ("herald-client", "herald-client"))
        self.assertIn("system/Appointment.read", seen["scope"])
        self.assertTrue(seen["dates"][0].startswith("ge2026-12-10"))
        day = (await self.client.get("/api/v1/doctor/schedule/day", params={"visit_date": VISIT.isoformat()})).json()
        self.assertEqual(len(day["visits"]), 2)

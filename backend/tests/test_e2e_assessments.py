"""Assessments end to end: staff assign a questionnaire, the patient answers it in the portal, the score
and band reach staff, a PHQ-9 self-harm answer raises an urgent flag (on-call notification, same-day
task, crisis text for the patient), repeats are scheduled, and clinic forms can be added by admins."""
import hashlib
import os
import secrets
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import httpx
from sqlalchemy import delete, select

from main import app
from cryptography.fernet import Fernet

from models import (AssessmentAssignment, AssessmentForm, Base, CareTask, ClinicianNotification, ClinicProfile,
                    DigestSubscription, Patient, PatientDocument, PatientExternalId, PatientSession, SessionLocal, engine)

CLINIC = "clinic_assess_validation"
ORIGIN = "https://clinic.example"


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class AssessmentTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.patient, token = str(uuid4()), secrets.token_urlsafe(32)
        async with SessionLocal.begin() as db:
            db.add(Patient(id=self.patient, clinic_id=CLINIC, full_name="Synthetic Questionnaire", age=64,
                           phone_e164="+15555550901", assigned_clinician_id="dr_a"))
            await db.flush()
            db.add(PatientSession(token_hash=hashlib.sha256(token.encode()).hexdigest(), patient_id=self.patient,
                                  expires_at=datetime.now(timezone.utc) + timedelta(hours=1)))
            db.add(DigestSubscription(clinician_id="oncall_1", clinic_id=CLINIC, channels=["web"], role="on_call",
                                      updated_at=datetime.now(timezone.utc)))
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_a",
            "WINSLOW_CLINICIAN_NAME": "Dr. A", "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_DEMO_ROLE": "admin",
            "WINSLOW_DOCUMENT_KEY": Fernet.generate_key().decode()}))
        self.staff = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))
        self.portal = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN},
            cookies={"winslow_patient": token}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (AssessmentAssignment, AssessmentForm, CareTask, ClinicianNotification, DigestSubscription,
                          PatientDocument, PatientExternalId, ClinicProfile):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(PatientSession).where(PatientSession.patient_id == self.patient))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    async def assign(self, key, **extra):
        reply = await self.staff.post(f"/api/v1/doctor/patients/{self.patient}/assessments",
                                      json={"form_key": key, "notify_patient": False, **extra})
        self.assertEqual(reply.status_code, 201, reply.text)
        return reply.json()["id"]

    async def test_phq9_scored_with_urgent_flag_and_repeat(self):
        forms = (await self.staff.get("/api/v1/doctor/assessments/forms")).json()["forms"]
        self.assertTrue({"phq9", "gad7", "auditc", "bp_technique", "htn_intake"} <= {f["key"] for f in forms})
        aid = await self.assign("phq9", repeat_every_days=90)
        dup = await self.staff.post(f"/api/v1/doctor/patients/{self.patient}/assessments", json={"form_key": "phq9"})
        self.assertEqual(dup.status_code, 409)

        waiting = (await self.portal.get("/api/v1/patient/assessments")).json()["waiting"]
        self.assertEqual([w["id"] for w in waiting], [aid])
        form = (await self.portal.get(f"/api/v1/patient/assessments/{aid}")).json()
        self.assertEqual(len(form["questions"]), 10)

        answers = {f"phq{i}": 1 for i in range(1, 10)} | {"phq9": 2}
        missing = await self.portal.post(f"/api/v1/patient/assessments/{aid}", json={"answers": {"phq1": 1}})
        self.assertEqual(missing.status_code, 422)
        bad = await self.portal.post(f"/api/v1/patient/assessments/{aid}", json={"answers": answers | {"phq1": 7}})
        self.assertEqual(bad.status_code, 422)
        done = await self.portal.post(f"/api/v1/patient/assessments/{aid}", json={"answers": answers})
        self.assertEqual(done.status_code, 200, done.text)
        body = done.json()
        self.assertIn("988", body["urgent_instructions"][0])
        self.assertNotIn("score", body)  # patients get thanks and safety text, not a severity band

        detail = (await self.staff.get(f"/api/v1/doctor/assessments/{aid}")).json()
        self.assertEqual((detail["score"], detail["band"], detail["flags"]), (10, "Moderate", ["self_harm"]))
        async with SessionLocal.begin() as db:
            urgent = (await db.scalars(select(ClinicianNotification).where(
                ClinicianNotification.clinic_id == CLINIC, ClinicianNotification.kind == "assessment_urgent"))).all()
            tasks = (await db.scalars(select(CareTask).where(CareTask.clinic_id == CLINIC))).all()
        self.assertEqual([n.clinician_id for n in urgent], ["oncall_1"])
        self.assertEqual([(t.assignee_id, t.patient_id) for t in tasks], [("dr_a", self.patient)])

        queue = (await self.staff.get("/api/v1/doctor/assessments")).json()["to_review"]
        self.assertEqual([q["id"] for q in queue], [aid])
        await self.staff.post(f"/api/v1/doctor/assessments/{aid}/review")
        self.assertEqual((await self.staff.get("/api/v1/doctor/assessments")).json()["to_review"], [])

        history = (await self.staff.get(f"/api/v1/doctor/patients/{self.patient}/assessments")).json()
        statuses = sorted(a["status"] for a in history["assessments"])
        self.assertEqual(statuses, ["assigned", "completed"])  # the 90-day repeat is waiting
        self.assertEqual(history["score_trends"]["phq9"][0]["score"], 10)
        self.assertEqual((await self.portal.post(f"/api/v1/patient/assessments/{aid}", json={"answers": answers})).status_code, 404)

    async def test_intake_symptoms_and_clinic_form(self):
        aid = await self.assign("htn_intake")
        none_plus = await self.portal.post(f"/api/v1/patient/assessments/{aid}", json={"answers": {
            "symptoms_now": ["none", "Chest pain"], "diagnosed": "yes", "smoking": "never"}})
        self.assertEqual(none_plus.status_code, 422)
        calm = await self.portal.post(f"/api/v1/patient/assessments/{aid}", json={"answers": {
            "symptoms_now": ["none"], "diagnosed": "yes", "smoking": "never", "missed_doses": 2, "medicines": "lisinopril"}})
        self.assertEqual(calm.json()["urgent_instructions"], [])

        made = await self.staff.post("/api/v1/admin/assessments/forms", json={
            "name": "Home cuff follow-up", "scored": True, "questions": [
                {"id": "confident", "text": "How confident are you using your cuff?", "type": "scale", "min": 0, "max": 10, "scored": True},
                {"id": "notes", "text": "Anything else?", "type": "text", "required": False}]})
        self.assertEqual(made.status_code, 201, made.text)
        key = made.json()["key"]
        cid = await self.assign(key)
        answered = await self.portal.post(f"/api/v1/patient/assessments/{cid}", json={"answers": {"confident": 7}})
        self.assertEqual(answered.status_code, 200)
        self.assertEqual((await self.staff.get(f"/api/v1/doctor/assessments/{cid}")).json()["score"], 7)
        with patch.dict(os.environ, {"WINSLOW_DEMO_ROLE": "clinician"}):
            denied = await self.staff.post("/api/v1/admin/assessments/forms", json={
                "name": "x", "questions": [{"id": "a", "text": "Question?", "type": "text"}]})
            self.assertEqual(denied.status_code, 403)

    async def test_clinic_chooses_library(self):
        now = datetime.now(timezone.utc)
        async with SessionLocal.begin() as db:
            db.add(ClinicProfile(clinic_id=CLINIC, display_name="Validation Clinic", short_name="VC", timezone="America/New_York",
                                 public_url=ORIGIN, created_by="test", created_at=now, updated_at=now))
        bad = await self.staff.put("/api/v1/admin/assessments/library", json={"enabled": ["phq9", "nope"]})
        self.assertEqual(bad.status_code, 422)
        lib = (await self.staff.put("/api/v1/admin/assessments/library", json={"enabled": ["phq9", "sleep_check"]})).json()
        self.assertEqual({f["key"] for f in lib["library"] if f["enabled"]}, {"phq9", "sleep_check"})
        forms = (await self.staff.get("/api/v1/doctor/assessments/forms")).json()["forms"]
        self.assertEqual({f["key"] for f in forms}, {"phq9", "sleep_check"})
        off = await self.staff.post(f"/api/v1/doctor/patients/{self.patient}/assessments", json={"form_key": "gad7"})
        self.assertEqual(off.status_code, 409)
        with patch.dict(os.environ, {"WINSLOW_DEMO_ROLE": "clinician"}):
            self.assertEqual((await self.staff.get("/api/v1/admin/assessments/library")).status_code, 403)
        await self.staff.put("/api/v1/admin/assessments/library", json={"enabled": []})
        self.assertIn("gad7", {f["key"] for f in (await self.staff.get("/api/v1/doctor/assessments/forms")).json()["forms"]})

    async def test_file_past_results_and_import(self):
        # A paper PHQ-9 from last month, by total score, with the scanned form attached.
        past = await self.staff.post(f"/api/v1/doctor/patients/{self.patient}/assessments/record", json={
            "form_key": "phq9", "completed_on": "2026-11-02", "total_score": 12, "note": "Paper form at intake visit"})
        self.assertEqual(past.status_code, 201, past.text)
        body = past.json()
        self.assertEqual((body["band"], body["source"], body["status"]), ("Moderate", "recorded", "completed"))
        self.assertIsNotNone(body["reviewed_at"])
        too_high = await self.staff.post(f"/api/v1/doctor/patients/{self.patient}/assessments/record", json={
            "form_key": "phq9", "completed_on": "2026-11-02", "total_score": 40})
        self.assertEqual(too_high.status_code, 422)
        scan = b"%PDF-1.4 synthetic scan"
        up = await self.staff.post(f"/api/v1/doctor/assessments/{body['id']}/document",
                                   files={"file": ("phq9.pdf", scan, "application/pdf")})
        self.assertEqual(up.status_code, 201, up.text)
        self.assertEqual((await self.staff.get(f"/api/v1/doctor/patient-documents/{up.json()['document_id']}/file")).content, scan)
        async with SessionLocal() as db:
            raw = await db.scalar(select(PatientDocument.encrypted_content))
        self.assertNotIn(b"synthetic", raw)

        # A spreadsheet export: matched by MRN, never by name; preview saves nothing.
        async with SessionLocal.begin() as db:
            db.add(PatientExternalId(clinic_id=CLINIC, system="urn:mrn", value="MRN-100", patient_id=self.patient))
        csv_text = ("mrn,patient_name,form,completed_on,score,gad1,gad2,gad3,gad4,gad5,gad6,gad7\n"
                    "MRN-100,Anyone,PHQ-9,10/05/2026,8,,,,,,,\n"
                    "MRN-100,Anyone,GAD-7,2026-10-05,,1,1,0,0,1,0,0\n"
                    "MRN-404,Synthetic Questionnaire,PHQ-9,2026-10-05,3,,,,,,,\n"
                    "MRN-100,Anyone,PHQ-9,2026-11-02,12,,,,,,,\n")
        files = {"file": ("export.csv", csv_text.encode(), "text/csv")}
        preview = (await self.staff.post("/api/v1/doctor/assessments/import", files=files, data={"preview": "true"})).json()
        self.assertEqual(preview["ready"], 2)
        self.assertEqual([s["row"] for s in preview["skipped"]], [4, 5])
        async with SessionLocal() as db:
            self.assertEqual(len((await db.scalars(select(AssessmentAssignment))).all()), 1)
        done = (await self.staff.post("/api/v1/doctor/assessments/import", files=files, data={"preview": "false"})).json()
        self.assertEqual(done["imported"], 2)
        history = (await self.staff.get(f"/api/v1/doctor/patients/{self.patient}/assessments")).json()
        self.assertEqual([t["score"] for t in history["score_trends"]["phq9"]], [8.0, 12.0])
        self.assertEqual(history["score_trends"]["gad7"][0]["band"], "Minimal")

    async def test_spanish_for_the_patient(self):
        self.assertEqual((await self.portal.put("/api/v1/patient/language", json={"language": "fr"})).status_code, 422)
        self.assertEqual((await self.portal.put("/api/v1/patient/language", json={"language": "es"})).json()["language"], "es")
        data = (await self.portal.get("/api/v1/patient/my-data")).json()
        self.assertEqual(data["language"], "es")
        self.assertEqual(data["home"]["status"], "Todavía no hay lecturas esta semana.")
        aid = await self.assign("phq9")
        waiting = (await self.portal.get("/api/v1/patient/assessments")).json()["waiting"]
        self.assertEqual(waiting[0]["name"], "Cuestionario de ánimo (PHQ-9)")
        form = (await self.portal.get(f"/api/v1/patient/assessments/{aid}")).json()
        self.assertEqual(form["questions"][0]["text"], "Poco interés o placer en hacer cosas")
        self.assertEqual(form["questions"][0]["options"][3], {"value": 3, "label": "Casi todos los días"})
        answers = {f"phq{i}": 0 for i in range(1, 10)} | {"phq9": 1}
        done = (await self.portal.post(f"/api/v1/patient/assessments/{aid}", json={"answers": answers})).json()
        self.assertIn("988", done["urgent_instructions"][0])
        self.assertIn("español", done["urgent_instructions"][0])
        # Staff still see the form and band in English.
        detail = (await self.staff.get(f"/api/v1/doctor/assessments/{aid}")).json()
        self.assertEqual((detail["form_name"], detail["flags"]), ("PHQ-9 depression", ["self_harm"]))
        switched = await self.staff.put(f"/api/v1/doctor/patients/{self.patient}/language", json={"language": "en"})
        self.assertEqual(switched.json()["label"], "English")
        self.assertEqual((await self.portal.get("/api/v1/patient/my-data")).json()["home"]["status"], "No readings this week yet.")

    async def test_portal_requires_patient_session(self):
        aid = await self.assign("gad7")
        anonymous = httpx.AsyncClient(base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN})
        async with anonymous:
            self.assertEqual((await anonymous.get(f"/api/v1/patient/assessments/{aid}")).status_code, 401)

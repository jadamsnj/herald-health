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
from models import (AssessmentAssignment, AssessmentForm, Base, CareTask, ClinicianNotification, DigestSubscription,
                    Patient, PatientSession, SessionLocal, engine)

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
            "WINSLOW_CLINICIAN_NAME": "Dr. A", "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_DEMO_ROLE": "admin"}))
        self.staff = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))
        self.portal = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN},
            cookies={"winslow_patient": token}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (AssessmentAssignment, AssessmentForm, CareTask, ClinicianNotification, DigestSubscription):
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

    async def test_portal_requires_patient_session(self):
        aid = await self.assign("gad7")
        anonymous = httpx.AsyncClient(base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN})
        async with anonymous:
            self.assertEqual((await anonymous.get(f"/api/v1/patient/assessments/{aid}")).status_code, 401)

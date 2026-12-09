"""7 AM worklist end to end: pipeline job -> in-app notification -> email and text through the
encrypted outbox -> SES / Telnyx (mocked). Messages carry counts only, never patient names."""
import json
import os
import secrets
import unittest
from datetime import date, datetime, timezone
from unittest.mock import patch
from uuid import uuid4

import httpx
from cryptography.fernet import Fernet
from sqlalchemy import delete, select

import delivery
from main import app
from models import (Base, ClinicianNotification, DailyTriageScore, DeliveryOutbox, DigestSubscription, Patient,
                    PipelineRun, SessionLocal, engine)
from worklist_delivery import notify_worklist_ready

CLINIC = "clinic_worklist_validation"
ORIGIN = "https://clinic.example"
DAY = date(2026, 12, 1)


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class WorklistDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.job_token = secrets.token_urlsafe(40)
        self.patients = [str(uuid4()) for _ in range(3)]
        async with SessionLocal.begin() as db:
            for n, pid in enumerate(self.patients):
                db.add(Patient(id=pid, clinic_id=CLINIC, full_name=f"Private Name {n}", age=60 + n,
                               phone_e164=f"+1555555030{n}", assigned_clinician_id="dr_a"))
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_a",
            "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_JOB_TOKEN": self.job_token,
            "WINSLOW_DELIVERY_KEY": Fernet.generate_key().decode(), "SES_FROM_EMAIL": "noreply@clinic.example",
            "TELNYX_API_KEY": "test", "TELNYX_FROM": "+15555550000",
            "WINSLOW_DOCTOR_EMAIL": "", "WINSLOW_DOCTOR_PHONE": ""}))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            await db.execute(delete(ClinicianNotification).where(ClinicianNotification.clinic_id == CLINIC))
            await db.execute(delete(DigestSubscription).where(DigestSubscription.clinic_id == CLINIC))
            await db.execute(delete(PipelineRun).where(PipelineRun.clinic_id == CLINIC))
            await db.execute(delete(DeliveryOutbox))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    async def test_pipeline_digest_creates_in_app_notification(self):
        settings = await self.client.put("/api/v1/doctor/me/digest-settings", json={"channels": ["web", "sms"]})
        self.assertEqual(settings.status_code, 422)
        saved = await self.client.put("/api/v1/doctor/me/digest-settings",
                                      json={"channels": ["web", "email"], "email": "dr.a@clinic.example"})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual((await self.client.get("/api/v1/doctor/me/digest-settings")).json()["email"],
                         "dr.a@clinic.example")

        job = "/api/v1/jobs/run-daily-pipeline"
        body = {"target_date": DAY.isoformat(), "phase": "digest"}
        self.assertEqual((await self.client.post(job, json=body)).status_code, 401)
        auth = {"Authorization": "Bearer " + self.job_token}
        run = await self.client.post(job, json=body, headers=auth)
        self.assertEqual(run.status_code, 200, run.text)
        self.assertEqual(run.json()["notifications_created"], 1)
        # Demo mode never sends external messages.
        self.assertEqual(run.json()["deliveries_queued"], 0)

        feed = (await self.client.get("/api/v1/doctor/me/notifications")).json()
        self.assertEqual(feed["unread"], 1)
        note = feed["notifications"][0]
        self.assertEqual(note["title"], "Worklist ready for Dec 1")
        self.assertEqual(note["link"], ORIGIN + "/#digest")
        self.assertNotIn("Private Name", note["body"])

        # The 8:30 catch-up does not notify twice.
        catchup = await self.client.post(job, json=dict(body, phase="catchup"), headers=auth)
        self.assertEqual(catchup.json()["notifications_created"], 0)

        read = await self.client.post(f"/api/v1/doctor/me/notifications/{note['id']}/read")
        self.assertEqual(read.status_code, 200)
        self.assertEqual((await self.client.get("/api/v1/doctor/me/notifications",
                                                params={"unread_only": "true"})).json()["unread"], 0)
        self.assertEqual((await self.client.post("/api/v1/doctor/me/notifications/nope/read")).status_code, 404)

    async def test_email_and_text_go_through_outbox_to_providers(self):
        async with SessionLocal.begin() as db:
            for pid, tier in zip(self.patients, ["ACTION_REQUIRED", "WATCH_LIST", "STABLE"]):
                db.add(DailyTriageScore(patient_id=pid, clinic_id=CLINIC, summary_date=DAY, priority_score=50,
                                        tier=tier, headline_summary="synthetic"))
            db.add(DigestSubscription(clinician_id="dr_a", clinic_id=CLINIC, channels=["web", "email", "sms"],
                                      email="dr.a@clinic.example", phone_e164="+15555550111",
                                      sms_only_when_action_required=True, updated_at=datetime.now(timezone.utc)))
            db.add(DigestSubscription(clinician_id="coord_b", clinic_id=CLINIC, channels=["email"],
                                      email="coord.b@clinic.example", updated_at=datetime.now(timezone.utc)))

        with patch("delivery.enabled", return_value=True), patch("worklist_delivery.delivery_enabled", return_value=True):
            async with SessionLocal.begin() as db:
                sent = await notify_worklist_ready(db, CLINIC, DAY)
            self.assertEqual((sent["web"], sent["email"], sent["sms"], sent["failures"]), (1, 2, 1, []))
            async with SessionLocal.begin() as db:
                again = await notify_worklist_ready(db, CLINIC, DAY)
            self.assertEqual((again["web"], again["email"], again["sms"]), (0, 2, 1))  # queued idempotently
            async with SessionLocal() as db:
                self.assertEqual(len((await db.scalars(select(DeliveryOutbox))).all()), 3)

            emails, texts = [], []
            real = httpx.AsyncClient

            def telnyx(request):
                texts.append(json.loads(request.content))
                return httpx.Response(200, json={"data": {"id": "msg_1"}})

            with patch("delivery.send_email", side_effect=lambda payload: emails.append(payload) or "ses_1"), \
                 patch("httpx.AsyncClient", side_effect=lambda *a, **kw: real(*a, **kw, transport=httpx.MockTransport(telnyx))):
                result = await delivery.dispatch()
            self.assertEqual(result["accepted"], 3)
        self.assertEqual(sorted(e["recipient"] for e in emails), ["coord.b@clinic.example", "dr.a@clinic.example"])
        self.assertEqual(texts[0]["to"], "+15555550111")
        for message in [e["message"] for e in emails] + [t["text"] for t in texts]:
            self.assertIn("1 need action, 1 on watch", message)
            self.assertNotIn("Private Name", message)

    async def test_text_skipped_when_nobody_needs_action(self):
        async with SessionLocal.begin() as db:
            db.add(DailyTriageScore(patient_id=self.patients[0], clinic_id=CLINIC, summary_date=DAY,
                                    priority_score=5, tier="STABLE", headline_summary="synthetic"))
            db.add(DigestSubscription(clinician_id="dr_a", clinic_id=CLINIC, channels=["sms"],
                                      phone_e164="+15555550111", sms_only_when_action_required=True,
                                      updated_at=datetime.now(timezone.utc)))
        with patch("delivery.enabled", return_value=True), patch("worklist_delivery.delivery_enabled", return_value=True):
            async with SessionLocal.begin() as db:
                sent = await notify_worklist_ready(db, CLINIC, DAY)
        self.assertEqual((sent["web"], sent["sms"]), (0, 0))

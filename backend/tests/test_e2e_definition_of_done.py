"""v1 definition of done, end to end through the API with a provider-shaped WHOOP fixture:
clinic invites -> patient consents -> picks WHOOP -> signs in (OAuth URL) -> connection webhook ->
21-day history import -> 6:30 prepare + 7:00 digest -> clinician sees the patient on the worklist,
in the visit prep brief and the patient sees their own data in the portal."""
import base64
import json
import os
import secrets
import unittest
from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, select
from svix.webhooks import Webhook

from main import app
from models import (Base, ClinicAppointment, ClinicianNotification, DailySummary, DigestSubscription, Patient,
                    PatientExternalId, PipelineRun, SessionLocal, WearableReceipt, engine)
from test_provider_period_fixture import period, sleep_event

CLINIC = "clinic_done_validation"
ORIGIN = "https://clinic.example"
ZONE = ZoneInfo("America/New_York")


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class DefinitionOfDoneTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.secret = "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()
        self.today = datetime.now(ZONE).date()
        self.remote_user = str(uuid4())
        self.users = []
        self.connected = False
        self.message_ids = []
        self.job = secrets.token_urlsafe(40)
        source = {"provider": "whoop", "source": "WHOOP", "device": "WHOOP 4.0"}
        days = [(self.today - timedelta(days=i)).isoformat() for i in range(21)]
        self.periods = [period(d, source, "resting_heart_rate", "bpm", 52 + (i % 3)) for i, d in enumerate(days)]
        self.periods += [period(d, source, "heart_rate_variability_rmssd", "ms", 70 - (i % 4)) for i, d in enumerate(days)]
        self.sleeps = [sleep_event(d, source, 430, 91) for d in days]
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_a",
            "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_TIMEZONE": "America/New_York", "WINSLOW_JOB_TOKEN": self.job,
            "OPEN_WEARABLES_URL": "https://ow.example", "OPEN_WEARABLES_API_KEY": "key",
            "OPEN_WEARABLES_WEBHOOK_SECRET": self.secret, "WINSLOW_MOBILE_PROVIDERS": ""}))
        real = httpx.AsyncClient
        self.enterContext(patch("httpx.AsyncClient", side_effect=lambda *a, **kw: real(
            *a, **kw, transport=httpx.MockTransport(self.open_wearables))))
        self.client = await self.enterAsyncContext(real(base_url=ORIGIN, transport=httpx.ASGITransport(app=app),
                                                         headers={"Origin": ORIGIN}))
        self.phone = await self.enterAsyncContext(real(base_url=ORIGIN, transport=httpx.ASGITransport(app=app),
                                                        headers={"Origin": ORIGIN}))

    def open_wearables(self, request):
        path, params = request.url.path, request.url.params
        if path == "/api/v1/oauth/providers":
            return httpx.Response(200, json=[{"provider": "whoop", "name": "WHOOP", "is_enabled": True,
                                              "has_cloud_api": True, "credentials_configured": True}])
        if path == "/api/v1/users" and request.method == "GET":
            return httpx.Response(200, json={"items": self.users})
        if path == "/api/v1/users" and request.method == "POST":
            self.users.append({"id": self.remote_user, **json.loads(request.content)})
            return httpx.Response(201, json=self.users[-1])
        if path == "/api/v1/oauth/whoop/authorize":
            self.assertEqual(params["user_id"], self.remote_user)
            return httpx.Response(200, json={"authorization_url": "https://api.prod.whoop.com/oauth/oauth2/auth?state=x"})
        if path == f"/api/v1/users/{self.remote_user}/connections":
            rows = [{"user_id": self.remote_user, "provider": "whoop", "status": "active"}] if self.connected else []
            return httpx.Response(200, json=rows)
        if path == f"/api/v1/users/{self.remote_user}/timeseries":
            lo, hi = params["start_time"][:10], params["end_time"][:10]
            rows = [r for r in self.periods if lo <= r["timestamp"][:10] <= hi
                    and r["type"] in params.get("types", r["type"]).split(",")]
            return httpx.Response(200, json={"data": rows, "pagination": {"has_more": False}})
        if path == f"/api/v1/users/{self.remote_user}/events/sleep":
            lo, hi = params["start_date"][:10], params["end_date"][:10]
            rows = [r for r in self.sleeps if lo <= r["start_time"][:10] <= hi]
            return httpx.Response(200, json={"data": rows, "pagination": {"has_more": False}})
        if path == f"/api/v1/users/{self.remote_user}/health-scores":
            return httpx.Response(200, json={"data": [], "pagination": {"has_more": False}})
        raise AssertionError(f"unexpected {request.method} {path}?{params}")

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            await db.execute(delete(WearableReceipt).where(WearableReceipt.id.in_(self.message_ids)))
            for table in (ClinicianNotification, DigestSubscription, PipelineRun, ClinicAppointment, PatientExternalId):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    async def webhook(self, payload):
        message_id = "done-" + str(uuid4())
        self.message_ids.append(message_id)
        body, now = json.dumps(payload), datetime.now(timezone.utc)
        return await self.phone.post("/api/v1/webhooks/open-wearables", content=body, headers={
            "svix-id": message_id, "svix-timestamp": str(int(now.timestamp())),
            "svix-signature": Webhook(self.secret).sign(message_id, now, body), "content-type": "application/json"})

    async def test_connect_whoop_and_see_data_everywhere(self):
        await self.journey()

    async def test_drifting_whoop_patient_reaches_call_queue(self):
        # Last three days: resting HR well above and HRV well below the patient's own 21-day baseline.
        for row in self.periods:
            age = (self.today - date.fromisoformat(row["timestamp"][:10])).days
            if age < 3:
                row["value"] = 68 if row["type"] == "resting_heart_rate" else 38
        patient_id, digest = await self.journey()
        queue = digest["prioritized_call_queue"]
        self.assertEqual([q["patient"]["patient_id"] for q in queue], [patient_id])
        self.assertIn(queue[0]["triage"]["tier"], ("ACTION_REQUIRED", "WATCH_LIST"))

    async def journey(self):
        # Clinic enrolls a new patient and creates the private invitation.
        invite = await self.client.post("/api/v1/onboarding/invite", json={
            "full_name": "Synthetic Journey", "phone_e164": "+15555550801", "age": 62})
        self.assertEqual(invite.status_code, 200, invite.text)
        patient_id = invite.json()["patient_id"]

        # Patient opens it, consents, picks WHOOP and is sent to WHOOP's sign-in.
        await self.phone.post("/api/v1/onboarding/exchange", json={"token": invite.json()["invite_url"].split("#token=")[1]})
        info = (await self.phone.get("/api/v1/patient/session")).json()
        self.assertEqual((await self.phone.post("/api/v1/patient/consent",
                                                json={"accepted": True, "version": info["consent_version"]})).status_code, 200)
        choices = (await self.phone.get("/api/v1/patient/providers")).json()
        self.assertEqual(choices, [{"id": "whoop", "name": "WHOOP", "lane": "cloud_oauth"}])
        link = await self.phone.post("/api/v1/patient/device-link", json={"provider": "whoop"})
        self.assertEqual(link.status_code, 200, link.text)
        self.assertTrue(link.json()["authorization_url"].startswith("https://api.prod.whoop.com/"))

        # WHOOP sign-in completes at Open Wearables, which tells Herald through a signed webhook.
        self.connected = True
        created = await self.webhook({"type": "connection.created", "data": {
            "user_id": self.remote_user, "connection_id": str(uuid4()), "provider": "whoop",
            "connected_at": datetime.now(timezone.utc).isoformat()}})
        self.assertEqual(created.json()["status"], "connections_verified", created.text)

        # The patient shares the last 21 days.
        history = await self.phone.post("/api/v1/patient/import-history")
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(history.json()["status"], "complete")
        self.assertGreaterEqual(history.json()["imported_days"], 20)
        async with SessionLocal() as db:
            rows = (await db.scalars(select(DailySummary).where(DailySummary.patient_id == patient_id))).all()
        self.assertGreaterEqual(len(rows), 20)
        self.assertTrue(all(r.rhr_bpm is not None for r in rows))

        # 6:30 prepare and 7:00 digest.
        auth = {"Authorization": "Bearer " + self.job}
        for phase in ("prepare", "digest"):
            run = await self.client.post("/api/v1/jobs/run-daily-pipeline",
                                         json={"target_date": self.today.isoformat(), "phase": phase}, headers=auth)
            self.assertEqual(run.status_code, 200, run.text)
        self.assertGreaterEqual(run.json()["patients_scored"], 1)
        feed = (await self.client.get("/api/v1/doctor/me/notifications")).json()
        self.assertEqual(feed["notifications"][0]["kind"], "worklist")

        # Clinician worklist counts the patient; a stable patient is suppressed from the call queue by design.
        digest = await self.client.get("/api/v1/doctor/morning-digest", params={"clinic_id": CLINIC,
                                                                                "target_date": self.today.isoformat()})
        self.assertEqual(digest.status_code, 200, digest.text)
        counts = digest.json()["cohort_counts"]
        self.assertEqual((counts["total_monitored"], counts["unscored"], counts["missing_sync"]), (1, 0, 0))
        self.assertEqual(counts["insufficient_data"], 0)

        # Visit prep brief for a visit today shows the wearable data.
        await self.client.put(f"/api/v1/doctor/patients/{patient_id}/external-ids", json={"system": "mrn", "value": "J-1"})
        start = datetime.combine(self.today, time(15), ZONE).isoformat()
        csv_text = f"appointment_id,mrn,scheduled_start\nv1,J-1,{start}\n"
        await self.client.post("/api/v1/doctor/schedule/import-csv", files={"file": ("d.csv", csv_text, "text/csv")})
        day = (await self.client.get("/api/v1/doctor/schedule/day", params={"visit_date": self.today.isoformat()})).json()
        prep = day["visits"][0]["prep"]
        self.assertGreaterEqual(prep["wearable"]["synced_days_21d"], 20)
        self.assertIsNotNone(prep["triage"])

        # The patient sees their own data.
        mine = (await self.phone.get("/api/v1/patient/my-data", params={"days": 21})).json()
        self.assertGreaterEqual(len(mine["recovery"]), 20)
        self.assertEqual(mine["recovery"][-1]["source"], "ow:whoop")

        # The real-device test page agrees: every WHOOP step has server-side proof.
        check = (await self.client.get(f"/api/v1/doctor/patients/{patient_id}/device-check?sources=whoop")).json()
        self.assertTrue(check["all_passed"], [s for s in check["steps"] if s["status"] != "pass"])
        return patient_id, digest.json()

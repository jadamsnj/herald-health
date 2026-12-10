"""Apple Watch end to end, synthetic: clinic invites -> patient consents -> pairs the iPhone Companion
(Apple Health through the Open Wearables SDK) -> Open Wearables webhooks deliver 21 days of watch
recovery data and paired Apple Health blood pressure samples -> 6:30 prepare + 7:00 digest -> the
clinician sees the patient on the worklist, gets BP alerts and a prep brief, and the patient sees
their own readings in the portal.

Runs only against a disposable PostgreSQL database whose name contains "validation"."""
import base64
import json
import os
import secrets
import unittest
from datetime import datetime, time, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete, select
from svix.webhooks import Webhook

from main import app
from models import (Base, BPAlert, ClinicAppointment, ClinicianNotification, DailySummary, DigestSubscription,
                    Patient, PatientExternalId, PipelineRun, SessionLocal, SpotObservation, WearableReceipt, engine)
from test_provider_period_fixture import period, sleep_event

CLINIC = "clinic_apple_validation"
ORIGIN = "https://clinic.example"
ZONE = ZoneInfo("America/New_York")
WATCH = {"provider": "apple", "source": "Apple Health", "device": "Apple Watch Series 10"}
CUFF = {"provider": "apple", "source": "Apple Health", "device": "Omron Evolv", "device_type": "blood_pressure_monitor"}


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class AppleWatchEndToEndTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.secret = "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()
        self.today = datetime.now(ZONE).date()
        self.remote_user = str(uuid4())
        self.users, self.message_ids = [], []
        self.connected = False
        self.job = secrets.token_urlsafe(40)
        days = [(self.today - timedelta(days=i)).isoformat() for i in range(21)]
        self.periods = [period(d, WATCH, "resting_heart_rate", "bpm", 61 + (i % 3)) for i, d in enumerate(days)]
        self.periods += [period(d, WATCH, "heart_rate_variability_sdnn", "ms", 48 - (i % 4)) for i, d in enumerate(days)]
        self.sleeps = [sleep_event(d, WATCH, 410, 88) for d in days]
        # Home cuff readings synced into Apple Health: 14 mornings, creeping up from 128/80 to 147/90.
        self.bp_rows = []
        for i in range(14):
            when = datetime.combine(self.today - timedelta(days=13 - i), time(7, 10), ZONE)
            self.add_bp(when, 128 + round(i * 1.5), 80 + round(i * 0.75))
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_apple",
            "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_TIMEZONE": "America/New_York", "WINSLOW_JOB_TOKEN": self.job,
            "WINSLOW_MOBILE_PROVIDERS": "apple", "OPEN_WEARABLES_SDK_APP_ID": "id",
            "OPEN_WEARABLES_SDK_APP_SECRET": "secret", "OPEN_WEARABLES_URL": "https://ow.example",
            "OPEN_WEARABLES_API_KEY": "key", "OPEN_WEARABLES_WEBHOOK_SECRET": self.secret}))
        real = httpx.AsyncClient
        self.enterContext(patch("httpx.AsyncClient", side_effect=lambda *a, **kw: real(
            *a, **kw, transport=httpx.MockTransport(self.open_wearables))))
        transport = httpx.ASGITransport(app=app)
        self.clinic = await self.enterAsyncContext(real(base_url=ORIGIN, transport=transport, headers={"Origin": ORIGIN}))
        self.browser = await self.enterAsyncContext(real(base_url=ORIGIN, transport=transport, headers={"Origin": ORIGIN}))
        self.iphone = await self.enterAsyncContext(real(base_url=ORIGIN, transport=transport))

    def add_bp(self, when, systolic, diastolic):
        stamp = when.astimezone(timezone.utc).isoformat()
        for kind, value in (("blood_pressure_systolic", systolic), ("blood_pressure_diastolic", diastolic)):
            self.bp_rows.append({"type": kind, "unit": "mmHg", "timestamp": stamp, "zone_offset": "-05:00",
                                 "source": CUFF, "value": value})

    def open_wearables(self, request):
        path, params = request.url.path, request.url.params
        if path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "a", "refresh_token": "r", "token_type": "bearer"})
        if path == "/api/v1/oauth/providers":
            if params.get("cloud_only") == "true":
                return httpx.Response(200, json=[])
            return httpx.Response(200, json=[{"provider": "apple", "name": "Apple Health", "is_enabled": True,
                                              "has_cloud_api": False, "credentials_configured": True}])
        if path == "/api/v1/users" and request.method == "GET":
            return httpx.Response(200, json={"items": self.users})
        if path == "/api/v1/users" and request.method == "POST":
            self.users.append({"id": self.remote_user, **json.loads(request.content)})
            return httpx.Response(201, json=self.users[-1])
        if path == f"/api/v1/users/{self.remote_user}/connections":
            rows = [{"user_id": self.remote_user, "provider": "apple", "status": "active"}] if self.connected else []
            return httpx.Response(200, json=rows)
        if path == f"/api/v1/users/{self.remote_user}/timeseries":
            lo, hi = params["start_time"], params["end_time"]
            if params.get("resolution") == "raw":
                rows = [r for r in self.bp_rows if lo <= r["timestamp"] < hi and r["type"] in params["types"]]
            else:
                rows = [r for r in self.periods if lo[:10] <= r["timestamp"][:10] <= hi[:10]
                        and r["type"] in params.get("types", r["type"]).split(",")]
            return httpx.Response(200, json={"data": rows, "pagination": {"has_more": False}})
        if path == f"/api/v1/users/{self.remote_user}/events/sleep":
            lo, hi = params["start_date"][:10], params["end_date"][:10]
            return httpx.Response(200, json={"data": [r for r in self.sleeps if lo <= r["start_time"][:10] <= hi],
                                             "pagination": {"has_more": False}})
        if path == f"/api/v1/users/{self.remote_user}/health-scores":
            return httpx.Response(200, json={"data": [], "pagination": {"has_more": False}})
        raise AssertionError(f"unexpected {request.method} {path}?{params}")

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            await db.execute(delete(WearableReceipt).where(WearableReceipt.id.in_(self.message_ids)))
            for table in (ClinicianNotification, DigestSubscription, PipelineRun, ClinicAppointment,
                          PatientExternalId, BPAlert, SpotObservation):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    async def webhook(self, kind, data):
        message_id = "apple-" + str(uuid4())
        self.message_ids.append(message_id)
        body, now = json.dumps({"type": kind, "data": data}), datetime.now(timezone.utc)
        reply = await self.iphone.post("/api/v1/webhooks/open-wearables", content=body, headers={
            "svix-id": message_id, "svix-timestamp": str(int(now.timestamp())),
            "svix-signature": Webhook(self.secret).sign(message_id, now, body), "content-type": "application/json"})
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()

    async def test_apple_watch_patient_end_to_end(self):
        # The care coordinator who is also on call gets pattern pings and urgent pages.
        settings = await self.clinic.put("/api/v1/doctor/me/digest-settings", json={
            "channels": ["web"], "role": "on_call", "sms_only_when_action_required": True})
        self.assertEqual(settings.status_code, 200, settings.text)

        invite = await self.clinic.post("/api/v1/onboarding/invite", json={
            "full_name": "Synthetic Watch", "phone_e164": "+15555550901", "age": 57})
        self.assertEqual(invite.status_code, 200, invite.text)
        patient_id = invite.json()["patient_id"]

        # Patient opens the invitation on the iPhone browser, consents and sees Apple Health offered.
        await self.browser.post("/api/v1/onboarding/exchange", json={"token": invite.json()["invite_url"].split("#token=")[1]})
        info = (await self.browser.get("/api/v1/patient/session")).json()
        consent = await self.browser.post("/api/v1/patient/consent", json={"accepted": True, "version": info["consent_version"]})
        self.assertEqual(consent.status_code, 200, consent.text)
        providers = (await self.browser.get("/api/v1/patient/providers")).json()
        self.assertIn("apple", [p["id"] for p in providers])

        # The Companion app redeems the pairing code (what flow.mjs pairPhone sends).
        code = (await self.browser.post("/api/v1/patient/mobile-pairing", json={"provider": "apple"})).json()["code"]
        paired = await self.iphone.post("/api/v1/mobile/exchange",
                                        json={"provider": "apple", "code": code, "include_companion_token": True})
        self.assertEqual(paired.status_code, 200, paired.text)
        self.assertIn("companionToken", paired.json())
        companion = {"Authorization": "Bearer " + paired.json()["companionToken"]}
        check = (await self.clinic.get(f"/api/v1/doctor/patients/{patient_id}/device-check?sources=apple,cuff")).json()
        status = {s["key"]: s["status"] for s in check["steps"]}
        self.assertEqual((status["consent"], status["apple_pair"], status["apple_data"], status["cuff_data"]),
                         ("pass", "pass", "waiting", "waiting"))  # paired is not delivered

        # HealthKit permission granted; the SDK registers the connection and backfills 21 days.
        self.connected = True
        now = datetime.now(timezone.utc)
        await self.webhook("connection.created", {"user_id": self.remote_user, "connection_id": str(uuid4()),
                                                  "provider": "apple", "connected_at": now.isoformat()})
        start = datetime.combine(self.today - timedelta(days=20), time.min, timezone.utc)
        synced = await self.webhook("heart_rate_variability.created", {
            "user_id": self.remote_user, "start_time": start.isoformat(), "end_time": now.isoformat()})
        self.assertEqual(synced["status"], "summaries_synced", synced)
        async with SessionLocal() as db:
            rows = (await db.scalars(select(DailySummary).where(DailySummary.patient_id == patient_id))).all()
        self.assertGreaterEqual(len(rows), 20)
        self.assertTrue(all(r.rhr_bpm is not None and r.total_sleep_minutes for r in rows))

        # Two weeks of Apple Health blood pressure, paired into readings.
        bp = await self.webhook("blood_pressure.created", {
            "user_id": self.remote_user, "provider": "apple",
            "start_time": (now - timedelta(days=14)).isoformat(), "end_time": now.isoformat()})
        self.assertEqual((bp["status"], bp["matched"]), ("spot_observations_synced", 14), bp)

        # A very high reading this morning pages on-call staff at once.
        high_at = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=5)
        self.add_bp(high_at, 186, 112)
        urgent = await self.webhook("blood_pressure.created", {
            "user_id": self.remote_user, "provider": "apple",
            "start_time": (high_at - timedelta(minutes=1)).isoformat(), "end_time": high_at.isoformat()})
        self.assertEqual(urgent["matched"], 1, urgent)
        kinds = [n["kind"] for n in (await self.clinic.get("/api/v1/doctor/me/notifications")).json()["notifications"]]
        self.assertIn("bp_urgent", kinds)

        # 6:30 prepare (scoring + 14-day BP patterns) and 7:00 digest.
        auth = {"Authorization": "Bearer " + self.job}
        for phase in ("prepare", "digest"):
            run = await self.clinic.post("/api/v1/jobs/run-daily-pipeline",
                                         json={"target_date": self.today.isoformat(), "phase": phase}, headers=auth)
            self.assertEqual(run.status_code, 200, run.text)
        digest = (await self.clinic.get("/api/v1/doctor/morning-digest", params={
            "clinic_id": CLINIC, "target_date": self.today.isoformat()})).json()
        self.assertEqual(digest["cohort_counts"]["total_monitored"], 1)
        self.assertEqual(digest["cohort_counts"]["unscored"], 0)

        alerts = (await self.clinic.get("/api/v1/doctor/alerts")).json()["alerts"]
        self.assertEqual(sorted(a["kind"] for a in alerts if a["patient_id"] == patient_id), ["trend", "urgent"])

        # Visit prep brief leads with home BP from the watch owner's cuff and the watch recovery data.
        await self.clinic.put(f"/api/v1/doctor/patients/{patient_id}/external-ids", json={"system": "mrn", "value": "AW-1"})
        visit = datetime.combine(self.today, time(16), ZONE).isoformat()
        await self.clinic.post("/api/v1/doctor/schedule/import-csv",
                               files={"file": ("d.csv", f"appointment_id,mrn,scheduled_start\nv-aw,AW-1,{visit}\n", "text/csv")})
        prep = (await self.clinic.get("/api/v1/doctor/schedule/day",
                                      params={"visit_date": self.today.isoformat()})).json()["visits"][0]["prep"]
        self.assertGreaterEqual(prep["wearable"]["synced_days_21d"], 20)
        self.assertEqual(prep["blood_pressure"]["latest"]["systolic"], 186)

        # The patient sees their own watch and blood pressure data in the portal.
        mine = (await self.browser.get("/api/v1/patient/my-data", params={"days": 21})).json()
        self.assertEqual(len(mine["blood_pressure"]), 15)
        self.assertEqual(mine["recovery"][-1]["source"], "ow:apple")
        answer = (await self.browser.post("/api/v1/patient/assistant", json={"question": "Is my pressure ok?"})).json()
        self.assertIn("911", answer["answer"])

        # Real-device test page: a Bluetooth cuff reading through the Companion, then every step passes.
        cuff = {"event_id": "ble:cuff-1:x", "kind": "blood_pressure", "measured_at": datetime.now(timezone.utc).isoformat(),
                "unit": "mmHg", "systolic": 132.0, "diastolic": 84.0, "quality": "ok",
                "source": {"provider": "winslow_ble_cuff", "writer": "herald_companion", "device_model": "Omron BP7350",
                           "device_id": "cuff-1", "device_type": "blood_pressure_monitor"}}
        sent = await self.iphone.post("/api/v1/mobile/spot-observations", json=cuff, headers=companion)
        self.assertEqual(sent.status_code, 200, sent.text)
        phone = (await self.iphone.get("/api/v1/mobile/status", headers=companion)).json()
        self.assertGreaterEqual(phone["health_days_21"], 20)
        self.assertIsNotNone(phone["blood_pressure_received_at"])
        check = (await self.clinic.get(f"/api/v1/doctor/patients/{patient_id}/device-check?sources=apple,cuff")).json()
        self.assertTrue(check["all_passed"], [s for s in check["steps"] if s["status"] != "pass"])

"""Lane C end to end: invite, consent, phone pairing with a Companion token, Bluetooth cuff and
Winslow Band intake, coexistence with an Apple Health reading, scoring, and revocation.

Runs only against a disposable PostgreSQL database whose name contains "validation"."""
import base64
import json
import os
import secrets
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

import httpx
from sqlalchemy import delete, select
from svix.webhooks import Webhook

from main import app
from models import (Base, DailySummary, DailyTriageScore, DeviceConnection, MobileDeviceToken, Patient,
                    SessionLocal, SourceReading, WearableReceipt, engine)
from test_provider_period_fixture import period, sleep_event

CLINIC_ID = "clinic_sj_sports_med"
CLINIC = "https://clinic.example"


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class LaneCEndToEndTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.patient, self.remote = str(uuid4()), str(uuid4())
        self.secret = "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()
        self.day = datetime.now(timezone.utc).date().isoformat()
        self.message_ids = []
        async with SessionLocal.begin() as db:
            db.add(Patient(id=self.patient, clinic_id=CLINIC_ID, full_name="Lane C Test", age=58,
                           phone_e164="+15555550199", assigned_clinician_id="dr_patel_01"))
        external = f"winslow:{CLINIC_ID}:{self.patient}"
        apple = {"provider": "apple", "source": "Apple Health", "device": "Test Watch"}

        def upstream(request):
            path = request.url.path
            if path.endswith("/token"):
                return httpx.Response(200, json={"access_token": "a", "refresh_token": "r", "token_type": "bearer"})
            if path.endswith("/providers"):
                if request.url.params.get("cloud_only") == "true":
                    return httpx.Response(200, json=[])
                return httpx.Response(200, json=[{"provider": "apple", "name": "Apple Health",
                                                  "credentials_configured": True, "is_enabled": True,
                                                  "has_cloud_api": False}])
            if path.endswith("/users"):
                return httpx.Response(200, json={"items": [{"id": self.remote, "external_user_id": external}]})
            if path.endswith("/connections"):
                return httpx.Response(200, json=[{"user_id": self.remote, "provider": "apple", "status": "active"}])
            if path.endswith("/timeseries"):
                return httpx.Response(200, json={"data": [period(self.day, apple, "resting_heart_rate", "bpm", 58)],
                                                  "pagination": {"has_more": False}})
            if path.endswith("/events/sleep"):
                return httpx.Response(200, json={"data": [sleep_event(self.day, apple, 420)],
                                                  "pagination": {"has_more": False}})
            raise AssertionError(path)

        real = httpx.AsyncClient
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_PUBLIC_URL": CLINIC, "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC_ID,
            "WINSLOW_MOBILE_PROVIDERS": "apple", "OPEN_WEARABLES_SDK_APP_ID": "id",
            "OPEN_WEARABLES_SDK_APP_SECRET": "secret", "OPEN_WEARABLES_URL": "https://ow.example",
            "OPEN_WEARABLES_API_KEY": "key", "OPEN_WEARABLES_WEBHOOK_SECRET": self.secret}))
        self.enterContext(patch("httpx.AsyncClient", side_effect=lambda *a, **kw: real(
            *a, **kw, transport=httpx.MockTransport(upstream))))
        transport = httpx.ASGITransport(app=app)
        self.browser = await self.enterAsyncContext(real(base_url=CLINIC, transport=transport,
                                                         headers={"Origin": CLINIC}))
        self.phone = await self.enterAsyncContext(real(base_url=CLINIC, transport=transport))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            await db.execute(delete(WearableReceipt).where(WearableReceipt.id.in_(self.message_ids)))
            await db.execute(delete(Patient).where(Patient.id == self.patient))
        await engine.dispose()

    async def enroll_and_pair(self):
        invited = (await self.browser.post("/api/v1/onboarding/invite", json={"patient_id": self.patient})).json()
        await self.browser.post("/api/v1/onboarding/exchange",
                                json={"token": invited["invite_url"].split("#token=")[1]})
        info = (await self.browser.get("/api/v1/patient/session")).json()
        consent = await self.browser.post("/api/v1/patient/consent",
                                          json={"accepted": True, "version": info["consent_version"]})
        self.assertEqual(consent.status_code, 200, consent.text)
        code = (await self.browser.post("/api/v1/patient/mobile-pairing", json={"provider": "apple"})).json()["code"]
        reply = await self.phone.post("/api/v1/mobile/exchange",
                                      json={"provider": "apple", "code": code, "include_companion_token": True})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertIn("companionToken", reply.json())
        return {"Authorization": "Bearer " + reply.json()["companionToken"]}

    def band(self, **extra):
        return {"summary_date": self.day, "hardware_serial": "WB1-0001", "firmware_version": "1.0.3",
                "verified_skin_contact_hours": 7.5, "rhr_bpm": 61, "hrv_rmssd_ms": 44,
                "total_sleep_minutes": 400, **extra}

    def cuff(self, event_id="cuff-1", systolic=138, diastolic=86):
        return {"event_id": event_id, "kind": "blood_pressure", "unit": "mmHg",
                "measured_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                "source": {"provider": "ble_cuff", "device_model": "Generic 0x1810", "device_id": "AA:BB"},
                "systolic": systolic, "diastolic": diastolic}

    async def apple_webhook(self):
        now = datetime.now(timezone.utc)
        message_id = "lanec-" + self.patient
        self.message_ids.append(message_id)
        raw = json.dumps({"type": "sleep.created", "data": {"user_id": self.remote, "start_time": now.isoformat(),
                                                           "end_time": now.isoformat()}})
        headers = {"svix-id": message_id, "svix-timestamp": str(int(now.timestamp())),
                   "svix-signature": Webhook(self.secret).sign(message_id, now, raw),
                   "content-type": "application/json"}
        reply = await self.phone.post("/api/v1/webhooks/open-wearables", content=raw, headers=headers)
        self.assertEqual(reply.status_code, 200, reply.text)

    async def test_cuff_and_band_intake_through_api(self):
        self.assertEqual((await self.phone.post("/api/v1/mobile/spot-observations", json=self.cuff(),
                                                headers={"Authorization": "Bearer nope"})).status_code, 401)
        auth = await self.enroll_and_pair()

        # Bluetooth cuff reading lands in the clinic's spot chart, idempotently.
        # Same reading sent twice (one payload, so a second boundary between calls can't change measured_at).
        reading = self.cuff()
        first = await self.phone.post("/api/v1/mobile/spot-observations", json=reading, headers=auth)
        self.assertEqual(first.json()["status"], "recorded", first.text)
        again = await self.phone.post("/api/v1/mobile/spot-observations", json=reading, headers=auth)
        self.assertEqual(again.json()["status"], "already_recorded")
        self.assertEqual((await self.phone.post("/api/v1/mobile/spot-observations", json={**reading, "systolic": 150},
                                                headers=auth)).status_code, 409)
        self.assertEqual((await self.phone.post("/api/v1/mobile/spot-observations",
                                                json=self.cuff("bad", 80, 90), headers=auth)).status_code, 422)
        chart = (await self.browser.get(f"/api/v1/doctor/patients/{self.patient}/spot-observations",
                                        params={"as_of": (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat()})).json()
        self.assertEqual([(o["systolic"], o["diastolic"], o["origin"]) for o in chart["observations"]],
                         [(138, 86, "companion")])

        # Band first: it owns the day and gets scored.
        reply = await self.phone.post("/api/v1/mobile/band/daily-summary", json=self.band(), headers=auth)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertTrue(reply.json()["selected_for_rounds"])
        async with SessionLocal() as db:
            row = await db.scalar(select(DailySummary).where(DailySummary.patient_id == self.patient))
            self.assertEqual((row.provider, row.rhr_bpm, row.wear_time_hours), ("winslow_band_v1", 61, 7.5))
            self.assertIsNotNone(await db.scalar(select(DailyTriageScore).where(
                DailyTriageScore.patient_id == self.patient)))
            self.assertEqual((await db.get(DeviceConnection, (self.patient, "winslow_band_v1"))).status, "active")

        # Apple Health arrives later the same day: both are archived, the band stays selected.
        await self.apple_webhook()
        async with SessionLocal() as db:
            providers = set(await db.scalars(select(SourceReading.provider).where(
                SourceReading.patient_id == self.patient)))
            self.assertIn("winslow_band_v1", providers)
            self.assertTrue(any(p != "winslow_band_v1" for p in providers), providers)
            row = await db.scalar(select(DailySummary).where(DailySummary.patient_id == self.patient))
            self.assertEqual(row.provider, "winslow_band_v1")

        # A later band upload for the same day must not wipe Apple's archived reading.
        reply = await self.phone.post("/api/v1/mobile/band/daily-summary", json=self.band(rhr_bpm=63), headers=auth)
        self.assertEqual(reply.status_code, 200, reply.text)
        async with SessionLocal() as db:
            self.assertEqual(len(set(await db.scalars(select(SourceReading.provider).where(
                SourceReading.patient_id == self.patient)))), 2)

        # Stopping sharing cuts the phone off and revokes its Companion token.
        await self.browser.post("/api/v1/patient/revoke", json={})
        blocked = await self.phone.post("/api/v1/mobile/spot-observations", json=self.cuff("after"), headers=auth)
        self.assertEqual(blocked.status_code, 401)
        async with SessionLocal() as db:
            self.assertIsNotNone(await db.scalar(select(MobileDeviceToken.revoked_at).where(
                MobileDeviceToken.patient_id == self.patient)))

    async def test_band_after_cloud_source_does_not_overwrite_day(self):
        auth = await self.enroll_and_pair()
        await self.apple_webhook()
        async with SessionLocal() as db:
            before = await db.scalar(select(DailySummary).where(DailySummary.patient_id == self.patient))
            self.assertIsNotNone(before)
            apple_provider, apple_rhr = before.provider, before.rhr_bpm
        reply = await self.phone.post("/api/v1/mobile/band/daily-summary", json=self.band(), headers=auth)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertFalse(reply.json()["selected_for_rounds"])
        async with SessionLocal() as db:
            after = await db.scalar(select(DailySummary).where(DailySummary.patient_id == self.patient))
            self.assertEqual((after.provider, after.rhr_bpm), (apple_provider, apple_rhr))

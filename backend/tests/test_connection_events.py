"""Signed Open Wearables connection notifications under a consented synthetic identity."""
import base64
import json
import os
import secrets
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4

from test_provider_period_fixture import period

import httpx
from sqlalchemy import delete, select
from svix.webhooks import Webhook

from device_registry import connection_rows
from main import app
from models import (Base, DailySummary, DailyTriageScore, DeviceConnection, Patient,
                    SessionLocal, SourceReading, WearableEnrollment, WearableReceipt, engine)


def lifecycle_payload(created, user_id, connection_id, at, provider="oura"):
    data = {"user_id": str(user_id), "connection_id": str(connection_id), "provider": provider}
    if created:
        data["connected_at"] = at.isoformat()
        return {"type": "connection.created", "data": data}
    data.update(revoked_at=at.isoformat(), reason="refresh_failed")
    return {"type": "connection.revoked", "data": data}


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class ConnectionEventTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        self.patient = str(uuid4())
        self.user = str(uuid4())
        self.connection = uuid4()
        self.clinic = "lifecycle-test"
        self.secret = "whsec_" + base64.b64encode(secrets.token_bytes(32)).decode()
        self.now = datetime.now(timezone.utc)
        self.remote = []
        self.upstream_calls = 0
        self.http_status = 200
        self.summaries = {}
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with SessionLocal.begin() as db:
            db.add(Patient(id=self.patient, clinic_id=self.clinic, age=40, full_name="Lifecycle fixture",
                           assigned_clinician_id="fixture", phone_e164="+15555550100"))
            await db.flush()
            db.add(WearableEnrollment(patient_id=self.patient, clinic_id=self.clinic, user_id=self.user,
                                      consent_version="fixture", consent_text="synthetic", consented_at=self.now))
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)
        self.enterContext(patch.dict(os.environ, OPEN_WEARABLES_URL="https://ow.example",
                                     OPEN_WEARABLES_API_KEY="fixture", OPEN_WEARABLES_WEBHOOK_SECRET=self.secret))
        client_class = httpx.AsyncClient
        self.enterContext(patch("device_registry.httpx.AsyncClient", side_effect=lambda **kwargs:
                          client_class(transport=httpx.MockTransport(self.handle_upstream), **kwargs)))

    def handle_upstream(self, request):
        if request.url.path == f"/api/v1/users/{self.user}/timeseries":
            params = request.url.params
            self.assertEqual(params["source_selection"], "all")
            self.assertEqual(params["resolution"], "1day")
            records = [row for row in self.summaries["periods"]
                       if params["start_time"][:10] <= row["timestamp"][:10] <= params["end_time"][:10]]
            return httpx.Response(200, json={"data": records, "pagination": {"has_more": False}})
        if request.url.path.endswith(("/events/sleep", "/health-scores")):
            self.assertEqual(request.url.params["provider"], self.remote[0]["provider"])
            if request.url.path.endswith("/health-scores"):
                self.assertEqual(request.url.params["category"], "recovery")
                params = request.url.params
                rows = [row for row in self.summaries["scores"]
                        if params["start_date"] <= row["recorded_at"][:10] <= params["end_date"]]
                return httpx.Response(200, json={"data": rows, "pagination": {"has_more": False}})
            return httpx.Response(200, json={"data": [], "pagination": {"has_more": False}})
        self.assertEqual(request.url.path, f"/api/v1/users/{self.user}/connections")
        self.assertEqual(request.headers["X-Open-Wearables-API-Key"], "fixture")
        self.upstream_calls += 1
        return httpx.Response(self.http_status, json=self.remote)

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            await db.execute(delete(Patient).where(Patient.id == self.patient))
            await db.execute(delete(WearableReceipt).where(WearableReceipt.id.startswith(self.patient)))
        await engine.dispose()

    async def post(self, key, payload):
        body = json.dumps(payload)
        key = self.patient + key
        now = datetime.now(timezone.utc)
        return await self.client.post("/api/v1/webhooks/open-wearables", content=body, headers={
            "svix-id": key, "svix-timestamp": str(int(now.timestamp())),
            "svix-signature": Webhook(self.secret).sign(key, now, body), "content-type": "application/json"})

    async def state(self):
        async with SessionLocal() as db:
            rows = await connection_rows(db, self.clinic, self.now.date(), self.patient)
            return rows[0] if rows else None

    async def test_status_without_measurements_and_out_of_order_delivery(self):
        created = lifecycle_payload(True, self.user, self.connection, self.now)
        revoked = lifecycle_payload(False, self.user, self.connection, self.now)
        self.assertEqual((await self.post("link", created)).status_code, 503)
        self.assertIsNone(await self.state())
        self.remote = [{"user_id": self.user, "provider": "oura", "status": "active"}]
        self.assertEqual((await self.post("link", created)).json()["status"], "connections_verified")
        self.assertEqual((await self.state())["status"], "Linked · waiting for first reading")
        calls = self.upstream_calls
        self.assertEqual((await self.post("link", created)).json()["status"], "already_processed")
        self.assertEqual((await self.post("link", revoked)).status_code, 409)
        self.assertEqual(self.upstream_calls, calls)
        day = date(2026, 11, 15)
        async with SessionLocal.begin() as db:
            (await db.get(DeviceConnection, (self.patient, "oura"))).latest_day = day
        self.remote[0]["status"] = "expired"
        self.http_status = 503
        self.assertEqual((await self.post("end", revoked)).status_code, 502)
        self.http_status = 200
        self.assertEqual((await self.post("end", revoked)).status_code, 200)
        self.assertEqual((await self.state())["status"], "Reconnect required")
        old = self.now - timedelta(days=3)
        self.remote = []
        self.assertEqual((await self.post("old-create", lifecycle_payload(True, self.user, self.connection, old))).status_code, 200)
        row = await self.state()
        self.assertEqual((row["status"], row["latest_day"], row["can_import"]), ("Disconnected", day, False))
        self.remote = [{"user_id": self.user, "provider": "oura", "status": "active"}]
        self.assertEqual((await self.post("old-revoke", lifecycle_payload(False, self.user, self.connection, old))).status_code, 200)
        self.assertTrue((await self.state())["can_import"])
        async with SessionLocal() as db:
            for table in (SourceReading, DailySummary, DailyTriageScore):
                self.assertIsNone(await db.scalar(select(table).where(table.patient_id == self.patient)))

    async def test_consent_identity_and_contract(self):
        event = lifecycle_payload(True, self.user, self.connection, self.now)
        self.remote = [{"user_id": str(uuid4()), "provider": "oura", "status": "active"}]
        self.assertEqual((await self.post("wrong-user", event)).status_code, 502)
        self.assertIsNone(await self.state())
        self.assertEqual((await self.post("invalid", {"type": "connection.created", "data": {"user_id": self.user}})).status_code, 422)
        async with SessionLocal.begin() as db:
            (await db.get(WearableEnrollment, self.patient)).revoked_at = self.now
        self.assertEqual((await self.post("after-consent-ended", event)).status_code, 410)
        self.assertEqual(self.upstream_calls, 1)

    async def test_garmin_delivery(self):
        await self.check_provider_delivery("garmin", "resting_heart_rate", 57)

    async def test_whoop_delivery(self):
        await self.check_provider_delivery("whoop", "heart_rate_variability_rmssd", 48)

    async def check_provider_delivery(self, provider, metric, value):
        self.remote = [{"provider": provider, "user_id": self.user, "status": "active"}]
        created = lifecycle_payload(True, self.user, self.connection, self.now, provider)
        self.assertEqual((await self.post("created", created)).json()["status"], "connections_verified")
        self.assertEqual((await self.state())["status"], "Linked · waiting for first reading")
        unit = "bpm" if provider == "garmin" else "ms"
        self.summaries = {"periods": [], "scores": []}

        def measurement(at):
            timestamp = at.isoformat()
            return {"type": f"series.{metric}.created", "data": {
                "user_id": self.user, "provider": provider, "series_type": metric, "sample_count": 1,
                "start_time": timestamp, "end_time": timestamp,
                "samples": [{"timestamp": timestamp, "value": value}], "sync": None,
            }}

        async def technical_row():
            with patch.dict(os.environ, WINSLOW_AUTH_MODE="demo", WINSLOW_CLINIC_ID=self.clinic,
                            WINSLOW_TIMEZONE="UTC"):
                result = await self.client.get("/api/v1/operations")
            self.assertEqual(result.status_code, 200, result.text)
            matching = [row for row in result.json()["source_monitoring"] if row["patient_id"] == self.patient]
            self.assertEqual(len(matching), 1)
            return matching[0]

        received_first_day = None
        for key, at in (("first", self.now), ("late", self.now - timedelta(days=6))):
            day = at.date().isoformat()
            row = period(day, {"provider": provider}, metric, unit, value)
            event = measurement(at)
            # A temporarily empty summary endpoint must allow a later delivery to retry.
            self.assertEqual((await self.post(key, event)).status_code, 503)
            if provider == "whoop":
                self.summaries["scores"].append({
                    "id": str(uuid4()), "category": "recovery", "provider": provider, "value": 76,
                    "recorded_at": at.isoformat(), "zone_offset": "+00:00", "source": {"provider": provider},
                    "components": {"hrv_rmssd_milli": {"value": value}},
                })
            else:
                self.summaries["periods"].append(row)
            result = await self.post(key, event)
            self.assertEqual(result.json()["dates"], [day])
            snapshot = await technical_row()
            self.assertEqual(snapshot["measurement_day"], self.now.date().isoformat())
            self.assertEqual(snapshot["freshness"], "current")
            self.assertIsNone(snapshot["provider_last_synced_at"])
            if key == "first":
                received_first_day = snapshot["received_at"]
                self.assertIsNotNone(received_first_day)
            self.assertEqual(snapshot["received_at"], received_first_day)
            self.assertEqual((await self.post(key, event)).json()["status"], "already_processed")
            self.assertEqual((await technical_row())["received_at"], received_first_day)
            self.assertEqual((await self.state())["latest_day"], self.now.date())
        async with SessionLocal() as db:
            rows = (await db.scalars(select(SourceReading).where(SourceReading.patient_id == self.patient))).all()
            self.assertEqual(len(rows), 2)
            for row in rows:
                self.assertEqual(row.provider, "ow:" + provider)
                self.assertEqual(row.measured["rhr_bpm" if provider == "garmin" else "hrv_rmssd_ms"], value)
                self.assertIsNone(row.measured["spo2_mean_pct"])
                self.assertIsNone(row.measured["wear_time_hours"])
        self.remote = []
        revoked = lifecycle_payload(False, self.user, self.connection, self.now, provider)
        self.assertEqual((await self.post("revoked", revoked)).json()["status"], "connections_verified")
        self.assertEqual((await self.state())["status"], "Disconnected")
        self.assertEqual((await self.post("after-revoke", measurement(self.now))).json()["dates"], [])

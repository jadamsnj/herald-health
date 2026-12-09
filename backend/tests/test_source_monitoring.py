"""Per-source technical monitoring across real API and PostgreSQL boundaries."""
import os
import unittest
from hashlib import sha256
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete

from device_registry import verify_connections
from main import app
from models import Base, Patient, PatientSession, SessionLocal, SourceReading, WearableEnrollment, engine
from patient_access import token_hash


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class SourceMonitoringTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        self.clinic = "telemetry-" + uuid4().hex
        self.patient, self.neighbor, self.outside, self.inactive = (str(uuid4()) for _ in range(4))
        self.remote, self.token = str(uuid4()), uuid4().hex
        self.now = datetime.now(timezone.utc)
        self.today = self.now.astimezone(ZoneInfo("Pacific/Honolulu")).date()
        self.sync = self.now - timedelta(days=4)
        self.enterContext(patch.dict(os.environ, WINSLOW_CLINIC_ID=self.clinic, WINSLOW_AUTH_MODE="demo",
                                     WINSLOW_TIMEZONE="Pacific/Honolulu", WINSLOW_DEMO_DATE="2020-01-01"))
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with SessionLocal.begin() as db:
            for patient_id in (self.patient, self.neighbor, self.outside, self.inactive):
                db.add(Patient(id=patient_id, clinic_id="elsewhere" if patient_id == self.outside else self.clinic,
                               is_active=patient_id != self.inactive, full_name="Synthetic source",
                               age=40, phone_e164="+15555550100", assigned_clinician_id="demo"))
            await db.flush()
            db.add(PatientSession(patient_id=self.patient, token_hash=token_hash(self.token),
                                  expires_at=self.now + timedelta(hours=1)))
            db.add(WearableEnrollment(patient_id=self.patient, clinic_id=self.clinic, user_id=self.remote,
                                      consent_version="test", consent_text="synthetic", consented_at=self.now))
        self.client = httpx.AsyncClient(base_url="http://test", transport=httpx.ASGITransport(app=app),
                                       cookies={"winslow_patient": self.token})
        self.addAsyncCleanup(self.client.aclose)

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            await db.execute(delete(Patient).where(Patient.id.in_(
                (self.patient, self.neighbor, self.outside, self.inactive))))
        await engine.dispose()

    def reading(self, patient, day, source, key, received):
        measured = {"source": {"provider": source, "device": key, "device_type": "watch",
                               "source": source.upper(), "device_id": "private-serial-" + key},
                    "sampling_window": "source_scoped_observations",
                    "wear_time_hours": None, "total_sleep_minutes": 400, "garmin_body_battery": 95}
        return SourceReading(patient_id=patient, summary_date=day, provider="ow:" + source,
                             device_key=sha256(key.encode()).hexdigest(), measured=measured, observed_at=received)

    async def verify(self):
        identity = SimpleNamespace(patient_id=self.patient, user_id=self.remote)
        rows = [{"user_id": self.remote, "provider": provider, "status": "active",
                 "last_synced_at": self.sync.isoformat() if provider == "garmin" else None}
                for provider in ("garmin", "whoop", "oura")]
        async with httpx.AsyncClient(base_url="https://fixture.invalid",
                                     transport=httpx.MockTransport(lambda req: httpx.Response(200, json=rows))) as client:
            async with SessionLocal.begin() as db:
                await verify_connections(db, client, identity)

    async def test_clinic_patient_scope_measurement_and_provider_clocks(self):
        await self.verify()
        old = self.today - timedelta(days=4)
        received = self.now - timedelta(days=2)
        async with SessionLocal.begin() as db:
            db.add_all([
                self.reading(self.patient, old, "garmin", "First Watch", received),
                self.reading(self.patient, old - timedelta(days=3), "garmin", "First Watch", self.now),
                self.reading(self.patient, self.today, "garmin", "Second Watch", self.now),
                self.reading(self.patient, self.today, "whoop", "Band", self.now),
                self.reading(self.patient, self.today + timedelta(days=1), "whoop", "Band", self.now),
                *[self.reading(other, self.today, "garmin", "Other", self.now)
                  for other in (self.neighbor, self.outside, self.inactive)],
            ])
        response = await self.client.get("/api/v1/operations")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["source_monitoring_date"], self.today.isoformat())
        rows = response.json()["source_monitoring"]
        self.assertEqual({r["patient_id"] for r in rows}, {self.patient, self.neighbor})
        own = [r for r in rows if r["patient_id"] == self.patient]
        self.assertEqual(len(own), 4)
        by_model = {r["device_model"]: r for r in own if r["device_model"]}
        first, second, band = (by_model[key] for key in ("First Watch", "Second Watch", "Band"))
        self.assertEqual((first["measurement_day"], first["freshness"]), (old.isoformat(), "delayed"))
        self.assertEqual(datetime.fromisoformat(first["received_at"]), received)
        self.assertEqual(datetime.fromisoformat(first["provider_last_synced_at"]), self.sync)
        self.assertGreater(datetime.fromisoformat(first["connection_checked_at"]), self.sync)
        self.assertEqual(first["provider_sync_freshness"], "delayed")
        self.assertEqual(second["freshness"], "current")
        self.assertEqual(band["freshness"], "future_date")
        self.assertEqual(band["measurement_day"], self.today.isoformat())
        self.assertEqual(band["future_measurement_day"], (self.today + timedelta(days=1)).isoformat())
        self.assertIsNone(band["provider_last_synced_at"])
        self.assertEqual(band["provider_sync_freshness"], "unknown")
        self.assertEqual(next(r for r in own if r["provider"] == "oura")["freshness"], "awaiting_reading")
        for row in own:
            for field in ("wear_time_hours", "battery_percent", "device_available"):
                self.assertIsNone(row[field])
        self.assertNotIn("private-serial", response.text)
        patient = (await self.client.get("/api/v1/patient/session")).json()
        self.assertEqual(len(patient["source_monitoring"]), 4)
        self.assertEqual({r["patient_id"] for r in patient["source_monitoring"]}, {self.patient})

        async with SessionLocal.begin() as db:
            (await db.get(WearableEnrollment, self.patient)).revoked_at = self.now
        patient = (await self.client.get("/api/v1/patient/session")).json()
        self.assertEqual(patient["source_monitoring"], [])
        clinic = (await self.client.get("/api/v1/operations")).json()
        self.assertEqual({r["connection_status"] for r in clinic["source_monitoring"]
                          if r["patient_id"] == self.patient}, {"sharing_stopped"})
        with patch.dict(os.environ, WINSLOW_AUTH_MODE="cognito"):
            self.assertEqual((await self.client.get("/api/v1/operations")).status_code, 401)

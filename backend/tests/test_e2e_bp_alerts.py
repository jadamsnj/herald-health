"""Blood pressure alerts end to end: an urgent reading pages on-call staff; a 14-day rising pattern
soft-pings care coordinators, reminds daily while it persists, and closes when it clears."""
import os
import secrets
import unittest
from datetime import date, datetime, time, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from cryptography.fernet import Fernet
from sqlalchemy import delete, func, select

from bp_alerts import AlertConfig, assess_trend, evaluate_trends
from main import app
from models import (Base, BPAlert, ClinicianNotification, DeliveryOutbox, DigestSubscription, Patient, PipelineRun,
                    SessionLocal, SpotObservation, engine)
from spot_observations import Observation, Source, record

CLINIC = "clinic_bp_validation"
ORIGIN = "https://clinic.example"
ZONE = ZoneInfo("America/New_York")
END = date(2026, 12, 8)


class TrendRuleTests(unittest.TestCase):
    def test_needs_enough_days(self):
        self.assertIsNone(assess_trend({END: (150, 95)}, END, AlertConfig()))

    def test_stable_normal_has_no_reasons(self):
        daily = {END - timedelta(days=i): (118 + i % 3, 76) for i in range(10)}
        reasons, stats = assess_trend(daily, END, AlertConfig())
        self.assertEqual(reasons, [])
        self.assertEqual(stats["days_with_readings"], 10)

    def test_rising_pattern_below_average_threshold_is_caught(self):
        daily = {END - timedelta(days=13 - i): (110 + i * 1.2, 72) for i in range(14)}
        reasons, stats = assess_trend(daily, END, AlertConfig())
        self.assertEqual(len(reasons), 1)
        self.assertIn("rising", reasons[0])
        self.assertLess(stats["mean_systolic"], 130)

    def test_clinic_can_override_thresholds(self):
        daily = {END - timedelta(days=i): (128, 78) for i in range(8)}
        self.assertEqual(assess_trend(daily, END, AlertConfig())[0], [])
        self.assertEqual(len(assess_trend(daily, END, AlertConfig(elevated_mean_systolic=125))[0]), 1)


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class BPAlertEndToEndTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.patient_id = str(uuid4())
        self.job_token = secrets.token_urlsafe(40)
        now = datetime.now(timezone.utc)
        async with SessionLocal.begin() as db:
            db.add(Patient(id=self.patient_id, clinic_id=CLINIC, full_name="Synthetic BP Patient", age=61,
                           phone_e164="+15555550401", assigned_clinician_id="dr_a"))
            db.add(DigestSubscription(clinician_id="coord_a", clinic_id=CLINIC, channels=["web"], role="care_coordinator",
                                      updated_at=now))
            db.add(DigestSubscription(clinician_id="oncall_a", clinic_id=CLINIC, channels=["web", "sms"],
                                      phone_e164="+15555550499", role="on_call", updated_at=now))
            db.add(DigestSubscription(clinician_id="dr_a", clinic_id=CLINIC, channels=["web"], updated_at=now))
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "coord_a",
            "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_JOB_TOKEN": self.job_token, "WINSLOW_TIMEZONE": "America/New_York",
            "WINSLOW_DELIVERY_KEY": Fernet.generate_key().decode(), "TELNYX_API_KEY": "t", "TELNYX_FROM": "+15555550000"}))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (ClinicianNotification, DigestSubscription, PipelineRun):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(DeliveryOutbox))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    async def add_reading(self, day, systolic, diastolic, hour=8):
        async with SessionLocal.begin() as db:
            patient = await db.get(Patient, self.patient_id)
            when = datetime.combine(day, time(hour), ZONE)
            return await record(db, patient, "companion", Observation(
                event_id=f"{day}-{hour}", kind="blood_pressure", measured_at=when, unit="mmHg",
                source=Source(provider="ble_cuff", device_id="cuff"), systolic=systolic, diastolic=diastolic))

    async def notes(self, clinician, kind=None):
        async with SessionLocal() as db:
            query = select(ClinicianNotification).where(ClinicianNotification.clinic_id == CLINIC,
                                                        ClinicianNotification.clinician_id == clinician)
            if kind:
                query = query.where(ClinicianNotification.kind == kind)
            return (await db.scalars(query)).all()

    async def test_urgent_reading_pages_on_call(self):
        with patch("bp_alerts.delivery_enabled", return_value=True), patch("delivery.enabled", return_value=True):
            self.assertEqual(await self.add_reading(END, 186, 98), "recorded")
            await self.add_reading(END, 186, 98)  # replayed delivery: no second page
        pages = await self.notes("oncall_a", "bp_urgent")
        self.assertEqual(len(pages), 1)
        self.assertIn("186/98", pages[0].body)
        self.assertEqual(await self.notes("coord_a", "bp_urgent"), [])
        async with SessionLocal() as db:
            self.assertEqual(await db.scalar(select(func.count()).select_from(DeliveryOutbox)), 1)
        alerts = (await self.client.get("/api/v1/doctor/alerts")).json()["alerts"]
        self.assertEqual([(a["kind"], a["patient_name"]) for a in alerts], [("urgent", "Synthetic BP Patient")])
        resolved = await self.client.post(f"/api/v1/doctor/alerts/{alerts[0]['id']}/resolve")
        self.assertEqual(resolved.json(), {"status": "resolved", "resolved_by": "coord_a"})
        self.assertEqual((await self.client.get("/api/v1/doctor/alerts")).json()["alerts"], [])
        # Below threshold: nothing.
        await self.add_reading(END - timedelta(days=1), 150, 95)
        self.assertEqual(len(await self.notes("oncall_a", "bp_urgent")), 1)

    async def test_trend_soft_ping_daily_reminder_and_clear(self):
        for i in range(14):  # 120 -> about 140 systolic over two weeks, no single urgent value
            await self.add_reading(END - timedelta(days=13 - i), 120 + i * 1.5, 78 + i * 0.3)
        run = await self.client.post("/api/v1/jobs/run-daily-pipeline", json={"target_date": END.isoformat(), "phase": "prepare"},
                                     headers={"Authorization": "Bearer " + self.job_token})
        self.assertIn(run.status_code, (200, 503), run.text)
        self.assertEqual(run.json()["bp_trends"], {"opened": 1, "reminded": 0, "cleared": 0})
        ping = await self.notes("coord_a", "bp_trend")
        self.assertEqual(len(ping), 1)
        self.assertIn("rising", ping[0].body)
        self.assertEqual(await self.notes("dr_a", "bp_trend"), [])  # coordinators get the soft ping
        async with SessionLocal() as db:
            self.assertEqual(await db.scalar(select(func.count()).select_from(DeliveryOutbox)), 0)  # no page

        next_day = END + timedelta(days=1)
        await self.add_reading(next_day, 142, 86)
        async with SessionLocal.begin() as db:
            self.assertEqual((await evaluate_trends(db, CLINIC, next_day))["reminded"], 1)
        async with SessionLocal.begin() as db:
            self.assertEqual((await evaluate_trends(db, CLINIC, next_day))["reminded"], 0)  # once a day
        self.assertEqual(len(await self.notes("coord_a", "bp_trend_reminder")), 1)

        # Two weeks of normal readings clear the pattern and close the alert.
        later = next_day + timedelta(days=14)
        for i in range(14):
            await self.add_reading(later - timedelta(days=i), 118, 76)
        async with SessionLocal.begin() as db:
            self.assertEqual((await evaluate_trends(db, CLINIC, later))["cleared"], 1)
        async with SessionLocal() as db:
            alert = await db.scalar(select(BPAlert).where(BPAlert.patient_id == self.patient_id))
            self.assertEqual((alert.status, alert.resolved_by), ("resolved", "pattern_cleared"))

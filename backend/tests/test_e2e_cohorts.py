"""Cohort dashboard end to end: BP control against each patient's goal, ACC/AHA bands, patients without
recent readings counted on their own (never as at goal), adherence, overdue follow-ups, wearables, labs,
PHQ-9 bands, CGM time in range, an 8-week trend, and filters by tag, clinician and age."""
import os
import unittest
from datetime import datetime, time, timedelta, timezone
from unittest.mock import patch
from uuid import uuid4
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import delete

from main import app
from models import (AssessmentAssignment, Base, CareTask, DailySummary, GlucoseDaily, LabResult, Patient, SessionLocal,
                    SpotObservation, engine)

CLINIC = "clinic_cohort_validation"
ORIGIN = "https://clinic.example"
ZONE = ZoneInfo("America/New_York")


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class CohortTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        today = datetime.now(ZONE).date()
        now = datetime.now(timezone.utc)
        self.ids = {k: str(uuid4()) for k in ("controlled", "high", "quiet", "personal_goal")}
        async with SessionLocal.begin() as db:
            for (key, pid), age, clinician in zip(self.ids.items(), (45, 68, 77, 81), ("dr_a", "dr_a", "dr_b", "dr_a")):
                db.add(Patient(id=pid, clinic_id=CLINIC, full_name=f"Synthetic {key}", age=age, phone_e164="+15555550000",
                               assigned_clinician_id=clinician, tags=["Hypertension"] if key != "quiet" else [],
                               bp_goal_systolic=150 if key == "personal_goal" else None,
                               bp_goal_diastolic=90 if key == "personal_goal" else None))
            await db.flush()
            for back in range(30):
                day = today - timedelta(days=back)
                for key, (s, d) in {"controlled": (118, 76), "high": (146 + (0 if back > 10 else 6), 92),
                                    "personal_goal": (138, 84)}.items():
                    if key == "controlled" and back % 2:
                        continue  # 15 reading days: just under the adherence bar
                    db.add(SpotObservation(id=uuid4().hex, clinic_id=CLINIC, patient_id=self.ids[key],
                                           measured_at=datetime.combine(day, time(7), ZONE), origin="test",
                                           observation={"kind": "blood_pressure", "systolic": s, "diastolic": d}))
                if back < 5:
                    db.add(DailySummary(patient_id=self.ids["controlled"], clinic_id=CLINIC, summary_date=day, provider="whoop",
                                        last_sync_utc=now, steps=8200))
            # The quiet patient last measured 20 days ago.
            db.add(SpotObservation(id=uuid4().hex, clinic_id=CLINIC, patient_id=self.ids["quiet"],
                                   measured_at=datetime.combine(today - timedelta(days=20), time(7), ZONE), origin="test",
                                   observation={"kind": "blood_pressure", "systolic": 160, "diastolic": 95}))
            db.add(CareTask(id=str(uuid4()), clinic_id=CLINIC, patient_id=self.ids["high"], title="Recheck BP", assignee_id="dr_a", assignee_name="Dr. A",
                            due_on=today - timedelta(days=4), status="open", source="manual", created_by="dr_a", created_at=now))
            for pid, value, flag in ((self.ids["controlled"], 5.4, "N"), (self.ids["high"], 6.8, "H")):
                db.add(LabResult(id=str(uuid4()), clinic_id=CLINIC, patient_id=pid, code="4548-4", name="Hemoglobin A1c",
                                 value=value, unit="%", flag=flag, collected_at=now - timedelta(days=30), source="manual",
                                 source_ref=str(uuid4()), status="final", created_at=now))
            db.add(AssessmentAssignment(id=str(uuid4()), clinic_id=CLINIC, patient_id=self.ids["high"], form_key="phq9",
                                        form_name="PHQ-9", due_on=today, status="completed", assigned_by="dr_a",
                                        assigned_by_name="Dr. A", created_at=now, completed_at=now, answers={}, score=11,
                                        band="Moderate", flags=[], source="portal"))
            db.add(GlucoseDaily(clinic_id=CLINIC, patient_id=self.ids["high"], day=today - timedelta(days=1), readings=288,
                                mean_mg_dl=150, sd_mg_dl=40, time_in_range_pct=74, time_below_pct=1, time_very_low_pct=0,
                                time_above_pct=25, min_mg_dl=65, max_mg_dl=240, updated_at=now))
        self.enterContext(patch.dict(os.environ, {
            "WINSLOW_AUTH_MODE": "demo", "WINSLOW_CLINIC_ID": CLINIC, "WINSLOW_CLINICIAN_ID": "dr_a",
            "WINSLOW_PUBLIC_URL": ORIGIN, "WINSLOW_TIMEZONE": "America/New_York"}))
        self.client = await self.enterAsyncContext(httpx.AsyncClient(
            base_url=ORIGIN, transport=httpx.ASGITransport(app=app), headers={"Origin": ORIGIN}))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            for table in (AssessmentAssignment, CareTask, DailySummary, GlucoseDaily, LabResult, SpotObservation):
                await db.execute(delete(table).where(table.clinic_id == CLINIC))
            await db.execute(delete(Patient).where(Patient.clinic_id == CLINIC))
        await engine.dispose()

    async def test_dashboard(self):
        dash = (await self.client.get("/api/v1/doctor/cohorts/dashboard")).json()
        self.assertEqual(dash["patients"], 4)
        bp = dash["bp"]
        # controlled (118/76 vs 130/80) and personal_goal (138/84 vs 150/90) are at goal; high is not; quiet has no data.
        self.assertEqual((bp["patients_with_readings_7d"], bp["no_readings_7d"], bp["at_goal"]), (3, 1, 2))
        self.assertEqual(bp["at_goal_pct"], 66.7)
        bands = {b["band"]: b["patients"] for b in bp["bands"]}
        self.assertEqual(bands["Stage 2 (140/90 or higher)"], 1)
        self.assertEqual(bands["No readings in 7 days"], 1)
        self.assertEqual(len(bp["weekly_at_goal"]), 8)
        self.assertEqual(dash["adherence"]["adherent"], 2)  # high and personal_goal measured 30 of 30 days
        self.assertEqual(dash["follow_up"]["patients_overdue"], 1)
        self.assertEqual((dash["wearables"]["synced_7d"], dash["wearables"]["meeting_steps_target"]), (1, 1))
        a1c = next(l for l in dash["labs"] if l["code"] == "4548-4")
        self.assertEqual((a1c["patients_tested"], a1c["in_range"], a1c["not_tested_12m"]), (2, 1, 2))
        self.assertEqual(next(b for b in dash["assessments"]["phq9_bands"] if b["band"] == "Moderate")["patients"], 1)
        self.assertEqual((dash["glucose"]["patients_with_cgm"], dash["glucose"]["tir_at_least_70"]), (1, 1))
        self.assertEqual([r["patient_id"] for r in dash["above_goal"]], [self.ids["high"]])
        self.assertEqual(dash["above_goal"][0]["next_step"], "Plan follow-up")
        self.assertEqual([r["patient_id"] for r in dash["no_recent_readings"]], [self.ids["quiet"]])

        tagged = (await self.client.get("/api/v1/doctor/cohorts/dashboard?tag=hypertension")).json()
        self.assertEqual(tagged["patients"], 3)
        older = (await self.client.get("/api/v1/doctor/cohorts/dashboard?age_min=65&clinician=dr_a")).json()
        self.assertEqual(older["patients"], 2)
        self.assertEqual((await self.client.get("/api/v1/doctor/cohorts/dashboard?age_min=80&age_max=40")).status_code, 422)

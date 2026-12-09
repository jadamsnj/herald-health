import os
import unittest
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from sqlalchemy import select

from device_registry import display_state
from models import Base, DailySummary, Patient, RoundsSourcePreference, SessionLocal, SourceReading, engine
from queries import CLINIC_COHORT_ROLLUP_SQL
from source_readings import store_reading
from wearable_observations import Source, Summary
from wearables_bridge import normalize_day, source_key


class SourceTests(unittest.TestCase):
    def test_correction_age_and_consent_priority(self):
        today = date(2026, 12, 2)
        self.assertEqual(display_state("active", today - timedelta(days=5), today, False), "Reading delayed")
        self.assertEqual(display_state("active", today, today, True), "Sharing stopped")
        self.assertEqual(display_state("revoked", today, today, False), "Disconnected")

    def test_method_and_writer_provenance(self):
        source = Source(provider="apple", source="Apple Watch", device="Watch A")
        row = Summary(date=date(2026,12,2), source=source, avg_hrv_sdnn_ms=57)
        values, meta = normalize_day(SimpleNamespace(id="test", clinic_id="demo"), row)
        self.assertIsNone(values["hrv_rmssd_ms"])
        self.assertEqual(meta["hrv_sdnn_ms"], 57)
        self.assertIsNone(meta["wear_time_hours"])
        self.assertNotEqual(values["device_id"], source_key(source.model_copy(update={"source": "Other writer"})))


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class SourceDatabaseTests(unittest.IsolatedAsyncioTestCase):
    async def test_projection_baseline_and_stale_retry(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        key = str(uuid4())
        day = date(2026, 12, 2)
        now = datetime.now(timezone.utc)
        try:
            async with SessionLocal() as db:
                await db.begin()
                db.add(Patient(id=key, clinic_id=key, full_name="Fictional test", age=40,
                               phone_e164="+15550000001", assigned_clinician_id="test"))
                await db.flush()
                base = dict(patient_id=key, clinic_id=key, summary_date=day, provider="first",
                            last_sync_utc=now, wear_time_hours=12, rhr_bpm=65, steps=8000)
                for lag in range(1,9):
                    await store_reading(db, dict(base, summary_date=day - timedelta(days=lag)))
                await store_reading(db, base)
                self.assertFalse(await store_reading(db, dict(base, provider="second", rhr_bpm=88)))
                db.add(RoundsSourcePreference(patient_id=key, from_day=day, provider="second"))
                await db.flush()
                preferred = dict(base, provider="second", rhr_bpm=60)
                del preferred["steps"]
                self.assertTrue(await store_reading(db, preferred))
                self.assertFalse(await store_reading(db, dict(preferred, last_sync_utc=now-timedelta(minutes=5), rhr_bpm=90)))
                projection = await db.scalar(select(DailySummary).where(DailySummary.patient_id==key, DailySummary.summary_date==day).execution_options(populate_existing=True))
                self.assertEqual((projection.provider, projection.rhr_bpm, projection.steps), ("second", 60, None))
                sources = (await db.scalars(select(SourceReading).where(SourceReading.patient_id==key, SourceReading.summary_date==day))).all()
                self.assertEqual({r.provider:r.measured["rhr_bpm"] for r in sources}, {"first":65, "second":60})
                report = (await db.execute(CLINIC_COHORT_ROLLUP_SQL, {"clinic_id":key, "target_date":day})).one()
                self.assertEqual(report.baseline_days, 0)
                self.assertEqual(report.rhr_spark_7d, [None]*6+[60])
                self.assertEqual(report.transmitted_days_30d, 9)
                replay_day = day + timedelta(days=1)
                old = dict(base, summary_date=replay_day, provider="ow:garmin", device_id="summary-device",
                           rhr_bpm=60, spo2_mean_pct=88)
                await store_reading(db, old, {"sampling_window": "provider_daily_summary"})
                new = dict(base, summary_date=replay_day, provider="ow:garmin", device_id="period-device",
                           last_sync_utc=now + timedelta(seconds=1), rhr_bpm=65)
                await store_reading(db, new, {"sampling_window": "source_scoped_observations"})
                selected = await db.scalar(select(DailySummary).where(
                    DailySummary.patient_id == key, DailySummary.summary_date == replay_day
                ).execution_options(populate_existing=True))
                self.assertEqual((selected.device_id, selected.rhr_bpm, selected.spo2_mean_pct),
                                 ("period-device", 65, None))
                self.assertFalse(await store_reading(db, dict(new, device_id="second-period-device"),
                                                     {"sampling_window": "source_scoped_observations"}))
                await db.rollback()
        finally:
            await engine.dispose()

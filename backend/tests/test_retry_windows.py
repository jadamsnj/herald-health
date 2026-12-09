"""The aggregate-only / half-pair retry budget is durable: it survives a rolled-back delivery
and a process restart, and clears once real readings arrive."""
import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import delete, select

import spot_observations
from models import Base, SessionLocal, WebhookRetryWindow, engine


async def _rows(items):
    for item in items:
        yield item


def _bp(kind, value, aggregate=False):
    row = {"type": kind, "unit": "mmHg", "timestamp": "2026-12-01T12:30:00Z",
           "source": {"provider": "withings", "device": "BPM Connect", "device_id": "cuff_01"}, "value": value}
    if aggregate:
        row["is_daily_total"] = True
    return row


@unittest.skipUnless(os.getenv("WINSLOW_INTEGRATION_TESTS") == "true", "Requires disposable PostgreSQL")
class DurableRetryWindowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.assertIn("validation", engine.url.database)
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        self.patient = SimpleNamespace(id=str(uuid4()), clinic_id="clinic_sj_sports_med")
        self.event = SimpleNamespace(user_id=str(uuid4()), provider="withings",
                                     start_time=datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc),
                                     end_time=datetime(2026, 12, 1, 13, 0, tzinfo=timezone.utc))
        self.key = spot_observations._window_digest((self.patient.clinic_id, self.patient.id, "bp:withings",
                                                     self.event.start_time.isoformat(),
                                                     self.event.end_time.isoformat()))

    async def asyncTearDown(self):
        async with SessionLocal.begin() as db:
            await db.execute(delete(WebhookRetryWindow).where(WebhookRetryWindow.window_key == self.key))
        await engine.dispose()

    async def attempts(self):
        async with SessionLocal() as db:
            return await db.scalar(select(WebhookRetryWindow.attempts).where(WebhookRetryWindow.window_key == self.key))

    async def deliver(self, rows):
        # Each delivery uses its own transaction that is rolled back on error, like the webhook route.
        async with SessionLocal() as db:
            try:
                with patch("spot_observations.pages", side_effect=lambda *a, **kw: _rows(rows)):
                    result = await spot_observations.import_blood_pressure(db, None, self.patient, self.event)
                await db.commit()
                return result
            except HTTPException:
                await db.rollback()
                raise

    async def test_half_pair_budget_survives_rollback_and_restart(self):
        half = [_bp("blood_pressure_systolic", 128.0)]
        for expected in (1, 2):
            with self.assertRaises(HTTPException) as raised:
                await self.deliver(half)
            self.assertEqual(raised.exception.status_code, 503)
            self.assertEqual(await self.attempts(), expected)
        await engine.dispose()  # simulate a restart: no in-process state is left
        result = await self.deliver(half)
        self.assertEqual(result, {"status": "spot_observations_synced", "recorded": 0, "matched": 0})
        self.assertIsNone(await self.attempts())

    async def test_real_pair_clears_budget(self):
        with self.assertRaises(HTTPException):
            await self.deliver([_bp("blood_pressure_systolic", 128.0, aggregate=True)])
        self.assertEqual(await self.attempts(), 1)
        with patch("spot_observations.record", return_value="recorded"):
            result = await self.deliver([_bp("blood_pressure_systolic", 128.0), _bp("blood_pressure_diastolic", 82.0)])
        self.assertEqual(result["matched"], 1)
        self.assertIsNone(await self.attempts())

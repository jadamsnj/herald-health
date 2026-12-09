import os
from datetime import date
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy.dialects import postgresql

from daily_scoring import score_clinic_day


def _make_row(**overrides):
    defaults = {
        "patient_id": "pat_ow_oura_01",
        "provider": "ow:oura",
        "wear_time_hours": 0.0,
        "total_sleep_minutes": 420,
        "rhr_bpm": 58.0,
        "hrv_rmssd_ms": 45.0,
        "resp_rate_brpm": 15.4,
        "spo2_mean_pct": 96.8,
        "skin_temp_delta_c": 0.05,
        "sleep_efficiency_pct": 86.0,
        "prior_streak_days": 0,
        "baseline_days": 14,
        "high_exertion_prev_day": False,
        "rhr_mean": 57.8,
        "rhr_std": 1.8,
        "hrv_mean": 45.5,
        "hrv_std": 4.2,
        "resp_mean": 15.3,
        "resp_std": 0.5,
        "temp_mean": 0.0,
        "temp_std": 0.12,
        "sleep_mean": 85.0,
        "sleep_std": 3.0,
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


class SleepCoverageScoringTests(unittest.IsolatedAsyncioTestCase):
    async def _run_single_row(self, row):
        select_result = MagicMock()
        select_result.all.return_value = [row]
        db = MagicMock()
        db.execute = AsyncMock(side_effect=[select_result, MagicMock()])
        await score_clinic_day(db, "clinic_sj_sports_med", date(2026, 12, 1))
        upsert_stmt = db.execute.call_args_list[1].args[0]
        return upsert_stmt.compile(dialect=postgresql.dialect()).params

    async def test_ow_oura_with_7h_sleep_and_14d_baseline_earns_stable_score(self):
        params = await self._run_single_row(_make_row())
        self.assertEqual(params["tier"], "STABLE")
        self.assertEqual(params["call_status"], "NONE")
        self.assertEqual(params["headline_summary"], "Within personal 21-day baseline.")
        self.assertTrue(any("no qualifying RPM day recorded" in r for r in params["triggered_reasons"]))

    async def test_ow_whoop_3_day_drift_reaches_action_required(self):
        drifting = _make_row(
            provider="ow:whoop",
            rhr_bpm=67.5,
            hrv_rmssd_ms=26.0,
            resp_rate_brpm=18.2,
            skin_temp_delta_c=0.75,
            prior_streak_days=2,
        )
        params = await self._run_single_row(drifting)
        self.assertEqual(params["tier"], "ACTION_REQUIRED")
        self.assertGreaterEqual(params["priority_score"], 75)
        self.assertEqual(params["call_status"], "PENDING_OUTREACH")

    async def test_ow_garmin_short_sleep_under_4h_stays_insufficient_data(self):
        short_sleep = _make_row(provider="ow:garmin", total_sleep_minutes=150)
        params = await self._run_single_row(short_sleep)
        self.assertEqual(params["tier"], "INSUFFICIENT_DATA")

    async def test_ow_oura_under_7_calibration_nights_shows_progress(self):
        calibrating = _make_row(baseline_days=4)
        params = await self._run_single_row(calibrating)
        self.assertEqual(params["tier"], "INSUFFICIENT_DATA")
        self.assertIn("4/7 qualifying nights", params["headline_summary"])

    async def test_env_flag_can_disable_sleep_coverage_proxy(self):
        with patch.dict(os.environ, {"WINSLOW_OW_SLEEP_COVERAGE_PROVIDERS": ""}):
            params = await self._run_single_row(_make_row())
            self.assertEqual(params["tier"], "INSUFFICIENT_DATA")


if __name__ == "__main__":
    unittest.main()

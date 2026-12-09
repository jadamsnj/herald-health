from datetime import date
from unittest import IsolatedAsyncioTestCase
from uuid import uuid4

import httpx

from test_provider_period_fixture import period, sleep_event
from wearable_observations import fetch_observations


class SourceScopedTests(IsolatedAsyncioTestCase):
    day = date(2026, 12, 2)

    async def fetch(self, handler, providers):
        async with httpx.AsyncClient(base_url="https://fixture.invalid",
                                     transport=httpx.MockTransport(handler)) as client:
            return await fetch_observations(client, uuid4(), providers, self.day, self.day)

    async def test_overlapping_garmin_and_whoop_keep_their_own_metrics(self):
        garmin = {"provider": "garmin", "source": "Garmin", "device": "Watch"}
        whoop = {"provider": "whoop", "source": "WHOOP", "device": "Band"}
        def handler(req):
            path, params = req.url.path, req.url.params
            provider = params["provider"]
            data = []
            if path.endswith("/timeseries"):
                self.assertEqual(params["resolution"], "1day")
                self.assertEqual(params["source_selection"], "all")
                self.assertIn("heart_rate_variability_rmssd", params.get_list("types"))
                if provider == "garmin":
                    row = period("2026-12-02", garmin, "resting_heart_rate", "bpm", 64)
                    row.update(timestamp="2026-12-01T15:00:00Z", period_end="2026-12-02T15:00:00Z",
                               zone_offset="+09:00")
                    data = [row]
            elif path.endswith("/events/sleep"):
                self.assertEqual(params["is_nap"], "false")
                sleep = sleep_event("2026-12-01", garmin if provider == "garmin" else whoop, 400)
                sleep.update(start_time="2026-12-01T12:30:00Z", end_time="2026-12-01T20:00:00Z",
                             zone_offset="+09:00", avg_hrv_rmssd_ms=999)
                data = [sleep]
            elif path.endswith("/health-scores"):
                self.assertEqual((params["provider"], params["category"]), ("whoop", "recovery"))
                data = [{"id": str(uuid4()), "category": "recovery", "provider": "whoop",
                         "source": whoop, "recorded_at": "2026-12-01T22:00:00Z", "zone_offset": "+09:00",
                         "components": {"hrv_rmssd_milli": {"value": 42}}}]
            else:
                self.fail(f"Priority-merged source or unsupported endpoint {path}")
            return httpx.Response(200, json={"data": data, "pagination": {"has_more": False}})

        by_provider = {r.source.provider: r for r in await self.fetch(handler, {"garmin", "whoop"})}
        self.assertEqual(set(by_provider), {"garmin", "whoop"})
        g, w = by_provider["garmin"], by_provider["whoop"]
        self.assertEqual((g.date, w.date, g.duration_minutes, w.duration_minutes),
                         (self.day, self.day, 400, 400))
        self.assertEqual((g.resting_heart_rate_bpm, g.avg_hrv_rmssd_ms), (64, None))
        self.assertEqual((w.resting_heart_rate_bpm, w.avg_hrv_rmssd_ms), (None, 42))
        self.assertEqual(w.methods["avg_hrv_rmssd_ms"], "whoop_recovery_score")

    async def test_rejects_provider_mismatch_unit_mismatch_and_non_daily_period(self):
        for update in ({"source": {"provider": "whoop"}}, {"unit": "s"},
                       {"period_end": "2026-12-02T00:05:00Z"}):
            with self.subTest(update=update):
                record = period("2026-12-02", {"provider": "garmin"}, "heart_rate_variability_rmssd", "ms", 42)
                record.update(update)
                with self.assertRaises(ValueError):
                    await self.fetch(lambda req: httpx.Response(
                        200, json={"data": [record], "pagination": {"has_more": False}}), {"garmin"})
